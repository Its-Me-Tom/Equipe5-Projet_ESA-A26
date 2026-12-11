/*
 * t06_detection.h
 *
 *  T06 — détection des véhicules par infrarouge, partie STM32 Bas.
 *
 *  Contrat : « ESA_Interfaces_logicielles_T06_Detection_véhicule_v1.1 ».
 *  T06 donne au RPi l'état PHYSIQUE des 14 places (présence ou absence);
 *  il ne décide pas si une place est libre, réservée ou occupée.
 *
 *  Matériel, une plaque PCB-03 par ClickBoard PCB-04 :
 *    mikroBUS 1 : I2C3 (PA8, PC9), PWM PB1 = TIM3_CH4
 *    mikroBUS 2 : I2C1 (PB6, PB9), PWM PA1 = TIM2_CH2
 *  Le PWM à 38 kHz passe par le multiplexeur de la ClickBoard (J2) et
 *  allume l'émetteur IR d'une seule place à la fois. Les récepteurs
 *  TSSP4038 arrivent sur le port 0 de l'expandeur TCA6416A (J1).
 *  Le canal du multiplexeur est choisi par le port 1 (P1.0-P1.2 = canal,
 *  P1.3 = EN_B, actif à 0).
 *
 *  Utilisation dans main.c :
 *    IR_Init();               une fois, avant CanEsa_Init()
 *    IR_Task();               à chaque tour de la boucle principale
 *  Les trames CAN arrivent par IR_TraiterTrameCan(), branchée dans
 *  can_esa.c.
 *
 *  Trames envoyées (protocole v1.6) :
 *    IR_BAS_CHANGEMENT 0x300 : indice, présence, compteur d'événements
 *    IR_BAS_COMPLET    0x301 : masque 0-7, masque 8-13, compteur, validité,
 *                              validité par étage (DLC 5 : bit 0 = E1, bit 1 = E2)
 *  L'état complet part après la validation au démarrage, à chaque
 *  changement de validité, sur IR_LECTURE_CMD ou SYNCHRO_CMD, et toutes
 *  les 60 s.
 *
 *  Actif seulement sur le Bas (T06_ACTIF dans carte_config.h). Le capteur
 *  de la rampe (STM32 Haut) n'est pas encore fait.
 */

#ifndef INC_T06_DETECTION_H_
#define INC_T06_DETECTION_H_

#include "can_esa.h"
#include <stdbool.h>
#include <stdint.h>

#define IR_NB_PLACES        14U
#define IR_PLACES_PAR_ETAGE 7U        /* indices 0-6 : étage 1, 7-13 : étage 2 */

/* Interface du contrat T06 (section 4) */
void IR_Init(void);
void IR_Task(void);
void IR_ForcerTransmission(void);
void IR_TraiterDemandeCAN(uint8_t cible);
bool IR_ObtenirPresence(uint8_t indice, bool *presence);

/* Réception CAN (branchée dans can_esa.c) : IR_LECTURE_CMD et
 * SYNCHRO_CMD. Retourne 1 si la trame est traitée par T06 seulement. */
uint8_t IR_TraiterTrameCan(const CanTrame *trame);

#endif /* INC_T06_DETECTION_H_ */
