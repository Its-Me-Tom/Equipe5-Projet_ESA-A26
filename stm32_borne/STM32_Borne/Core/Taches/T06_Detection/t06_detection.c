/*
 * t06_detection.c
 *
 *  T06 — détection des véhicules par infrarouge, partie STM32 Bas.
 *  Voir t06_detection.h pour le matériel et les trames.
 *
 *  Balayage, pour chaque plaque, une place à la fois :
 *    1. choisir le canal du multiplexeur (écriture du port 1 du TCA6416A) :
 *       l'émetteur IR de cette place reçoit la porteuse de 38 kHz;
 *    2. attendre T06_ATTENTE_US, le temps que le TSSP4038 réagisse;
 *    3. lire le port 0 du TCA6416A et garder le bit de cette place;
 *    4. passer à la place suivante (l'émetteur précédent s'éteint).
 *  Une place change d'état seulement après T06_LECTURES_CONFIRMATION
 *  lectures identiques de suite (filtre contre les lectures aberrantes).
 *
 *  Le pilote TCA6416A inverse les ports dans ses fonctions « par broche »
 *  (les broches 0-7 vont sur le port 1). T06 n'utilise donc que les
 *  fonctions « par port » (TCA6416A_ReadPort / TCA6416A_WritePort) et
 *  écrit lui-même les registres de configuration.
 *
 *  Rien de bloquant : au pire une écriture et une lecture I2C (environ
 *  0,7 ms à 100 kHz) par plaque et par tour de boucle.
 */

#include "t06_detection.h"
#include "carte_config.h"
#include "protocole_can.h"

#if T06_ACTIF
#include "i2c.h"
#include "tim.h"
#include "tca6416a.h"
#endif

#if T06_ACTIF

/* ========================================================================= */
/* Matériel                                                                  */
/* ========================================================================= */

#define NB_CANAUX            8U       /* S0-S7 du multiplexeur, P0.0-P0.7 */
#define CANAL_INUTILISE      0xFFU
#define MUX_DESACTIVE        0x08U    /* P1.3 = EN_B = 1 */
#define CONFIG_PORT1         0xF0U    /* P1.0-P1.3 en sorties, le reste en entrées */
#define CONFIG_PORT0         0xFFU    /* P0 : 8 entrées (récepteurs IR) */
#define PCAL_PULL_ACTIVATION_PORT0  0x46U   /* PCAL6416A : 1 = tirage actif   */
#define PCAL_PULL_SELECTION_PORT0   0x48U   /* PCAL6416A : 1 = vers le 3,3 V  */
#define TIMEOUT_I2C_MS       10U

typedef enum
{
    PLAQUE_ABSENTE = 0,     /* ClickBoard muette : nouvel essai plus tard */
    PLAQUE_CHOISIR,         /* choisir le prochain canal                  */
    PLAQUE_ATTENDRE         /* attendre la réponse du récepteur           */
} EtatPlaque;

typedef struct
{
    const char        *nom;
    I2C_HandleTypeDef *hi2c;
    TIM_HandleTypeDef *htim;
    uint32_t           canal_pwm;
    uint8_t            indices[NB_CANAUX];   /* canal -> indice CAN (0-13) */

    TCA6416A_HandleTypeDef tca;
    EtatPlaque         etat;
    uint8_t            canal;                /* canal en cours de lecture */
    uint32_t           debut;                /* DWT->CYCCNT ou HAL_GetTick */
} Plaque;

static Plaque plaques[] =
{
    { "mikroBUS 1", &hi2c3, &htim3, TIM_CHANNEL_4, T06_CANAUX_MIKROBUS1 },
    { "mikroBUS 2", &hi2c1, &htim2, TIM_CHANNEL_2, T06_CANAUX_MIKROBUS2 },
};

#define NB_PLAQUES  (sizeof(plaques) / sizeof(plaques[0]))

/* ========================================================================= */
/* États des places                                                          */
/* ========================================================================= */

