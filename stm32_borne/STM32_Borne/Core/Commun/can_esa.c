/*
 * can_esa.c
 *
 *  PARTIE COMMUNE — gestionnaire CAN unique de la carte (voir can_esa.h).
 *
 *  Créé pour T07 (Tom), mais il appartient à toute l'équipe : chaque tâche
 *  s'y branche aux deux « POINT DE BRANCHEMENT » au lieu de créer son
 *  propre gestionnaire. Ne pas définir HAL_CAN_RxFifo0MsgPendingCallback()
 *  ailleurs : il ne peut y en avoir qu'un.
 *
 *  Règle d'or : rien de long sous interruption. L'interruption range la
 *  trame dans une file; CanEsa_Task() (boucle principale) la distribue.
 */

#include "can_esa.h"
#include "carte_config.h"
#include "protocole_can.h"
#include "t06_detection.h"
#include "t07_eclairage.h"
#include "t01_luminosite.h"
#include "t05_impression.h"
#include <string.h>

/* ========================================================================= */
/* POINT DE BRANCHEMENT n° 1 : identifiants acceptés par le filtre matériel  */
/* ========================================================================= */
/* Le filtre du périphérique CAN rejette toutes les autres trames : le
 * programme ne voit que ce qui le concerne. Ajouter ici les ID d'une tâche,
 * entre #if CARTE == ... si elle n'existe que sur une carte.
 * Maximum : 56 identifiants (14 bancs de 4). */
static const uint16_t ids_acceptes[] =
{
    /* Commun */
    HEARTBEAT_RPI,
    ARRET_HAUT, ARRET_BAS, ARRET_BORNE, ARRET_RPI,  /* arrêt prioritaire */
    REARMEMENT_CMD,                                 /* réarmement        */

    /* T07 — DEL et éclairage (Tom) */
    ECLAIRAGE_CMD,
#if T07_A_DES_PLACES
    DEL_PLACE_CMD,
#endif

    /* T06 — détection IR (Bas) */
#if T06_ACTIF
    IR_LECTURE_CMD,
    SYNCHRO_CMD,
#endif

    /* T01 et T05 — luminosité et imprimante (Borne, David) */
#if T05_ACTIF
    IMPRESSION_CMD,
    IMPRESSION_DATE,
#endif
#if T01_ACTIF && !T06_ACTIF
    SYNCHRO_CMD,                                    /* renvoi de la luminosité */
#endif

    /* Autres tâches : ajouter leurs ID ici. Exemples :
     *   ARRET_RPI, REARMEMENT_CMD, SYNCHRO_CMD        (arrêt et synchro)
     *   IR_LECTURE_CMD                                (T06, Bas et Haut)
     *   ELEVATION_CMD, ROTATION_CMD, BRAS_CMD         (T08-T10, Haut)
     */
};

/* ========================================================================= */
/* POINT DE BRANCHEMENT n° 2 : fonctions de réception des tâches             */
/* ========================================================================= */
/* Chaque trame reçue est offerte aux fonctions dans l'ordre, jusqu'à ce que
 * l'une d'elles retourne 1. */
static const CanRecepteur recepteurs[] =
{
    IR_TraiterTrameCan,         /* T06 — détection IR (Bas) */
    T07_TraiterTrameCan,        /* T07 — DEL et éclairage (Tom) */
    T01_TraiterTrameCan,        /* T01 — luminosité, Borne (David) : SYNCHRO */
    T05_TraiterTrameCan,        /* T05 — imprimante, Borne (David) */

    /* Autres tâches : ajouter leur fonction ici. */
};

/* ========================================================================= */
/* POINT DE BRANCHEMENT n° 3 : réarmement (REARMEMENT_CMD, 0x050)            */
/* ========================================================================= */
/* Le réarmement n'est accepté que si TOUTES les tâches de la carte le
 * permettent (protocole v1.6 : défauts locaux levés, position permettant
 * une reprise).
 *   verifier  : retourne 0 si la tâche permet le réarmement, sinon son
 *               motif de refus (code non nul, envoyé dans DB2 de la
 *               réponse). NULL = rien à vérifier.
 *   appliquer : appelée seulement si le réarmement est accepté, pour
 *               lever l'arrêt de la tâche. Ne lance AUCUN mouvement.
 *               NULL = rien à faire. */
