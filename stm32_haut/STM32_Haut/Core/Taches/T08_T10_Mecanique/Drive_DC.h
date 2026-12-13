/*
 * Drive_DC.h
 * Pilote du moteur DC du bras.
 */

#ifndef BSP_INC_DRIVE_DC_H_
#define BSP_INC_DRIVE_DC_H_

#include "Types_Communs.h"
#include <stdint.h>

/* Duree pendant laquelle le moteur reste active a chaque commande. */
#define BRAS_DUREE_MOUVEMENT_MS 3000U

/* Aucun code de defaut detecte par ce pilote temporise. */
#define BRAS_DEFAUT_AUCUN 0U

typedef enum
{
    BRAS_POSITION_INCONNUE = 0,
    BRAS_RETRACTE_ESTIME,
    BRAS_DEPLOYE_ESTIME,
    BRAS_EN_MOUVEMENT
} BrasPosition;

/* Initialise les sorties PD14 (direction) et PD15 (enable). */
void Bras_Init(void);

/* Lance un deploiement ou un retrait pendant 3 secondes.
 * Retourne MVT_REFUSE si le pilote n'est pas initialise ou si le bras bouge deja. */
MouvementDemarrage Bras_Deployer(void);
MouvementDemarrage Bras_Retracter(void);

/* Coupe immediatement l'alimentation du moteur. */
void Bras_Arreter(void);

/* A appeler regulierement dans la boucle while(1) pour terminer le mouvement. */
void Bras_Update(void);

MouvementEtat Bras_ObtenirEtat(void);
BrasPosition Bras_ObtenirPosition(void);
uint8_t Bras_ObtenirDefaut(void);

#endif /* BSP_INC_DRIVE_DC_H_ */
