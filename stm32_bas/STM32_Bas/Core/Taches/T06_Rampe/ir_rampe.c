/*
 * ir_rampe.c
 *
 *  T06 — détecteur IR de la rampe et ses DEL, sur le STM32 Bas.
 *  Voir ir_rampe.h pour le câblage et les trames.
 *
 *  Une mesure toutes les RAMPE_PERIODE_MS, comme pour les 14 places :
 *    1. porteuse de 38 kHz allumée, attendre RAMPE_ATTENTE_US, lire IR_OUT
 *       (0 = le TSSP4038 reçoit la porteuse) : c'est la mesure;
 *    2. porteuse éteinte, attendre RAMPE_ATTENTE_US, relire IR_OUT : cette
 *       lecture sert seulement au diagnostic (octets 3 à 5 de 0x311). Si
 *       IR_OUT reste à 0 sans porteuse, le récepteur est bloqué ou parasité,
 *       mais la mesure n'est plus rejetée pour autant.
 *  La présence change seulement après RAMPE_LECTURES_CONFIRMATION mesures
 *  identiques de suite (environ 30 ms).
 *
 *  Rien de bloquant : chaque appel de IR_Rampe() fait au plus une étape.
 */

#include "ir_rampe.h"
#include "carte_config.h"
#include "protocole_can.h"

#if RAMPE_ACTIVE
#include "main.h"
#endif

#if RAMPE_ACTIVE

/* ========================================================================= */
/* Matériel (PCB-09 sur les PMOD P11 et P9 du PCB-12)                        */
/* ========================================================================= */

#define PWM_PORT        GPIOB           /* J1-2 IR_PWM : P11 broche 1 */
#define PWM_BROCHE      GPIO_PIN_14     /* TIM12_CH1 (AF9) */
#define RECU_PORT       GPIOC           /* J1-3 IR_OUT : P11 broche 2 */
#define RECU_BROCHE     GPIO_PIN_8
#define VERTE_PORT      GPIOC           /* J1-4 GLED : P9 broche 1 */
#define VERTE_BROCHE    GPIO_PIN_4
#define ROUGE_PORT      GPIOB           /* J1-5 RLED : P9 broche 4 */
#define ROUGE_BROCHE    GPIO_PIN_0

/* DEL du PCB-09 : anode au 3,3 V par 330 ohms, cathode sur la broche.
 * Broche à 0 = DEL allumée. */
#define DEL_ALLUMEE     GPIO_PIN_RESET
#define DEL_ETEINTE     GPIO_PIN_SET

#define PORTEUSE_HZ     38000U          /* TSSP4038 */
#define CLIGNOTEMENT_MS 500U            /* rouge clignotant : 1 Hz */

typedef enum
{
    ETAPE_ATTENTE = 0,      /* entre deux mesures, porteuse éteinte */
    ETAPE_ALLUMEE,          /* porteuse allumée, en attente de la lecture */
    ETAPE_ETEINTE           /* porteuse éteinte, en attente de la vérification */
} Etape;

static TIM_HandleTypeDef htim_rampe;
static uint32_t demi_periode;           /* rapport cyclique de 50 % */
static uint8_t  materiel_ok;

static Etape    etape;
static uint32_t debut_us;               /* DWT->CYCCNT au début de l'étape */
static uint32_t debut_mesure_ms;
static uint8_t  recu_allumee;           /* porteuse reçue pendant l'étape 1 */

static uint8_t  presence;               /* dernière présence validée */
static uint8_t  valide;
static uint8_t  candidat;
static uint8_t  compte;                 /* mesures identiques de suite */

/* Diagnostic brut : 1 bit par mesure, les 16 dernières */
static uint16_t histo_allumee;          /* porteuse reçue, porteuse allumée */
static uint16_t histo_eteinte;          /* IR_OUT à 0, porteuse éteinte */
static uint8_t  recu_eteinte;           /* dernière lecture porteuse éteinte */

static uint8_t  compteur_evenements;
static uint8_t  validite_envoyee;
static uint8_t  complet_demande;
static uint32_t dernier_complet;

/* ========================================================================= */
/* Outils                                                                    */
/* ========================================================================= */