typedef struct
{
    uint8_t valide;         /* 1 : état confirmé et lecteur en marche */
    uint8_t presence;       /* état confirmé : 1 présence, 0 absence   */
    uint8_t compte;         /* lectures de suite différentes (ou identiques avant validation) */
    uint8_t candidat;       /* avant validation : valeur en cours de confirmation */
} EtatPlace;

static EtatPlace places[IR_NB_PLACES];
static uint8_t compteur_evenements = 0U;
static uint8_t validite_envoyee = 0U;
static uint8_t complet_demande = 0U;
static uint32_t dernier_complet = 0U;

/* ========================================================================= */
/* Temps en microsecondes (compteur de cycles du Cortex-M4)                  */
/* ========================================================================= */

static void DemarrerCompteurCycles(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0U;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

static uint32_t MicrosecondesDepuis(uint32_t debut)
{
    return (DWT->CYCCNT - debut) / (SystemCoreClock / 1000000U);
}

/* ========================================================================= */
/* Trames CAN                                                                */
/* ========================================================================= */

/* Validité par étage : bit 0 = indices 0-6 (étage 1), bit 1 = indices 7-13
 * (étage 2). Les deux ClickBoards étant indépendantes, une ClickBoard muette
 * ne rend plus les 14 places inconnues : seulement celles de son étage. */
static uint8_t EtagesValides(void)
{
    uint8_t etages = 0x03U;

    for (uint8_t i = 0U; i < IR_NB_PLACES; i++)
    {
        if (!places[i].valide)
        {
            etages &= (uint8_t)~((i < IR_PLACES_PAR_ETAGE) ? 0x01U : 0x02U);
        }
    }

    return etages;
}

static void EnvoyerComplet(void)
{
    uint8_t donnees[5] = {0U, 0U, 0U, 0U, 0U};
    uint8_t etages = EtagesValides();

    for (uint8_t i = 0U; i < IR_NB_PLACES; i++)
    {
        if (places[i].valide && places[i].presence)
        {
            if (i < 8U)
            {
                donnees[0] |= (uint8_t)(1U << i);
            }
            else
            {
                donnees[1] |= (uint8_t)(1U << (i - 8U));
            }
        }
    }

    donnees[2] = compteur_evenements;
    donnees[3] = (etages == 0x03U) ? 1U : 0U;   /* protocole v1.6 : les 14 */
    donnees[4] = etages;                        /* ajout : validité par étage */

    CanEsa_Envoyer(IR_BAS_COMPLET, donnees, 5U);
    validite_envoyee = etages;
    dernier_complet = HAL_GetTick();
}

static void EnvoyerChangement(uint8_t indice, uint8_t presence)
{
    uint8_t donnees[3];

    compteur_evenements++;

    donnees[0] = indice;
    donnees[1] = presence;
    donnees[2] = compteur_evenements;

    CanEsa_Envoyer(IR_BAS_CHANGEMENT, donnees, 3U);
}

/* ========================================================================= */
/* Filtre                                                                    */
/* ========================================================================= */

static void Filtrer(uint8_t indice, uint8_t lecture)
{
    EtatPlace *p = &places[indice];

    if (!p->valide)
    {
        /* Démarrage ou retour après une panne : il faut
         * T06_LECTURES_CONFIRMATION lectures identiques pour valider.
         * Ce n'est pas un événement : l'état complet le dira. */
        if (p->compte > 0U && lecture == p->candidat)
        {
            p->compte++;
        }
        else
        {
            p->candidat = lecture;
            p->compte = 1U;
        }

        if (p->compte >= T06_LECTURES_CONFIRMATION)
        {
            p->presence = lecture;
            p->valide = 1U;
            p->compte = 0U;
        }
        return;
    }

    if (lecture == p->presence)
    {
        p->compte = 0U;     /* lecture isolée différente : oubliée */
        return;
    }

    p->compte++;
    if (p->compte >= T06_LECTURES_CONFIRMATION)
    {
        p->presence = lecture;
        p->compte = 0U;
        EnvoyerChangement(indice, lecture);
    }
}

/* ========================================================================= */
/* Plaques                                                                   */
/* ========================================================================= */

static void InvaliderPlaque(Plaque *plaque)
{
    for (uint8_t c = 0U; c < NB_CANAUX; c++)
    {
        uint8_t indice = plaque->indices[c];

        if (indice < IR_NB_PLACES)
        {
            places[indice].valide = 0U;
            places[indice].compte = 0U;
        }
    }
}

static HAL_StatusTypeDef EcrireRegistre(Plaque *plaque, uint8_t registre, uint8_t valeur)
{
    return HAL_I2C_Mem_Write(plaque->tca.hi2c, plaque->tca.address, registre,
                             I2C_MEMADD_SIZE_8BIT, &valeur, 1U, TIMEOUT_I2C_MS);
}

/* Cherche le TCA6416A (adresse 0x21 puis 0x20, selon S1) et le configure.
 * Le multiplexeur reste désactivé jusqu'au premier canal. */
static HAL_StatusTypeDef DemarrerPlaque(Plaque *plaque)
{
    if (TCA6416A_Init(&plaque->tca, plaque->hi2c, TCA6416A_ADDR_PWM) != HAL_OK &&
        TCA6416A_Init(&plaque->tca, plaque->hi2c, TCA6416A_ADDR_ADC) != HAL_OK)
    {
        return HAL_ERROR;
    }

    if (TCA6416A_WritePort(&plaque->tca, 1U, MUX_DESACTIVE) != HAL_OK ||
        EcrireRegistre(plaque, TCA6416A_POLARITY_PORT0, 0x00U) != HAL_OK ||
        EcrireRegistre(plaque, TCA6416A_CONFIG_PORT0, CONFIG_PORT0) != HAL_OK ||
        EcrireRegistre(plaque, TCA6416A_CONFIG_PORT1, CONFIG_PORT1) != HAL_OK)
    {
        return HAL_ERROR;
    }

    /* La ClickBoard porte un PCAL6416A (PCB-04) : résistances de tirage
     * vers le 3,3 V sur le port 0. Un câble J1 débranché lit alors un niveau
     * stable au lieu d'une entrée flottante. Sans effet (erreur ignorée)
     * sur un TCA6416A, qui n'a pas ces registres. */
    (void)EcrireRegistre(plaque, PCAL_PULL_SELECTION_PORT0, 0xFFU);
    (void)EcrireRegistre(plaque, PCAL_PULL_ACTIVATION_PORT0, 0xFFU);

    plaque->canal = NB_CANAUX - 1U;     /* le prochain canal sera le 0 */
    plaque->etat = PLAQUE_CHOISIR;
    return HAL_OK;
}

static void PannePlaque(Plaque *plaque)
{
    InvaliderPlaque(plaque);
    plaque->etat = PLAQUE_ABSENTE;
    plaque->debut = HAL_GetTick();
}

/* Choisit le prochain canal utilisé et allume son émetteur. */
static void ChoisirCanal(Plaque *plaque)
{
    for (uint8_t essai = 0U; essai < NB_CANAUX; essai++)
    {
        plaque->canal = (uint8_t)((plaque->canal + 1U) % NB_CANAUX);

        if (plaque->indices[plaque->canal] < IR_NB_PLACES)
        {
            /* P1.0-P1.2 = canal, P1.3 = EN_B = 0 : multiplexeur actif */
            if (TCA6416A_WritePort(&plaque->tca, 1U, plaque->canal) != HAL_OK)
            {
                PannePlaque(plaque);
                return;
            }

            plaque->debut = DWT->CYCCNT;
            plaque->etat = PLAQUE_ATTENDRE;
            return;
        }
    }

    /* Aucun canal utilisé sur cette plaque : rien à balayer */
    plaque->etat = PLAQUE_ABSENTE;
    plaque->debut = HAL_GetTick();
}

static void ServirPlaque(Plaque *plaque)
{
    uint8_t port0;

    switch (plaque->etat)
    {
        case PLAQUE_ABSENTE:
            if ((HAL_GetTick() - plaque->debut) >= T06_DELAI_RECONNEXION_MS)
            {
                /* Repartir d'un bus I2C propre (débranchement, parasite) */
                HAL_I2C_DeInit(plaque->hi2c);
                HAL_I2C_Init(plaque->hi2c);

                if (DemarrerPlaque(plaque) != HAL_OK)
                {
                    PannePlaque(plaque);
                }
            }
            break;

        case PLAQUE_CHOISIR:
            ChoisirCanal(plaque);
            break;

        case PLAQUE_ATTENDRE:
            if (MicrosecondesDepuis(plaque->debut) < T06_ATTENTE_US)
            {
                break;
            }

            if (TCA6416A_ReadPort(&plaque->tca, 0U, &port0) != HAL_OK)
            {
                PannePlaque(plaque);
                break;
            }

            {
                uint8_t niveau = (uint8_t)((port0 >> plaque->canal) & 1U);
                uint8_t presence = T06_PRESENCE_NIVEAU_BAS ? (uint8_t)(niveau == 0U)
                                                           : niveau;
                Filtrer(plaque->indices[plaque->canal], presence);
            }

            ChoisirCanal(plaque);   /* tout de suite la place suivante */
            break;

        default:
            plaque->etat = PLAQUE_ABSENTE;
            break;
    }
}

#endif /* T06_ACTIF */

/* ========================================================================= */
/* Interface du contrat T06                                                  */
/* ========================================================================= */

void IR_Init(void)
{
#if T06_ACTIF
    DemarrerCompteurCycles();

    for (uint8_t i = 0U; i < IR_NB_PLACES; i++)
    {
        places[i].valide = 0U;
        places[i].presence = 0U;
        places[i].compte = 0U;
    }

    for (uint8_t n = 0U; n < NB_PLAQUES; n++)
    {
        /* Porteuse de 38 kHz en continu : le multiplexeur choisit la place */
        HAL_TIM_PWM_Start(plaques[n].htim, plaques[n].canal_pwm);

        if (DemarrerPlaque(&plaques[n]) != HAL_OK)
        {
            PannePlaque(&plaques[n]);
        }
    }

    dernier_complet = HAL_GetTick();
#endif
}

void IR_Task(void)
{
#if T06_ACTIF
    for (uint8_t n = 0U; n < NB_PLAQUES; n++)
    {
        ServirPlaque(&plaques[n]);
    }

    /* État complet : validation au démarrage, changement de validité,
     * demande du RPi, ou toutes les 60 s */
    if (EtagesValides() != validite_envoyee ||
        complet_demande ||
        (HAL_GetTick() - dernier_complet) >= T06_PERIODE_COMPLET_MS)
    {
        complet_demande = 0U;
        EnvoyerComplet();
    }
#endif
}

void IR_ForcerTransmission(void)
{
#if T06_ACTIF
    complet_demande = 1U;   /* envoyé au prochain IR_Task() */
#endif
}

void IR_TraiterDemandeCAN(uint8_t cible)
{
    /* DB0 de IR_LECTURE_CMD : 1 Bas, 2 Haut, 0xFF les deux */
    if (cible == 0x01U || cible == 0xFFU)
    {
        IR_ForcerTransmission();
    }
}

bool IR_ObtenirPresence(uint8_t indice, bool *presence)
{
#if T06_ACTIF
    if (indice >= IR_NB_PLACES || presence == NULL || !places[indice].valide)
    {
        return false;
    }

    *presence = (places[indice].presence != 0U);
    return true;
#else
    (void)indice;
    (void)presence;
    return false;
#endif
}

uint8_t IR_TraiterTrameCan(const CanTrame *trame)
{
#if T06_ACTIF
    switch (trame->id)
    {
        case IR_LECTURE_CMD:
            if (trame->dlc >= 1U)
            {
                IR_TraiterDemandeCAN(trame->donnees[0]);
            }
            return 1;

        case SYNCHRO_CMD:
            /* 0x01 capteurs, 0x03 tous : état complet (pas un événement).
             * Retourne 0 : d'autres tâches répondent aussi à SYNCHRO_CMD. */
            if (trame->dlc >= 1U &&
                (trame->donnees[0] == 0x01U || trame->donnees[0] == 0x03U))
            {
                IR_ForcerTransmission();
            }
            return 0;

        default:
            return 0;
    }
#else
    (void)trame;
    return 0;
#endif
}
