/*
 * t01_luminosite.c
 *
 *  T01 — capteur de lumière ambiante de la borne (voir t01_luminosite.h).
 *  Liaison CAN autour du pilote de David (CapteurDeLumiere).
 *
 *  Non bloquant : une lecture dure quelques dizaines de microsecondes.
 */

#include "t01_luminosite.h"
#include "CapteurDeLumiere.h"
#include "carte_config.h"
#include "protocole_can.h"

/* SYNCHRO_CMD, DB0 */
#define SYNCHRO_CAPTEURS    0x01U
#define SYNCHRO_TOUS        0x03U

static uint32_t dernier_envoi_ms = 0;
static uint8_t a_envoyer = 0;
static uint16_t derniere_valeur = 0;

/* Moyenne de T01_NB_LECTURES lectures : moins de bruit près des seuils de
 * l'écran (la luminosité de l'écran change par paliers). */
static uint16_t Mesurer(void)
{
    uint32_t somme = 0;

    for (uint32_t i = 0; i < T01_NB_LECTURES; i++)
    {
        somme += LDR_Read();
    }

    return (uint16_t)(somme / T01_NB_LECTURES);
}

static void Envoyer(void)
{
    derniere_valeur = Mesurer();

    uint8_t donnees[2] =
    {
        (uint8_t)(derniere_valeur & 0xFFU),     /* octet faible d'abord */
        (uint8_t)(derniere_valeur >> 8)
    };

    CanEsa_Envoyer(LUMINOSITE_ETAT, donnees, 2);
    dernier_envoi_ms = HAL_GetTick();
}

void T01_Init(void)
{
#if T01_ACTIF
    dernier_envoi_ms = HAL_GetTick();
    a_envoyer = 1;      /* première valeur dès que le CAN tourne */
#endif
}

void T01_Task(void)
{
#if T01_ACTIF
    if (a_envoyer || (HAL_GetTick() - dernier_envoi_ms >= T01_PERIODE_MS))
    {
        a_envoyer = 0;
        Envoyer();
    }
#endif
}

uint8_t T01_TraiterTrameCan(const CanTrame *trame)
{
#if T01_ACTIF
    if (trame->id == SYNCHRO_CMD && trame->dlc >= 1U
            && (trame->donnees[0] == SYNCHRO_CAPTEURS || trame->donnees[0] == SYNCHRO_TOUS))
    {
        a_envoyer = 1;
    }
#else
    (void)trame;
#endif
    return 0;
}

uint16_t T01_DerniereValeur(void)
{
    return derniere_valeur;
}
