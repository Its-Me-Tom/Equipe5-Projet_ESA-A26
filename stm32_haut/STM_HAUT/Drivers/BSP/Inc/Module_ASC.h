/*
 * Module_ASC.h
 * Gestion du mouvement vertical de l'ascenseur.
 */

#ifndef BSP_INC_MODULE_ASC_H_
#define BSP_INC_MODULE_ASC_H_

#include "Types_Communs.h"
#include "Detecteur_Etage.h"

/* Numerotation logicielle 0..2 associee aux detecteurs 1..3. */
#define ELEVATION_NIVEAU_1       0U
#define ELEVATION_NIVEAU_2       1U
#define ELEVATION_NIVEAU_3       2U
#define ELEVATION_NIVEAU_INCONNU 0xFFU

/* Codes retour consultables avec Elevation_ObtenirDefaut(). */
#define ELEVATION_DEFAUT_AUCUN              0U
#define ELEVATION_DEFAUT_LECTURE_CAPTEUR    1U
#define ELEVATION_DEFAUT_CAPTEURS_AMBIGUS   2U
#define ELEVATION_DEFAUT_TIMEOUT            3U
#define ELEVATION_DEFAUT_MOTEUR_INATTENDU   4U

/* Initialise le module et associe les detecteurs deja initialises.
 * HAL_OK est aussi retourne si l'ascenseur est entre deux niveaux;
 * dans ce cas, il faudra le referencer avant de commander un niveau. */
HAL_StatusTypeDef Elevation_Init(DetecteurEtage_HandleTypeDef *detecteurs);

MouvementDemarrage Elevation_AllerNiveau(uint8_t niveau);
MouvementDemarrage Elevation_Soulever(void);
MouvementDemarrage Elevation_Abaisser(void);
void Elevation_Arreter(void);
void Elevation_Update(void);
MouvementEtat Elevation_ObtenirEtat(void);
uint8_t Elevation_ObtenirNiveau(void);
PositionFiabilite Elevation_ObtenirFiabilite(void);
uint8_t Elevation_ObtenirDefaut(void);
MouvementDemarrage Elevation_DecalageHaut(void);
MouvementDemarrage Elevation_ReplacerHaut(void);
MouvementDemarrage Elevation_Prendre_Initial(void);
MouvementDemarrage Elevation_Prendre_Middle(void);
MouvementDemarrage Elevation_Prendre_Final(void);
MouvementDemarrage Elevation_Deposer_Initial(void);
MouvementDemarrage Elevation_Deposer_Middle(void);
MouvementDemarrage Elevation_Deposer_Final(void);

#endif /* BSP_INC_MODULE_ASC_H_ */