static const CanRearmement rearmements[] =
{
    { NULL, T07_LeverArret },   /* T07 : aucune condition; DEL rétablies */

    /* Autres tâches : ajouter { verifier, appliquer } ici. Exemple :
     *   { T09_PeutRearmer, T09_LeverArret },   (rotation, Haut)
     */
};

/* ========================================================================= */
/* Réglages internes                                                         */
/* ========================================================================= */
#define NB_IDS_ACCEPTES     (sizeof(ids_acceptes) / sizeof(ids_acceptes[0]))
#define NB_RECEPTEURS       (sizeof(recepteurs) / sizeof(recepteurs[0]))
#define NB_REARMEMENTS      (sizeof(rearmements) / sizeof(rearmements[0]))
#define NB_BANCS_CAN1       14U     /* bancs 0 à 13 pour CAN1 */
#define TAILLE_FILE_RX      32U     /* trames reçues en attente */
#define TAILLE_FILE_TX      16U     /* trames à envoyer en attente */

/* ========================================================================= */
/* Variables                                                                 */
/* ========================================================================= */
static CAN_HandleTypeDef *can = NULL;

/* File de réception : remplie par l'interruption, vidée par CanEsa_Task() */
static CanTrame file_rx[TAILLE_FILE_RX];
static volatile uint8_t rx_tete = 0;        /* écrit par l'interruption */
static volatile uint8_t rx_queue = 0;       /* écrit par la boucle principale */
static volatile uint32_t nb_trames_perdues = 0;

/* File d'envoi : utilisée seulement par la boucle principale */
static CanTrame file_tx[TAILLE_FILE_TX];
static uint8_t tx_tete = 0;
static uint8_t tx_queue = 0;
static uint32_t nb_envois_perdus = 0;

/* Heartbeat de la carte */
static uint8_t etat_carte = HEARTBEAT_INITIALISATION;
static uint8_t compteur_heartbeat = 0;
static uint32_t dernier_heartbeat_ms = 0;

/* Surveillance du RPi */
static uint8_t rpi_deja_vu = 0;
static uint32_t dernier_heartbeat_rpi_ms = 0;

/* Arrêt prioritaire : 1 de la réception (ou de l'émission) d'une trame
 * ARRET_* jusqu'à un réarmement accepté. Le heartbeat annonce alors
 * « arrêt verrouillé ». */
static uint8_t arret_verrouille = 0;

/* ========================================================================= */
/* Fonctions internes                                                        */
/* ========================================================================= */

/* Configure les filtres : une liste d'ID exacts (mode liste 16 bits,
 * 4 ID par banc), tous dirigés vers la FIFO 0. */
static HAL_StatusTypeDef ConfigurerFiltres(void)
{
    CAN_FilterTypeDef filtre = {0};

    filtre.FilterFIFOAssignment = CAN_FILTER_FIFO0;
    filtre.FilterActivation = ENABLE;
    filtre.SlaveStartFilterBank = NB_BANCS_CAN1;

#if CAN_ACCEPTER_TOUT
    /* Diagnostic : masque à 0 = tout accepter */
    filtre.FilterBank = 0;
    filtre.FilterMode = CAN_FILTERMODE_IDMASK;
    filtre.FilterScale = CAN_FILTERSCALE_32BIT;
    return HAL_CAN_ConfigFilter(can, &filtre);
#else
    filtre.FilterMode = CAN_FILTERMODE_IDLIST;
    filtre.FilterScale = CAN_FILTERSCALE_16BIT;

    for (uint32_t i = 0; i < NB_IDS_ACCEPTES; i += 4U)
    {
        uint16_t valeurs[4];

        filtre.FilterBank = i / 4U;

        if (filtre.FilterBank >= NB_BANCS_CAN1)
        {
            return HAL_ERROR;   /* trop d'ID : regrouper avec un masque */
        }

        for (uint32_t k = 0; k < 4U; k++)
        {
            /* Case libre : on répète le dernier ID de la liste */
            uint32_t index = (i + k < NB_IDS_ACCEPTES) ? (i + k) : (NB_IDS_ACCEPTES - 1U);

            /* Format 16 bits : ID standard dans les bits 15 à 5 */
            valeurs[k] = (uint16_t)(ids_acceptes[index] << 5);
        }

        filtre.FilterIdHigh = valeurs[0];
        filtre.FilterIdLow = valeurs[1];
        filtre.FilterMaskIdHigh = valeurs[2];   /* en mode liste, ce sont */
        filtre.FilterMaskIdLow = valeurs[3];    /* aussi des ID acceptés  */

        if (HAL_CAN_ConfigFilter(can, &filtre) != HAL_OK)
        {
            return HAL_ERROR;
        }
    }

    return HAL_OK;
#endif
}

