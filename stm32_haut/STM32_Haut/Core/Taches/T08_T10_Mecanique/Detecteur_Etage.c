/*
 * Detecteur_Etage.c
 * Gestion des trois détecteurs d'étage connectés au TCA6416A.
 */

#include <stddef.h>
#include "Detecteur_Etage.h"

/*
 * ClickBoard_ReadPin() accepte les numéros logiques 0 à 7.
 * Dans tca6416a.c, les numéros 0 à 7 accèdent aux bits 0 à 7
 * du deuxième groupe de broches (registre INPUT_PORT1).
 */
static const uint8_t detecteur_pins[DETECTEUR_ETAGE_NB] =
{
    0U,   /* Connecteur / bit 1 */
    1U,   /* Connecteur / bit 2 */
    2U    /* Connecteur / bit 3 */
};

HAL_StatusTypeDef Detecteur_Etage_Init(
    DetecteurEtage_HandleTypeDef *dev,
    ClickBoard_HandleTypeDef *clickboard)
{
    if (dev == NULL || clickboard == NULL || clickboard->tca.hi2c == NULL)
        return HAL_ERROR;

    dev->clickboard = clickboard;

    /* Les trois détecteurs sont des entrées numériques. */
    for (uint8_t i = 0U; i < DETECTEUR_ETAGE_NB; i++)
    {
        HAL_StatusTypeDef status = ClickBoard_PinMode(
            dev->clickboard,
            detecteur_pins[i],
            TCA6416A_INPUT);

        if (status != HAL_OK)
        {
            dev->clickboard = NULL;
            return status;
        }
    }

    return HAL_OK;
}

HAL_StatusTypeDef Detecteur_Etage_Lire(
    DetecteurEtage_HandleTypeDef *dev,
    DetecteurEtage_ID detecteur,
    uint8_t *objet_detecte)
{
    uint8_t niveau = 1U;
    HAL_StatusTypeDef status;

    if (dev == NULL || dev->clickboard == NULL || objet_detecte == NULL)
        return HAL_ERROR;

    if ((uint8_t)detecteur >= DETECTEUR_ETAGE_NB)
        return HAL_ERROR;

    status = ClickBoard_ReadPin(
        dev->clickboard,
        detecteur_pins[(uint8_t)detecteur],
        &niveau);

    if (status != HAL_OK)
        return status;

    /* Actif bas : 0 = objet détecté, 1 = aucun objet. */
    *objet_detecte = (niveau == 0U) ? 1U : 0U;

    return HAL_OK;
}

HAL_StatusTypeDef Detecteur_Etage_LireTous(
    DetecteurEtage_HandleTypeDef *dev,
    uint8_t *masque_detectes)
{
    uint8_t masque = 0U;

    if (dev == NULL || dev->clickboard == NULL || masque_detectes == NULL)
        return HAL_ERROR;

    for (uint8_t i = 0U; i < DETECTEUR_ETAGE_NB; i++)
    {
        uint8_t detecte = 0U;
        HAL_StatusTypeDef status = Detecteur_Etage_Lire(
            dev,
            (DetecteurEtage_ID)i,
            &detecte);

        if (status != HAL_OK)
            return status;

        if (detecte != 0U)
            masque |= (uint8_t)(1U << i);
    }

    *masque_detectes = masque;
    return HAL_OK;
}
