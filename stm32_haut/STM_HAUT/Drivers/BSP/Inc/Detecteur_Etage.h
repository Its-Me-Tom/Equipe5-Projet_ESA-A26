/*
 * Detecteur_Etage.h
 * Gestion des trois détecteurs d'étage connectés au TCA6416A.
 */

#ifndef BSP_INC_DETECTEUR_ETAGE_H_
#define BSP_INC_DETECTEUR_ETAGE_H_

#include "stm32f4xx_hal.h"
#include "clickboard_io_mux.h"

#define DETECTEUR_ETAGE_NB  3U

/* Identifiants des détecteurs (indexation C : 0, 1 et 2). */
typedef enum
{
    DETECTEUR_ETAGE_1 = 0U,
    DETECTEUR_ETAGE_2,
    DETECTEUR_ETAGE_3
} DetecteurEtage_ID;

/*
 * Le ClickBoard_HandleTypeDef doit déjà contenir un TCA6416A initialisé.
 * Le handle ClickBoard est conservé par pointeur : il n'est pas copié.
 */
typedef struct
{
    ClickBoard_HandleTypeDef *clickboard;
} DetecteurEtage_HandleTypeDef;

/* Configure les trois broches en entrées. */
HAL_StatusTypeDef Detecteur_Etage_Init(
    DetecteurEtage_HandleTypeDef *dev,
    ClickBoard_HandleTypeDef *clickboard);

/*
 * Lit un détecteur.
 * objet_detecte vaut 1 si un objet est détecté, 0 sinon.
 * Les entrées sont actives à l'état bas.
 */
HAL_StatusTypeDef Detecteur_Etage_Lire(
    DetecteurEtage_HandleTypeDef *dev,
    DetecteurEtage_ID detecteur,
    uint8_t *objet_detecte);

/*
 * Lit les trois détecteurs.
 * masque bit 0 = détecteur 1, bit 1 = détecteur 2,
 * masque bit 2 = détecteur 3. Un bit à 1 signifie détecté.
 */
HAL_StatusTypeDef Detecteur_Etage_LireTous(
    DetecteurEtage_HandleTypeDef *dev,
    uint8_t *masque_detectes);

#endif /* BSP_INC_DETECTEUR_ETAGE_H_ */
