/*
 * t08_t10_mecanique.h
 *
 *  T08 à T10 — mouvements de l'ascenseur (élévation, rotation, bras),
 *  partie STM32 Haut. Responsable : Sam
 *
 *  Point d'entrée de la tâche dans le projet commun. Les modules de Sam
 *  (branche sam) sont dans ce dossier, sans modification :
 *    Moteur_Step      moteurs pas à pas, non bloquant (élévation, rotation)
 *    Module_ASC       élévation avec les 3 détecteurs d'étage
 *    Module_ROT       rotation, positions 0 à 7
 *    Drive_DC         bras (moteur DC temporisé)
 *    Detecteur_Etage  détecteurs d'étage sur la ClickBoard (TCA6416A)
 *    Types_Communs    états de mouvement communs
 *  Les pilotes de la ClickBoard (TCA6416A, MCP3423, ClickBoard_IO_MUX)
 *  sont dans Drivers/BSP.
 *
 *  Actif seulement sur le Haut (T08_T10_ACTIF dans carte_config.h). Sur
 *  le Bas et la Borne, les fonctions ne font rien.
 *
 *  Utilisation dans main.c :
 *    Mecanique_Init(&hi2c3);   une fois, avant CanEsa_Init()
 *    Mecanique_Task();         à chaque tour de la boucle principale
 *  Les trames CAN arrivent par Mecanique_TraiterTrameCan(), branchée dans
 *  can_esa.c.
 */

#ifndef INC_T08_T10_MECANIQUE_H_
#define INC_T08_T10_MECANIQUE_H_

#include "main.h"
#include "can_esa.h"
#include <stdint.h>

/* Initialise les moteurs et, si la ClickBoard répond, les détecteurs
 * d'étage et l'élévation. Ne bloque jamais la carte : sans ClickBoard,
 * l'élévation refuse simplement tout mouvement. */
void Mecanique_Init(I2C_HandleTypeDef *hi2c);

/* Mise à jour non bloquante des moteurs et des détecteurs. */
void Mecanique_Task(void);

/* Arrête immédiatement les trois mouvements. */
void Mecanique_ArreterTout(void);

/* 1 si la ClickBoard et les détecteurs d'étage ont répondu à l'init. */
uint8_t Mecanique_DetecteursPrets(void);

/* Réception CAN (branchée dans can_esa.c). Pour l'instant : arrêt des
 * moteurs à toute trame ARRET_*. Retourne 0 pour laisser la trame aux
 * autres tâches. */
uint8_t Mecanique_TraiterTrameCan(const CanTrame *trame);

#endif /* INC_T08_T10_MECANIQUE_H_ */