/* Envoie les trames en attente tant qu'une boîte d'envoi est libre */
static void ViderFileEnvoi(void)
{
    while (tx_queue != tx_tete && HAL_CAN_GetTxMailboxesFreeLevel(can) > 0U)
    {
        CAN_TxHeaderTypeDef entete = {0};
        uint32_t boite;
        CanTrame *trame = &file_tx[tx_queue];

        entete.StdId = trame->id;
        entete.IDE = CAN_ID_STD;
        entete.RTR = CAN_RTR_DATA;
        entete.DLC = trame->dlc;
        entete.TransmitGlobalTime = DISABLE;

        if (HAL_CAN_AddTxMessage(can, &entete, trame->donnees, &boite) != HAL_OK)
        {
            break;      /* on réessaiera au prochain tour */
        }

        tx_queue = (uint8_t)((tx_queue + 1U) % TAILLE_FILE_TX);
    }
}

static void EnvoyerHeartbeat(void)
{
    uint8_t donnees[2];

    donnees[0] = compteur_heartbeat++;
    donnees[1] = etat_carte;

    CanEsa_Envoyer(CAN_ID_HEARTBEAT, donnees, 2);

#if CAN_DEL_DIAGNOSTIC
    HAL_GPIO_TogglePin(LD4_GPIO_Port, LD4_Pin);     /* vert : la carte vit */
#endif
}

static void Verrouiller(void)
{
    arret_verrouille = 1;
    etat_carte = HEARTBEAT_VERROUILLE;
}

/* REARMEMENT_CMD (0x050) : DB0 séquence, DB1 action (0x01 = réarmement).
 * Réponse REARMEMENT_HAUT/BAS/BORNE : DB0 séquence, DB1 résultat
 * (0 refusé, 1 accepté), DB2 motif du refus (0 si accepté). */
static void TraiterRearmement(const CanTrame *trame)
{
    if (trame->dlc < 1U)
    {
        return;     /* sans séquence, impossible de répondre */
    }

    uint8_t motif = 0;

    if (trame->dlc != 2U || trame->donnees[1] != REARMEMENT_ACTION_DEMANDE)
    {
        motif = CAN_MOTIF_REARMEMENT_INVALIDE;
    }

    /* Chaque tâche peut refuser; la première qui refuse donne le motif */
    for (uint32_t i = 0; i < NB_REARMEMENTS && motif == 0U; i++)
    {
        if (rearmements[i].verifier != NULL)
        {
            motif = rearmements[i].verifier();
        }
    }

    if (motif == 0U)
    {
        /* Accepté : chaque tâche lève son arrêt, aucun mouvement lancé */
        for (uint32_t i = 0; i < NB_REARMEMENTS; i++)
        {
            if (rearmements[i].appliquer != NULL)
            {
                rearmements[i].appliquer();
            }
        }

        arret_verrouille = 0;
        etat_carte = HEARTBEAT_PRET;
    }

    uint8_t reponse[3];

    reponse[0] = trame->donnees[0];
    reponse[1] = (motif == 0U) ? 1U : 0U;
    reponse[2] = motif;

    CanEsa_Envoyer(CAN_ID_REARMEMENT, reponse, 3);
}

