/*
 * t08_t10_mecanique.c
 *
 *  T08 à T10 — mouvements de l'ascenseur, partie STM32 Haut.
 *  Responsable : Sam
 *
 *  Reprend l'initialisation et la boucle du main.c de la branche sam, pour
 *  que ses modules tournent dans le projet commun à côté de T07 et du CAN.
 *
 *  À FAIRE (Sam) — voir protocole CAN v1.6 :
 *    - recevoir ELEVATION_CMD, ROTATION_CMD et BRAS_CMD (0x100, 0x110,
 *      0x120) : les ajouter dans ids_acceptes[] de can_esa.c et les
 *      traiter dans Mecanique_TraiterTrameCan();
 *    - répondre ELEVATION_ETAT, ROTATION_ETAT et BRAS_ETAT (0x200, 0x210,
 *      0x220) avec la séquence reçue en DB0, par CanEsa_Envoyer();
 *    - envoyer ETAGE_DETECTE / ETAGE_ETAT (0x330, 0x331);
 *    - garder ici la position de la rotation (0 à 7) : Module_ROT ne la
 *      garde pas, Rotation_DeplacerVers() reçoit un pointeur vers elle;
 *    - ajouter ses conditions de réarmement dans rearmements[] et appeler
 *      CanEsa_DeclencherArret() sur un défaut critique.
 */

#include "t08_t10_mecanique.h"
#include "carte_config.h"
#include "protocole_can.h"
#include "clickboard_io_mux.h"
#include "Detecteur_Etage.h"
#include "Drive_DC.h"
#include "Module_ASC.h"
#include "Module_ROT.h"
#include "Moteur_Step.h"

#if T08_T10_ACTIF

static ClickBoard_HandleTypeDef clickboard_io;
static DetecteurEtage_HandleTypeDef detecteurs;
static uint8_t detecteurs_prets = 0U;

/* PC4 (STEP) et PB0 (DIR) de la rotation : sorties, à 0 au départ.
 * Configurées ici plutôt que dans le .ioc, commun aux trois cartes :
 * sur le Bas et la Borne, ces broches du PMOD type 3 servent à autre chose. */
static void InitBrochesRotation(void)
{
    GPIO_InitTypeDef init = {0};

    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();

    HAL_GPIO_WritePin(MOTEUR_ROT_STEP_PORT, MOTEUR_ROT_STEP_PIN, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(MOTEUR_ROT_DIR_PORT, MOTEUR_ROT_DIR_PIN, GPIO_PIN_RESET);

    init.Mode = GPIO_MODE_OUTPUT_PP;
    init.Pull = GPIO_NOPULL;
    init.Speed = GPIO_SPEED_FREQ_LOW;

    init.Pin = MOTEUR_ROT_STEP_PIN;
    HAL_GPIO_Init(MOTEUR_ROT_STEP_PORT, &init);

    init.Pin = MOTEUR_ROT_DIR_PIN;
    HAL_GPIO_Init(MOTEUR_ROT_DIR_PORT, &init);
}

#if T08_T10_TEST_BOUTON
/* Démo de Sam sans CAN (reprise de son main.c, branche sam, 11 déc.) :
 * chaque appui sur le bouton bleu (PA0) lance l'étape suivante, quand
 * l'élévation et la rotation sont arrêtées :
 *   1 élévation au niveau 2, 2 rotation vers la position 3,
 *   3 bras déployé, 4 bras rétracté, 5 rotation vers 0,
 *   6 élévation au niveau 1, 7 rien, puis on recommence. */
static uint8_t position_rotation = 0U;      /* gardée ici : Module_ROT garde un pointeur vers elle */

static void TesterBouton(void)
{
    static uint32_t debut_rebond = 0U;
    static GPIO_PinState etat = GPIO_PIN_RESET;
    static GPIO_PinState derniere_lecture = GPIO_PIN_RESET;
    static uint8_t etape = 1U;

    GPIO_PinState lecture = HAL_GPIO_ReadPin(B1_GPIO_Port, B1_Pin);

    if (lecture != derniere_lecture)
    {
        debut_rebond = HAL_GetTick();
        derniere_lecture = lecture;
    }

    if ((HAL_GetTick() - debut_rebond) < 50U || lecture == etat)
    {
        return;
    }

    etat = lecture;

    if (etat != GPIO_PIN_SET || CanEsa_ArretVerrouille())
    {
        return;     /* relâchement, ou carte en arrêt : aucun mouvement */
    }

    if (Stepper_IsBusy(Moteur_ROT) || Stepper_IsBusy(Moteur_ASC))
    {
        return;     /* un moteur bouge encore : appui ignoré, comme chez Sam */
    }

    if (etape > 7U)
    {
        etape = 1U;
    }

    switch (etape)
    {
    case 1: (void)Elevation_AllerNiveau(ELEVATION_NIVEAU_2);          break;
    case 2: (void)Rotation_DeplacerVers(3U, &position_rotation);     break;
    case 3: (void)Bras_Deployer();                                   break;
    case 4: (void)Bras_Retracter();                                  break;
    case 5: (void)Rotation_DeplacerVers(0U, &position_rotation);     break;
    case 6: (void)Elevation_AllerNiveau(ELEVATION_NIVEAU_1);          break;
    default:                                                         break;
    }

    etape++;
}
#endif /* T08_T10_TEST_BOUTON */

#endif /* T08_T10_ACTIF */

void Mecanique_Init(I2C_HandleTypeDef *hi2c)
{
#if T08_T10_ACTIF
    InitBrochesRotation();
    Bras_Init();
    Rotation_Init();

    /* ClickBoard et détecteurs d'étage (code de Sam, sans Error_Handler :
     * une ClickBoard absente ne doit pas bloquer le CAN ni T07). */
    if (TCA6416A_Init(&clickboard_io.tca, hi2c, TCA6416A_ADDR_ADC) == HAL_OK &&
        Detecteur_Etage_Init(&detecteurs, &clickboard_io) == HAL_OK)
    {
        detecteurs_prets = 1U;
        (void)Elevation_Init(&detecteurs);
    }
#else
    (void)hi2c;
#endif
}

void Mecanique_Task(void)
{
#if T08_T10_ACTIF
    Stepper_Update();
    Bras_Update();
    Elevation_Update();     /* ne fait rien si les détecteurs sont absents */

#if T08_T10_TEST_BOUTON
    TesterBouton();
#endif
#endif
}

void Mecanique_ArreterTout(void)
{
#if T08_T10_ACTIF
    Elevation_Arreter();
    Rotation_Arreter();
    Bras_Arreter();
#endif
}

uint8_t Mecanique_DetecteursPrets(void)
{
#if T08_T10_ACTIF
    return detecteurs_prets;
#else
    return 0U;
#endif
}

uint8_t Mecanique_TraiterTrameCan(const CanTrame *trame)
{
#if T08_T10_ACTIF
    switch (trame->id)
    {
        /* Arrêt prioritaire : couper tous les moteurs. La trame continue
         * vers les autres tâches (T07 passe ses DEL en jaune). */
        case ARRET_HAUT:
        case ARRET_BAS:
        case ARRET_BORNE:
        case ARRET_RPI:
            Mecanique_ArreterTout();
            return 0;

        /* À FAIRE (Sam) : ELEVATION_CMD, ROTATION_CMD, BRAS_CMD. */

        default:
            return 0;
    }
#else
    (void)trame;
    return 0;
#endif
}
