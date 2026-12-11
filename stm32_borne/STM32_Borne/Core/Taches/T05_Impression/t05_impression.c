/*
 * t05_impression.c
 *
 *  T05 — impression du billet (voir t05_impression.h).
 *  Liaison CAN autour du pilote de David (ThermalPrinter).
 *
 *  La réception range les deux trames; T05_Task() imprime au tour suivant
 *  de la boucle, après l'envoi de la réponse « validée ».
 *  L'impression bloque la boucle pendant l'envoi sur l'UART (environ 1 ms
 *  par octet à 9600 bauds, quelques centaines d'octets par billet) : les
 *  DEL (T07) et le CAN attendent ce temps-là. L'imprimante ne répond rien :
 *  « envoyée » veut dire que le billet est parti sur l'UART.
 */

#include "t05_impression.h"
#include "thermal_printer.h"
#include "carte_config.h"
#include "protocole_can.h"
#include <stdio.h>

#define NUMERO_MAX      999999UL
#define NB_PLACES       14U

/* Une des deux trames reçues, en attente de l'autre */
typedef struct
{
    uint8_t  recue;
    uint8_t  sequence;
    uint32_t recue_ms;
    uint8_t  octets[7];     /* DB1 à DB7 */
} Moitie;

static Moitie commande;     /* IMPRESSION_CMD  */
static Moitie date;         /* IMPRESSION_DATE */

/* Billet validé, imprimé au prochain T05_Task() */
static uint8_t a_imprimer = 0;
static uint8_t sequence_billet = 0;
static uint32_t numero_billet = 0;
static TP_DateTime date_billet;

static void Repondre(uint8_t sequence, uint8_t resultat, uint8_t erreur)
{
    uint8_t donnees[3] = { sequence, resultat, erreur };
    CanEsa_Envoyer(IMPRESSION_ETAT, donnees, 3);
}

static void Ranger(Moitie *moitie, const CanTrame *trame)
{
    moitie->recue = 1;
    moitie->sequence = trame->donnees[0];
    moitie->recue_ms = HAL_GetTick();

    for (uint32_t i = 0; i < 7U; i++)
    {
        moitie->octets[i] = trame->donnees[i + 1U];
    }
}

static uint8_t DateValide(const uint8_t *d)
{
    /* d : année - 2000, mois, jour, h, min, s */
    return d[1] >= 1U && d[1] <= 12U && d[2] >= 1U && d[2] <= 31U
        && d[3] <= 23U && d[4] <= 59U && d[5] <= 59U;
}

/* Les deux trames de la même séquence sont là : vérifier et préparer */
static void Valider(void)
{
    uint8_t sequence = commande.sequence;
    const uint8_t *c = commande.octets;     /* type, numéro (4), place, réservé */
    const uint8_t *d = date.octets;
    uint32_t numero = (uint32_t)c[1] | ((uint32_t)c[2] << 8)
                    | ((uint32_t)c[3] << 16) | ((uint32_t)c[4] << 24);
    uint8_t place = c[5];
    uint8_t erreur = T05_ERREUR_AUCUNE;

    commande.recue = 0;
    date.recue = 0;

    if (c[0] != T05_TYPE_BILLET)
    {
        erreur = T05_ERREUR_TYPE_INCONNU;
    }
    else if (numero > NUMERO_MAX)
    {
        erreur = T05_ERREUR_NUMERO_INVALIDE;
    }
    else if (place < 1U || place > NB_PLACES)
    {
        erreur = T05_ERREUR_PLACE_INVALIDE;
    }
    else if (!DateValide(d))
    {
        erreur = T05_ERREUR_DATE_INVALIDE;
    }
    else if (a_imprimer)
    {
        erreur = T05_ERREUR_OCCUPEE;
    }

    if (erreur != T05_ERREUR_AUCUNE)
    {
        Repondre(sequence, T05_RESULTAT_ERREUR, erreur);
        return;
    }

    sequence_billet = sequence;
    numero_billet = numero;
    date_billet.year = (uint16_t)(2000U + d[0]);
    date_billet.month = d[1];
    date_billet.day = d[2];
    date_billet.hour = d[3];
    date_billet.minute = d[4];
    a_imprimer = 1;

    Repondre(sequence, T05_RESULTAT_VALIDEE, T05_ERREUR_AUCUNE);
}

static void Imprimer(void)
{
    char code_barres[12];   /* 6 chiffres + marge */

    a_imprimer = 0;
    snprintf(code_barres, sizeof(code_barres), "%06lu", (unsigned long)numero_billet);

    if (TP_PrintTicket(numero_billet, code_barres, &date_billet) == HAL_OK)
    {
        Repondre(sequence_billet, T05_RESULTAT_ENVOYEE, T05_ERREUR_AUCUNE);
    }
    else
    {
        Repondre(sequence_billet, T05_RESULTAT_ERREUR, T05_ERREUR_UART);
    }
}

void T05_Init(void)
{
#if T05_ACTIF
    commande.recue = 0;
    date.recue = 0;
    a_imprimer = 0;
    (void)TP_Init();    /* ESC @ ; sans imprimante, l'UART envoie quand même */
#endif
}

void T05_Task(void)
{
#if T05_ACTIF
    uint32_t maintenant = HAL_GetTick();

    if (a_imprimer)
    {
        Imprimer();
    }

    /* Une trame seule depuis trop longtemps : l'autre est perdue */
    if (commande.recue && maintenant - commande.recue_ms >= T05_DELAI_APPARIEMENT_MS)
    {
        commande.recue = 0;
        Repondre(commande.sequence, T05_RESULTAT_ERREUR, T05_ERREUR_DATE_MANQUANTE);
    }

    if (date.recue && maintenant - date.recue_ms >= T05_DELAI_APPARIEMENT_MS)
    {
        date.recue = 0;
        Repondre(date.sequence, T05_RESULTAT_ERREUR, T05_ERREUR_CMD_MANQUANTE);
    }
#endif
}

uint8_t T05_TraiterTrameCan(const CanTrame *trame)
{
#if T05_ACTIF
    if (trame->id != IMPRESSION_CMD && trame->id != IMPRESSION_DATE)
    {
        return 0;
    }

    uint8_t dlc_attendu = (trame->id == IMPRESSION_CMD) ? 8U : 7U;

    if (trame->dlc < dlc_attendu)
    {
        if (trame->dlc >= 1U)
        {
            Repondre(trame->donnees[0], T05_RESULTAT_ERREUR, T05_ERREUR_DLC);
        }
        return 1;
    }

    /* Une nouvelle trame du même type remplace l'ancienne (renvoi du RPi) */
    Ranger(trame->id == IMPRESSION_CMD ? &commande : &date, trame);

    if (commande.recue && date.recue && commande.sequence == date.sequence)
    {
        Valider();
    }

    return 1;
#else
    (void)trame;
    return 0;
#endif
}
