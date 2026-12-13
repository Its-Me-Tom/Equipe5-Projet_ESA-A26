/*
 * t05_impression.h
 *
 *  T05 — impression du billet de stationnement (STM32 Borne seulement).
 *  Responsable : David. Le pilote est le sien :
 *  Drivers/BSP/ThermalPrinter (TP_Init, TP_PrintTicket; imprimante MC206H
 *  sur USART3, PD8 TX / PB11 RX, 9600 bauds 8N1).
 *
 *  Le RPi envoie deux trames avec la MÊME séquence (DB0), dans n'importe
 *  quel ordre :
 *    IMPRESSION_CMD  (0x360, DLC 8) : séq, type (0x01 = billet),
 *                                     numéro (4 octets, octet faible d'abord),
 *                                     place 1 à 14, réservé
 *    IMPRESSION_DATE (0x361, DLC 7) : séq, année - 2000, mois, jour, h, min, s
 *
 *  Réponses IMPRESSION_ETAT (0x230, DLC 3) : séq, résultat, code d'erreur
 *    1) résultat T05_RESULTAT_VALIDEE : les deux trames sont là et valides;
 *    2) résultat T05_RESULTAT_ENVOYEE : le billet est parti sur l'UART.
 *    En cas d'erreur : une seule réponse, résultat T05_RESULTAT_ERREUR et
 *    un code T05_ERREUR_*.
 *  Le RPi attend les deux réponses (rpi/models/t05_impression.py).
 *
 *  Le billet (pilote de David) : « TICKET », le numéro sur 6 chiffres en
 *  grand, un code-barres Code128 du même numéro, puis la date et l'heure.
 *
 *  Utilisation (main.c) :
 *    T05_Init();   avant CanEsa_Init() (réinitialise l'imprimante, 100 ms)
 *    T05_Task();   dans la boucle
 *  Réception CAN : T05_TraiterTrameCan() est dans recepteurs[] de can_esa.c.
 */

#ifndef INC_T05_IMPRESSION_H_
#define INC_T05_IMPRESSION_H_

#include "can_esa.h"
#include <stdint.h>

/* IMPRESSION_ETAT, DB1 : résultat */
#define T05_RESULTAT_ERREUR             0x00U
#define T05_RESULTAT_VALIDEE            0x01U
#define T05_RESULTAT_ENVOYEE            0x02U

/* IMPRESSION_ETAT, DB2 : code d'erreur (0 si aucune) */
#define T05_ERREUR_AUCUNE               0x00U
#define T05_ERREUR_TYPE_INCONNU         0x01U   /* type différent de 0x01      */
#define T05_ERREUR_NUMERO_INVALIDE      0x02U   /* numéro plus grand que 999999 */
#define T05_ERREUR_PLACE_INVALIDE       0x03U   /* place hors de 1 à 14        */
#define T05_ERREUR_DATE_INVALIDE        0x04U
#define T05_ERREUR_DATE_MANQUANTE       0x05U   /* IMPRESSION_CMD seule        */
#define T05_ERREUR_CMD_MANQUANTE        0x06U   /* IMPRESSION_DATE seule       */
#define T05_ERREUR_DLC                  0x07U   /* trame trop courte           */
#define T05_ERREUR_UART                 0x08U   /* envoi à l'imprimante raté   */
#define T05_ERREUR_OCCUPEE              0x09U   /* un billet attend déjà       */

#define T05_TYPE_BILLET                 0x01U

void T05_Init(void);
void T05_Task(void);
uint8_t T05_TraiterTrameCan(const CanTrame *trame);

#endif /* INC_T05_IMPRESSION_H_ */
