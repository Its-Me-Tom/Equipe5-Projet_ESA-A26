/*
 * Drive_DC.c
 * Pilote temporise non bloquant du moteur DC du bras.
 */

#include "Drive_DC.h"
#include "main.h"

/* Broches de commande du driver moteur.
 * PD14 et PD15 correspondent aussi aux DEL LD5 et LD6 de la carte DISC1. */
#define BRAS_DIR_GPIO_Port       GPIOD
#define BRAS_DIR_Pin             GPIO_PIN_14
#define BRAS_ENABLE_GPIO_Port    GPIOD
#define BRAS_ENABLE_Pin          GPIO_PIN_15

/* Hypotheses de polarite a verifier avec le driver moteur utilise.
 * Inverser ces valeurs au besoin si le sens ou l'activation est inverse. */
#define BRAS_DIR_DEPLOYER        GPIO_PIN_SET
#define BRAS_DIR_RETRACTER       GPIO_PIN_RESET
#define BRAS_ENABLE_ACTIF        GPIO_PIN_SET
#define BRAS_ENABLE_INACTIF      GPIO_PIN_RESET

static uint8_t s_initialise = 0U;
static uint32_t s_debut_mouvement = 0U;
static MouvementEtat s_etat = MVT_INACTIF;
static BrasPosition s_position = BRAS_POSITION_INCONNUE;
static BrasPosition s_position_cible = BRAS_POSITION_INCONNUE;
static uint8_t s_defaut = BRAS_DEFAUT_AUCUN;

static MouvementDemarrage Bras_Demarrer(GPIO_PinState direction,
                                        BrasPosition position_cible)
{
    if (s_initialise == 0U || s_etat == MVT_EN_COURS)
    {
        return MVT_REFUSE;
    }

    /* Si le bras est deja a cette position estimee, aucun mouvement n'est requis. */
    if (s_position == position_cible)
    {
        s_etat = MVT_TERMINE;
        return MVT_ACCEPTE;
    }

    /* Couper l'enable avant de modifier la direction. */
    HAL_GPIO_WritePin(BRAS_ENABLE_GPIO_Port,
                      BRAS_ENABLE_Pin,
                      BRAS_ENABLE_INACTIF);

    HAL_GPIO_WritePin(BRAS_DIR_GPIO_Port, BRAS_DIR_Pin, direction);
    HAL_GPIO_WritePin(BRAS_ENABLE_GPIO_Port,
                      BRAS_ENABLE_Pin,
                      BRAS_ENABLE_ACTIF);

    s_debut_mouvement = HAL_GetTick();
    s_position_cible = position_cible;
    s_position = BRAS_EN_MOUVEMENT;
    s_etat = MVT_EN_COURS;
    s_defaut = BRAS_DEFAUT_AUCUN;

    return MVT_ACCEPTE;
}

void Bras_Init(void)
{
    GPIO_InitTypeDef GPIO_InitStruct = {0};

    __HAL_RCC_GPIOD_CLK_ENABLE();

    /* PD14 = direction, PD15 = enable. */
    GPIO_InitStruct.Pin = BRAS_DIR_Pin | BRAS_ENABLE_Pin;
    GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
    GPIO_InitStruct.Pull = GPIO_NOPULL;
    GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOD, &GPIO_InitStruct);

    /* Le driver moteur est desactive au demarrage. */
    HAL_GPIO_WritePin(BRAS_ENABLE_GPIO_Port,
                      BRAS_ENABLE_Pin,
                      BRAS_ENABLE_INACTIF);
    HAL_GPIO_WritePin(BRAS_DIR_GPIO_Port,
                      BRAS_DIR_Pin,
                      BRAS_DIR_RETRACTER);

    s_debut_mouvement = 0U;
    s_etat = MVT_INACTIF;
    s_position = BRAS_POSITION_INCONNUE;
    s_position_cible = BRAS_POSITION_INCONNUE;
    s_defaut = BRAS_DEFAUT_AUCUN;
    s_initialise = 1U;
}

MouvementDemarrage Bras_Deployer(void)
{
    return Bras_Demarrer(BRAS_DIR_DEPLOYER, BRAS_DEPLOYE_ESTIME);
}

MouvementDemarrage Bras_Retracter(void)
{
    return Bras_Demarrer(BRAS_DIR_RETRACTER, BRAS_RETRACTE_ESTIME);
}

void Bras_Arreter(void)
{
    if (s_initialise == 0U)
    {
        return;
    }

    HAL_GPIO_WritePin(BRAS_ENABLE_GPIO_Port,
                      BRAS_ENABLE_Pin,
                      BRAS_ENABLE_INACTIF);

    if (s_etat == MVT_EN_COURS)
    {
        /* Sans capteur de position, l'arret anticipe rend la position inconnue. */
        s_position = BRAS_POSITION_INCONNUE;
        s_position_cible = BRAS_POSITION_INCONNUE;
        s_etat = MVT_INTERROMPU;
    }
}

void Bras_Update(void)
{
    if (s_initialise == 0U || s_etat != MVT_EN_COURS)
    {
        return;
    }

    /* Soustraction non signee: fonctionne aussi lors du debordement de HAL_GetTick(). */
    if ((uint32_t)(HAL_GetTick() - s_debut_mouvement) >=
        BRAS_DUREE_MOUVEMENT_MS)
    {
        HAL_GPIO_WritePin(BRAS_ENABLE_GPIO_Port,
                          BRAS_ENABLE_Pin,
                          BRAS_ENABLE_INACTIF);

        s_position = s_position_cible;
        s_position_cible = BRAS_POSITION_INCONNUE;
        s_etat = MVT_TERMINE;
    }
}

MouvementEtat Bras_ObtenirEtat(void)
{
    return s_etat;
}

BrasPosition Bras_ObtenirPosition(void)
{
    return s_position;
}

uint8_t Bras_ObtenirDefaut(void)
{
    return s_defaut;
}