static void DemarrerCompteurCycles(void)
{
    /* Compteur de cycles du Cortex-M4 (déjà démarré par T06, sans effet ici) */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

static uint32_t MicrosecondesDepuis(uint32_t debut)
{
    return (DWT->CYCCNT - debut) / (SystemCoreClock / 1000000U);
}

static void Porteuse(uint8_t allumer)
{
    __HAL_TIM_SET_COMPARE(&htim_rampe, TIM_CHANNEL_1, allumer ? demi_periode : 0U);
}

static uint8_t PorteuseRecue(void)
{
    return (uint8_t)(HAL_GPIO_ReadPin(RECU_PORT, RECU_BROCHE) == GPIO_PIN_RESET);
}

static void Del(uint8_t verte, uint8_t rouge)
{
    HAL_GPIO_WritePin(VERTE_PORT, VERTE_BROCHE, verte ? DEL_ALLUMEE : DEL_ETEINTE);
    HAL_GPIO_WritePin(ROUGE_PORT, ROUGE_BROCHE, rouge ? DEL_ALLUMEE : DEL_ETEINTE);
}

/* ========================================================================= */
/* Initialisation du matériel                                                */
/* ========================================================================= */

static HAL_StatusTypeDef DemarrerMateriel(void)
{
    GPIO_InitTypeDef broche = {0};
    TIM_OC_InitTypeDef sortie = {0};
    uint32_t horloge;

    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_TIM12_CLK_ENABLE();

    /* DEL éteintes avant de passer les broches en sorties */
    Del(0U, 0U);
    broche.Pin = VERTE_BROCHE;
    broche.Mode = GPIO_MODE_OUTPUT_PP;
    broche.Pull = GPIO_NOPULL;
    broche.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(VERTE_PORT, &broche);
    broche.Pin = ROUGE_BROCHE;
    HAL_GPIO_Init(ROUGE_PORT, &broche);

    /* IR_OUT : le TSSP4038 a sa propre résistance de tirage; celle du STM32
     * garde un niveau stable (1 = rien reçu) si le fil est débranché. */
    broche.Pin = RECU_BROCHE;
    broche.Mode = GPIO_MODE_INPUT;
    broche.Pull = GPIO_PULLUP;
    HAL_GPIO_Init(RECU_PORT, &broche);

    /* IR_PWM : TIM12_CH1. R5 (100 k) du PCB-09 tient le MOSFET bloqué
     * tant que la broche n'est pas configurée. */
    broche.Pin = PWM_BROCHE;
    broche.Mode = GPIO_MODE_AF_PP;
    broche.Pull = GPIO_NOPULL;
    broche.Speed = GPIO_SPEED_FREQ_LOW;
    broche.Alternate = GPIO_AF9_TIM12;
    HAL_GPIO_Init(PWM_PORT, &broche);

    /* Horloge de TIM12 (APB1) : le double de PCLK1 si APB1 est divisé
     * (84 MHz avec la configuration actuelle). */
    horloge = HAL_RCC_GetPCLK1Freq();
    if ((RCC->CFGR & RCC_CFGR_PPRE1) != RCC_CFGR_PPRE1_DIV1)
    {
        horloge *= 2U;
    }

    htim_rampe.Instance = TIM12;
    htim_rampe.Init.Prescaler = 0U;
    htim_rampe.Init.CounterMode = TIM_COUNTERMODE_UP;
    htim_rampe.Init.Period = (horloge / PORTEUSE_HZ) - 1U;
    htim_rampe.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
    htim_rampe.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    demi_periode = (horloge / PORTEUSE_HZ) / 2U;

    sortie.OCMode = TIM_OCMODE_PWM1;
    sortie.Pulse = 0U;                  /* porteuse éteinte */
    sortie.OCPolarity = TIM_OCPOLARITY_HIGH;
    sortie.OCFastMode = TIM_OCFAST_DISABLE;

    if (HAL_TIM_PWM_Init(&htim_rampe) != HAL_OK ||
        HAL_TIM_PWM_ConfigChannel(&htim_rampe, &sortie, TIM_CHANNEL_1) != HAL_OK ||
        HAL_TIM_PWM_Start(&htim_rampe, TIM_CHANNEL_1) != HAL_OK)
    {
        return HAL_ERROR;
    }

    return HAL_OK;
}

/* ========================================================================= */
/* Trames CAN                                                                */
/* ========================================================================= */

static uint8_t CompterBits(uint16_t bits)
{
    uint8_t n = 0U;

    while (bits != 0U)
    {
        n += (uint8_t)(bits & 1U);
        bits >>= 1;
    }
    return n;
}

static void EnvoyerComplet(void)
{
    uint8_t donnees[6];

    donnees[0] = (valide && presence) ? 1U : 0U;
    donnees[1] = compteur_evenements;
    donnees[2] = valide;

    /* Diagnostic (le RPi lit seulement les 3 premiers octets pour l'état) :
     *   DB3 bit 0 : dernière mesure, porteuse reçue (porteuse allumée)
     *       bit 1 : dernière vérification, IR_OUT à 0 porteuse éteinte
     *       bit 2 : timer et broches de la rampe démarrés
     *   DB4 : mesures « reçue » parmi les 16 dernières (porteuse allumée)
     *   DB5 : IR_OUT à 0 parmi les 16 dernières (porteuse éteinte) */
    donnees[3] = (uint8_t)((recu_allumee ? 0x01U : 0U) |
                           (recu_eteinte ? 0x02U : 0U) |
                           (materiel_ok ? 0x04U : 0U));
    donnees[4] = CompterBits(histo_allumee);
    donnees[5] = CompterBits(histo_eteinte);

    CanEsa_Envoyer(IR_ENTREE_COMPLET, donnees, 6U);
    validite_envoyee = valide;
    dernier_complet = HAL_GetTick();
}

static void EnvoyerChangement(uint8_t nouvelle)
{
    uint8_t donnees[3];

    compteur_evenements++;

    donnees[0] = 0U;                    /* un seul capteur de rampe : indice 0 */
    donnees[1] = nouvelle;
    donnees[2] = compteur_evenements;

    CanEsa_Envoyer(IR_ENTREE_CHANGEMENT, donnees, 3U);
}

/* ========================================================================= */
/* Filtre                                                                    */
/* ========================================================================= */

static void Filtrer(uint8_t lecture)
{
    if (!valide)
    {
        /* Démarrage ou retour après une lecture non fiable : il faut
         * RAMPE_LECTURES_CONFIRMATION mesures identiques pour valider.
         * Ce n'est pas un événement : l'état complet le dira. */
        if (compte > 0U && lecture == candidat)
        {
            compte++;
        }
        else
        {
            candidat = lecture;
            compte = 1U;
        }

        if (compte >= RAMPE_LECTURES_CONFIRMATION)
        {
            presence = lecture;
            valide = 1U;
            compte = 0U;
        }
        return;
    }

    if (lecture == presence)
    {
        compte = 0U;                    /* mesure isolée différente : oubliée */
        return;
    }

    compte++;
    if (compte >= RAMPE_LECTURES_CONFIRMATION)
    {
        presence = lecture;
        compte = 0U;
        EnvoyerChangement(lecture);
    }
}

/* ========================================================================= */
/* Mesure                                                                    */
/* ========================================================================= */

static void Mesurer(void)
{
    switch (etape)
    {
        case ETAPE_ATTENTE:
            if ((HAL_GetTick() - debut_mesure_ms) < RAMPE_PERIODE_MS)
            {
                break;
            }
            debut_mesure_ms = HAL_GetTick();
            Porteuse(1U);
            debut_us = DWT->CYCCNT;
            etape = ETAPE_ALLUMEE;
            break;

        case ETAPE_ALLUMEE:
            if (MicrosecondesDepuis(debut_us) < RAMPE_ATTENTE_US)
            {
                break;
            }
            recu_allumee = PorteuseRecue();
            Porteuse(0U);
            debut_us = DWT->CYCCNT;
            etape = ETAPE_ETEINTE;
            break;

        case ETAPE_ETEINTE:
            if (MicrosecondesDepuis(debut_us) < RAMPE_ATTENTE_US)
            {
                break;
            }

            /* Diagnostic seulement : la mesure est celle de l'étape 1 */
            recu_eteinte = PorteuseRecue();
            histo_allumee = (uint16_t)((histo_allumee << 1) | recu_allumee);
            histo_eteinte = (uint16_t)((histo_eteinte << 1) | recu_eteinte);

            Filtrer(RAMPE_PRESENCE_SI_RECU ? recu_allumee
                                           : (uint8_t)!recu_allumee);
            etape = ETAPE_ATTENTE;
            break;

        default:
            Porteuse(0U);
            etape = ETAPE_ATTENTE;
            break;
    }
}

/* ========================================================================= */
/* DEL de la rampe                                                           */
/* ========================================================================= */

static void AfficherDel(void)
{
    if (!valide || CanEsa_ArretVerrouille())
    {
        uint8_t phase = (uint8_t)((HAL_GetTick() / CLIGNOTEMENT_MS) & 1U);
        Del(0U, phase);                 /* rouge clignotant */
    }
    else if (presence)
    {
        Del(0U, 1U);                    /* rouge : véhicule sur la rampe */
    }
    else
    {
        Del(1U, 0U);                    /* vert : rampe libre */
    }
}

#endif /* RAMPE_ACTIVE */

/* ========================================================================= */
/* Interface                                                                 */
/* ========================================================================= */

void IR_Rampe_Init(void)
{
#if RAMPE_ACTIVE
    DemarrerCompteurCycles();

    presence = 0U;
    valide = 0U;
    compte = 0U;
    recu_allumee = 0U;
    recu_eteinte = 0U;
    histo_allumee = 0U;
    histo_eteinte = 0U;
    compteur_evenements = 0U;
    validite_envoyee = 0U;
    complet_demande = 0U;
    etape = ETAPE_ATTENTE;
    debut_mesure_ms = HAL_GetTick();
    dernier_complet = HAL_GetTick();

    materiel_ok = (DemarrerMateriel() == HAL_OK) ? 1U : 0U;
    AfficherDel();
#endif
}

void IR_Rampe(void)
{
#if RAMPE_ACTIVE
    if (materiel_ok)
    {
        Mesurer();
    }

    /* État complet : validation au démarrage, changement de validité,
     * demande du RPi, ou toutes les 60 s */
    if (valide != validite_envoyee ||
        complet_demande ||
        (HAL_GetTick() - dernier_complet) >= RAMPE_PERIODE_COMPLET_MS)
    {
        complet_demande = 0U;
        EnvoyerComplet();
    }

    AfficherDel();
#endif
}

bool IR_Rampe_ObtenirPresence(bool *presence_sortie)
{
#if RAMPE_ACTIVE
    if (presence_sortie == NULL || !valide)
    {
        return false;
    }

    *presence_sortie = (presence != 0U);
    return true;
#else
    (void)presence_sortie;
    return false;
#endif
}

void IR_Rampe_ForcerTransmission(void)
{
#if RAMPE_ACTIVE
    complet_demande = 1U;               /* envoyé au prochain IR_Rampe() */
#endif
}

uint8_t IR_Rampe_TraiterTrameCan(const CanTrame *trame)
{
#if RAMPE_ACTIVE
    switch (trame->id)
    {
        case IR_LECTURE_CMD:
            /* DB0 : 1 Bas, 2 Haut, 0xFF les deux. La rampe est sur le Bas,
             * mais le protocole la place sur le Haut : elle répond aux deux. */
            if (trame->dlc >= 1U &&
                (trame->donnees[0] == 0x01U || trame->donnees[0] == 0x02U ||
                 trame->donnees[0] == 0xFFU))
            {
                IR_Rampe_ForcerTransmission();
            }
            break;

        case SYNCHRO_CMD:
            /* 0x01 capteurs, 0x03 tous : état complet (pas un événement) */
            if (trame->dlc >= 1U &&
                (trame->donnees[0] == 0x01U || trame->donnees[0] == 0x03U))
            {
                IR_Rampe_ForcerTransmission();
            }
            break;

        default:
            break;
    }
#else
    (void)trame;
#endif
    return 0;   /* T06_Detection doit aussi recevoir ces trames */
}