/* Trames traitées par la partie commune elle-même.
 * Retourne 1 si la trame ne doit pas aller plus loin. */
static uint8_t TraiterTrameCommune(const CanTrame *trame)
{
    switch (trame->id)
    {
        case HEARTBEAT_RPI:
            rpi_deja_vu = 1;
            dernier_heartbeat_rpi_ms = HAL_GetTick();
            return 1;

        case ARRET_HAUT:
        case ARRET_BAS:
        case ARRET_BORNE:
        case ARRET_RPI:
            /* Verrouillage global, puis la trame continue vers les tâches :
             * chacune arrête ce qui la concerne (T07 : DEL en jaune). */
            Verrouiller();
            return 0;

        case REARMEMENT_CMD:
            TraiterRearmement(trame);
            return 1;

        default:
            return 0;
    }
}

static void Distribuer(const CanTrame *trame)
{
    if (TraiterTrameCommune(trame))
    {
        return;
    }

    for (uint32_t i = 0; i < NB_RECEPTEURS; i++)
    {
        if (recepteurs[i](trame))
        {
            return;
        }
    }
}

/* ========================================================================= */
/* Fonctions publiques                                                       */
/* ========================================================================= */

HAL_StatusTypeDef CanEsa_Init(CAN_HandleTypeDef *hcan)
{
    can = hcan;

    /* Retransmission automatique et sortie automatique du bus-off.
     * CubeMX les a laissées à DISABLE : sans elles, une trame perdue n'est
     * jamais renvoyée et la carte reste muette après un bus-off.
     * À cocher aussi dans CubeMX (CAN1 > Parameter Settings > Basic
     * Parameters) pour que le .ioc soit à jour. */
    can->Init.AutoRetransmission = ENABLE;
    can->Init.AutoBusOff = ENABLE;

    if (HAL_CAN_Init(can) != HAL_OK)
    {
        return HAL_ERROR;
    }

    if (ConfigurerFiltres() != HAL_OK)
    {
        return HAL_ERROR;
    }

    if (HAL_CAN_Start(can) != HAL_OK)
    {
        return HAL_ERROR;
    }

    if (HAL_CAN_ActivateNotification(can, CAN_IT_RX_FIFO0_MSG_PENDING) != HAL_OK)
    {
        return HAL_ERROR;
    }

    /* Premier heartbeat tout de suite, avec l'état « initialisation » :
     * le RPi sait ainsi que la carte vient de (re)démarrer et lui renverra
     * ses consignes (T07) dès qu'elle sera prête. */
    etat_carte = HEARTBEAT_INITIALISATION;
    dernier_heartbeat_ms = HAL_GetTick();
    EnvoyerHeartbeat();

    return HAL_OK;
}

void CanEsa_Task(void)
{
    if (can == NULL)
    {
        return;
    }

    /* 1) Distribuer les trames reçues */
    while (rx_queue != rx_tete)
    {
        CanTrame trame = file_rx[rx_queue];

        rx_queue = (uint8_t)((rx_queue + 1U) % TAILLE_FILE_RX);
        Distribuer(&trame);
    }

    /* 2) Heartbeat toutes les 500 ms */
    if (HAL_GetTick() - dernier_heartbeat_ms >= CAN_PERIODE_HEARTBEAT_MS)
    {
        dernier_heartbeat_ms += CAN_PERIODE_HEARTBEAT_MS;
        EnvoyerHeartbeat();
    }

    /* 3) Envoyer ce qui attend */
    ViderFileEnvoi();

#if CAN_DEL_DIAGNOSTIC
    /* Orange : heartbeat du RPi reçu récemment.
     * Rouge : contrôleur CAN en erreur passive ou en bus-off
     * (souvent : bus non terminé, débit différent ou seul sur le bus). */
    uint32_t esr = can->Instance->ESR;

    HAL_GPIO_WritePin(LD3_GPIO_Port, LD3_Pin, CanEsa_RpiPresent() ? GPIO_PIN_SET : GPIO_PIN_RESET);
    HAL_GPIO_WritePin(LD5_GPIO_Port, LD5_Pin,
                      (esr & (CAN_ESR_BOFF | CAN_ESR_EPVF)) ? GPIO_PIN_SET : GPIO_PIN_RESET);
#endif
}

