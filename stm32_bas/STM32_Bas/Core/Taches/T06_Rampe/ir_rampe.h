/*
 * ir_rampe.h
 *
 *  T06 — détecteur IR de la rampe d'entrée/sortie et ses deux DEL,
 *  branchés sur le STM32 Bas (le Haut n'est pas branché).
 *  Séparé du code des 14 places (T06_Detection) : rien de partagé.
 *
 *  Matériel : PCB-09 Rampe, connecteur J1, vers les PMOD P11 et P9 du PCB-12
 *    J1-1 P3V3   -> P11 broche 6 (3,3 V)
 *    J1-2 IR_PWM -> P11 broche 1 (IO1_T6) = PB14, TIM12_CH1, 38 kHz
 *    J1-3 IR_OUT -> P11 broche 2 (IO2_T6) = PC8, entrée (TSSP4038, 0 = porteuse reçue)
 *    J1-4 GLED   -> P9  broche 1 (IO1_T3) = PC4, sortie (DEL verte, allumée à 0)
 *    J1-5 RLED   -> P9  broche 4 (IO2_T3) = PB0, sortie (DEL rouge, allumée à 0)
 *    J1-6 GND    -> P11 broche 5 (GND)
 *  Ces broches ne sont pas dans le .ioc : ir_rampe.c les configure lui-même.
 *
 *  Utilisation dans main.c :
 *    IR_Rampe_Init();   une fois, avant CanEsa_Init()
 *    IR_Rampe();        à chaque tour de la boucle principale
 *  Les trames CAN arrivent par IR_Rampe_TraiterTrameCan(), branchée dans
 *  can_esa.c.
 *
 *  Trames envoyées (protocole v1.6, prévues pour le Haut, envoyées ici par le Bas) :
 *    IR_ENTREE_CHANGEMENT 0x310 : indice 0, présence, compteur d'événements
 *    IR_ENTREE_COMPLET    0x311 : présence, compteur, validité, puis 3 octets
 *                                 de diagnostic (voir EnvoyerComplet() dans
 *                                 ir_rampe.c; le RPi lit seulement les 3 premiers)
 *  L'état complet part après la validation au démarrage, à chaque
 *  changement de validité, sur IR_LECTURE_CMD (cible 1, 2 ou 0xFF) ou
 *  SYNCHRO_CMD, et toutes les 60 s.
 *
 *  DEL de la rampe (décidées par le Bas, aucune trame CAN prévue pour elles) :
 *    verte             = rampe libre
 *    rouge             = véhicule sur la rampe
 *    rouge clignotante = lecture non fiable, ou carte en arrêt
 */

#ifndef INC_IR_RAMPE_H_
#define INC_IR_RAMPE_H_

#include "can_esa.h"
#include <stdbool.h>
#include <stdint.h>

void IR_Rampe_Init(void);
void IR_Rampe(void);

/* Présence physique sur la rampe. Retourne false si la lecture n'est
 * pas validée (la présence n'est alors pas écrite). */
bool IR_Rampe_ObtenirPresence(bool *presence);

/* Envoie l'état complet 0x311 au prochain IR_Rampe(). */
void IR_Rampe_ForcerTransmission(void);

/* Réception CAN (branchée dans can_esa.c) : IR_LECTURE_CMD et SYNCHRO_CMD.
 * Retourne toujours 0 : T06_Detection répond aussi à ces trames. */
uint8_t IR_Rampe_TraiterTrameCan(const CanTrame *trame);

#endif /* INC_IR_RAMPE_H_ */
