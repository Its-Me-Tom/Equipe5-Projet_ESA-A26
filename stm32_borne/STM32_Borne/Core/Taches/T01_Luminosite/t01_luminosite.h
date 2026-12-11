/*
 * t01_luminosite.h
 *
 *  T01 — capteur de lumière ambiante de la borne (STM32 Borne seulement).
 *  Responsable : David. Le pilote est le sien :
 *  Drivers/BSP/CapteurDeLumiere (LDR_Read, photorésistance sur PC5).
 *
 *  Envoie LUMINOSITE_ETAT (0x320, DLC 2) : valeur brute de l'ADC, 0 à 4095,
 *  octet faible d'abord (format lu par l'écran de David sur le RPi).
 *    - toutes les T01_PERIODE_MS (carte_config.h);
 *    - tout de suite sur SYNCHRO_CMD (0x01 capteurs ou 0x03 tous).
 *
 *  Utilisation (main.c) :
 *    T01_Init();   avant CanEsa_Init()
 *    T01_Task();   dans la boucle
 *  Réception CAN : T01_TraiterTrameCan() est dans recepteurs[] de can_esa.c.
 */

#ifndef INC_T01_LUMINOSITE_H_
#define INC_T01_LUMINOSITE_H_

#include "can_esa.h"
#include <stdint.h>

void T01_Init(void);
void T01_Task(void);

/* Retourne toujours 0 : SYNCHRO_CMD sert aussi aux autres tâches */
uint8_t T01_TraiterTrameCan(const CanTrame *trame);

/* Dernière valeur envoyée (0 à 4095) */
uint16_t T01_DerniereValeur(void);

#endif /* INC_T01_LUMINOSITE_H_ */