/* À appeler depuis la boucle principale seulement (pas sous interruption). */
HAL_StatusTypeDef CanEsa_Envoyer(uint16_t id, const uint8_t *donnees, uint8_t dlc)
{
    uint8_t suivant = (uint8_t)((tx_tete + 1U) % TAILLE_FILE_TX);

    if (dlc > 8U || (dlc > 0U && donnees == NULL))
    {
        return HAL_ERROR;
    }

    if (suivant == tx_queue)
    {
        nb_envois_perdus++;     /* file pleine : bus absent depuis longtemps */
        return HAL_BUSY;
    }

    file_tx[tx_tete].id = id;
    file_tx[tx_tete].dlc = dlc;
    memset(file_tx[tx_tete].donnees, 0, sizeof(file_tx[tx_tete].donnees));

    if (dlc > 0U)
    {
        memcpy(file_tx[tx_tete].donnees, donnees, dlc);
    }

    tx_tete = suivant;

    if (can != NULL)
    {
        ViderFileEnvoi();
    }

    return HAL_OK;
}

void CanEsa_DefinirEtat(uint8_t etat)
{
    /* Pendant un arrêt verrouillé, seul « défaut » peut remplacer
     * « arrêt verrouillé ». Le réarmement remet « prêt ». */
    if (arret_verrouille && etat != HEARTBEAT_DEFAUT)
    {
        return;
    }

    etat_carte = etat;
}

void CanEsa_DeclencherArret(uint8_t motif, uint8_t source, uint8_t detail)
{
    CanTrame trame = {0};

    trame.id = CAN_ID_ARRET;
    trame.dlc = 3;
    trame.donnees[0] = motif;
    trame.donnees[1] = source;
    trame.donnees[2] = detail;

    CanEsa_Envoyer(trame.id, trame.donnees, trame.dlc);

    /* La carte ne reçoit pas sa propre trame : on la distribue ici pour que
     * ses tâches s'arrêtent comme les autres cartes. */
    Distribuer(&trame);
}

uint8_t CanEsa_ArretVerrouille(void)
{
    return arret_verrouille;
}

uint8_t CanEsa_LireEtat(void)
{
    return etat_carte;
}

uint8_t CanEsa_RpiPresent(void)
{
    return rpi_deja_vu && (HAL_GetTick() - dernier_heartbeat_rpi_ms) <= CAN_DELAI_PERTE_RPI_MS;
}

uint32_t CanEsa_NbTramesPerdues(void)
{
    return nb_trames_perdues;
}

uint32_t CanEsa_NbEnvoisPerdus(void)
{
    return nb_envois_perdus;
}

/* ========================================================================= */
/* Interruption de réception (appelée par la HAL)                            */
/* ========================================================================= */
void HAL_CAN_RxFifo0MsgPendingCallback(CAN_HandleTypeDef *hcan)
{
    CAN_RxHeaderTypeDef entete;
    uint8_t donnees[8];

    while (HAL_CAN_GetRxFifoFillLevel(hcan, CAN_RX_FIFO0) > 0U)
    {
        if (HAL_CAN_GetRxMessage(hcan, CAN_RX_FIFO0, &entete, donnees) != HAL_OK)
        {
            return;
        }

        /* Seulement les trames de données à ID standard (protocole v1.6) */
        if (entete.IDE != CAN_ID_STD || entete.RTR != CAN_RTR_DATA)
        {
            continue;
        }

        uint8_t suivant = (uint8_t)((rx_tete + 1U) % TAILLE_FILE_RX);

        if (suivant == rx_queue)
        {
            nb_trames_perdues++;    /* boucle principale trop lente */
            continue;
        }

        file_rx[rx_tete].id = (uint16_t)entete.StdId;
        file_rx[rx_tete].dlc = (uint8_t)((entete.DLC <= 8U) ? entete.DLC : 8U);
        memcpy(file_rx[rx_tete].donnees, donnees, 8);
        rx_tete = suivant;
    }
}
