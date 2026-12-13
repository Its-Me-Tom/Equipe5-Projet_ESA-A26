/*
 * carte_config.h
 *
 *  Identité de la carte et réglages propres à chaque STM32.
 *
 *  Les trois projets (STM32_Haut, STM32_Bas, STM32_Borne) ont le même code.
 *  Ce fichier est le SEUL qui change d'une carte à l'autre : la ligne
 *  « #define CARTE ... » choisit la carte, et tout le reste en découle.
 *
 *  Chaque tâche a sa propre section, avec le nom de son responsable.
 *  Pour ajouter une tâche : copier une section et changer son contenu.
 */

#ifndef INC_CARTE_CONFIG_H_
#define INC_CARTE_CONFIG_H_

#include "protocole_can.h"

/* ========================================================================= */
/* PARTIE COMMUNE — identité de la carte                                     */
/* ========================================================================= */

#define CARTE_HAUT    1
#define CARTE_BAS     2
#define CARTE_BORNE   3

#define CARTE         CARTE_BAS          /* <-- LA ligne à changer par carte */

/* Identifiants CAN propres à la carte (déduits de CARTE) */
#if CARTE == CARTE_HAUT
  #define CARTE_NOM               "HAUT"
  #define CAN_ID_HEARTBEAT        HEARTBEAT_HAUT
  #define CAN_ID_ARRET            ARRET_HAUT
  #define CAN_ID_DEFAUT           DEFAUT_HAUT
  #define CAN_ID_REARMEMENT       REARMEMENT_HAUT
#elif CARTE == CARTE_BAS
  #define CARTE_NOM               "BAS"
  #define CAN_ID_HEARTBEAT        HEARTBEAT_BAS
  #define CAN_ID_ARRET            ARRET_BAS
  #define CAN_ID_DEFAUT           DEFAUT_BAS
  #define CAN_ID_REARMEMENT       REARMEMENT_BAS
#elif CARTE == CARTE_BORNE
  #define CARTE_NOM               "BORNE"
  #define CAN_ID_HEARTBEAT        HEARTBEAT_BORNE
  #define CAN_ID_ARRET            ARRET_BORNE
  #define CAN_ID_DEFAUT           DEFAUT_BORNE
  #define CAN_ID_REARMEMENT       REARMEMENT_BORNE
#else
  #error "CARTE doit valoir CARTE_HAUT, CARTE_BAS ou CARTE_BORNE"
#endif

/* Réglages du gestionnaire CAN commun (can_esa.c) */
#define CAN_PERIODE_HEARTBEAT_MS  500U   /* protocole v1.6 : toutes les 500 ms  */
#define CAN_DELAI_PERTE_RPI_MS    1500U  /* 3 heartbeats du RPi manqués         */
#define CAN_ACCEPTER_TOUT         0      /* 1 = aucun filtre matériel (diagnostic) */

/* DEL de la Discovery utilisées pour le diagnostic du CAN :
 *   PD12 vert = clignote à chaque heartbeat (la carte vit);
 *   PD13 orange = heartbeat du RPi reçu;
 *   PD14 rouge = contrôleur CAN en erreur (bus absent, débit, terminaison).
 * Désactivées sur le Haut : sur le PCB-12, PD12 à PD15 sont aussi les
 * broches EN, DIR, SenseB et SenseA du PMOD des moteurs. */
#if CARTE == CARTE_HAUT
  #define CAN_DEL_DIAGNOSTIC      0
#else
  #define CAN_DEL_DIAGNOSTIC      1
#endif

/* ========================================================================= */
/* T07 — DEL des places et éclairage blanc          Responsable : Tom        */
/* ========================================================================= */
/*
 * Barre de 15 DEL APA102 (PCB-03), branchée sur le PMOD type 2 du PCB-12
 * à travers le PCB-11 (traducteur 3,3 V -> 5 V) :
 *   SPI1 : PA5 = SCK -> CLOCK, PA7 = MOSI -> DATA.
 *   DEL numérotées de 1 à 15 dans l'ordre de la chaîne :
 *     paires   (2, 4 ... 14) = dessus de la plaque -> témoins RGB des places;
 *     impaires (1, 3 ... 15) = dessous de la plaque -> éclairage blanc du
 *                              niveau situé sous la plaque.
 */

#define T07_SPI_HANDLE            hspi1  /* SPI de la barre de DEL            */
#define T07_NB_DEL                15U    /* DEL dans la chaîne                */

/* Luminosité globale APA102 (0 à 31) appliquée à toutes les DEL.
 * 16 = valeur du code de test qui fonctionne. Monter vers 31 seulement si
 * l'alimentation 5 V du PCB-11 supporte le courant (15 DEL à pleine
 * puissance ≈ 0,9 A). */
#define T07_LUMINOSITE_GLOBALE    16U

/* Calibration du blanc en % par canal (point 2 de la fiche T07).
 * Le bleu des DEL RGB est très efficace : R = V = B donne un blanc bleuté.
 * On baisse donc le bleu, et un peu le vert, pour un blanc plus chaud.
 * Plus de jaune : baisser T07_CALIB_BLEU_PCT. Trop jaune : le remonter.
 * 100 / 100 / 100 = aucune correction. */
#define T07_CALIB_ROUGE_PCT       100U
#define T07_CALIB_VERT_PCT        90U
#define T07_CALIB_BLEU_PCT        75U

/* Correction gamma des couleurs des places : 1 = l'orange paraît orange
 * au lieu de jaune; 0 = couleurs envoyées telles quelles. */
#define T07_GAMMA_PLACES          1

/* Démonstration sans RPi : 1 = les places défilent dans tous les états et
 * l'éclairage varie tout seul; les commandes CAN sont ignorées. */
#define T07_MODE_DEMO             0

/* Perte des heartbeats du RPi : 1 = toutes les places passent en « défaut »
 * (jaune clignotant), 0 = les DEL gardent leur dernier état (décision
 * actuelle de l'équipe, à confirmer : point 3 de la fiche T07). */
#define T07_ETAT_SUR_PERTE_RPI    0

/* Arrêt prioritaire (point 3 de la fiche T07, décision de l'équipe) :
 * 1 = dès qu'une trame ARRET_* (0x001 à 0x004) passe sur le bus, toutes
 * les DEL de places clignotent en jaune (Haut : ses DEL de décoration).
 * Les consignes du RPi restent en mémoire et reviennent quand can_esa.c
 * accepte le réarmement (REARMEMENT_CMD, 0x050). L'éclairage blanc ne
 * change pas. 0 = arrêt ignoré par T07. */
#define T07_JAUNE_SUR_ARRET       1

/* Rôle de la plaque pilotée par cette carte.
 * Répartition de l'équipe 5 : chaque STM32 pilote la plaque la plus proche
 * (la fiche T07 v1.1 donnait Bas / Haut / Borne). Les trames ne changent
 * pas. Le RPi doit avoir la même répartition : DEL_CARTES et
 * ECLAIRAGE_CARTES dans rpi/src/models/t07_gestion_eclairage.py. */
#if CARTE == CARTE_BORNE
  /* Sous le stationnement, plaque de l'étage 1 :
   * places 1 à 7 dessus, éclairage du niveau 0 dessous */
  #define T07_A_DES_PLACES        1
  #define T07_PREMIERE_PLACE      1U
  #define T07_NIVEAU_ECLAIRAGE    0U
  #define T07_ID_ACCUSE_DEL       DEL_ETAGE1_ETAT
  #define T07_ID_ACCUSE_ECLAIRAGE ECLAIRAGE_NIVEAU0_ETAT
  #define T07_DISCO               0      /* inutilisé : les DEL paires sont des places */
  #define T07_ORDRE_INVERSE       1      /* vu sur banc : E1.1 allumait la DEL de E1.7 */
#elif CARTE == CARTE_BAS
  /* Au milieu, plaque de l'étage 2 :
   * places 8 à 14 dessus, éclairage du niveau 1 dessous */
  #define T07_A_DES_PLACES        1
  #define T07_PREMIERE_PLACE      8U
  #define T07_NIVEAU_ECLAIRAGE    1U
  #define T07_ID_ACCUSE_DEL       DEL_ETAGE2_ETAT
  #define T07_ID_ACCUSE_ECLAIRAGE ECLAIRAGE_NIVEAU1_ETAT
  #define T07_DISCO               0      /* inutilisé : les DEL paires sont des places */
  #define T07_ORDRE_INVERSE       1      /* même PCB-03 que l'étage 1 : à vérifier sur banc */
#elif CARTE == CARTE_HAUT
  /* Tout en haut, plaque du toit : aucune place dessus, éclairage du
   * niveau 2 dessous. Les DEL paires ne servent qu'à la décoration. */
  #define T07_A_DES_PLACES        0
  #define T07_PREMIERE_PLACE      0U
  #define T07_NIVEAU_ECLAIRAGE    2U
  #define T07_ID_ACCUSE_DEL       0U     /* le Haut ne répond pas à DEL_PLACE_CMD */
  #define T07_ID_ACCUSE_ECLAIRAGE ECLAIRAGE_NIVEAU2_ETAT
  #define T07_DISCO               1      /* 1 = arc-en-ciel sur les DEL paires, 0 = éteintes */
  #define T07_ORDRE_INVERSE       0      /* sans places : l'ordre ne change rien */
#endif

/* T07_ORDRE_INVERSE : 0 = 1re place de la plaque sur la DEL 2 (près du
 * connecteur), 1 = 1re place sur la DEL 14 (ordre des places inversé). */

#define T07_NB_PLACES             7U     /* places par plaque */

/* ========================================================================= */
/* T06 — détection des véhicules par IR (STM32 Bas)                          */
/* ========================================================================= */
/* Code dans Core/Taches/T06_Detection. Une ClickBoard PCB-04 par plaque :
 *   mikroBUS 1 : I2C3 (PA8 SCL, PC9 SDA), PWM 38 kHz PB1 = TIM3_CH4
 *   mikroBUS 2 : I2C1 (PB6 SCL, PB9 SDA), PWM 38 kHz PA1 = TIM2_CH2
 * Cavaliers « Mode » des ClickBoards : PWM. Adresse (S1) : 0x21 ou 0x20,
 * les deux sont essayées. */
#if CARTE == CARTE_BAS
  #define T06_ACTIF               1
#else
  #define T06_ACTIF               0      /* Haut : capteur de rampe pas encore fait */
#endif

/* Canal de la ClickBoard (D1 à D8 du PCB-03, S0-S7 / P0.0-P0.7) -> indice
 * CAN de la place (0 à 13 = places 1 à 14). 0xFF = canal non utilisé.
 * À CORRIGER après l'essai sur la maquette si l'ordre n'est pas le bon. */
#define T06_CANAUX_MIKROBUS2      { 0U, 1U, 2U, 3U, 4U, 5U, 6U, 0xFFU }      /* étage 1 : places 1-7  */
#define T06_CANAUX_MIKROBUS1      { 7U, 8U, 9U, 10U, 11U, 12U, 13U, 0xFFU }  /* étage 2 : places 8-14 */

/* Le TSSP4038 met sa sortie à 0 quand il reçoit la porteuse de 38 kHz.
 * 1 : voiture présente = IR réfléchi par la voiture = sortie à 0.
 * 0 : l'inverse (faisceau coupé par la voiture). À confirmer sur banc. */
#define T06_PRESENCE_NIVEAU_BAS   1

#define T06_ATTENTE_US            600U   /* émetteur allumé avant la lecture (≈ 23 périodes) */
#define T06_LECTURES_CONFIRMATION 3U     /* lectures identiques de suite pour un changement */
#define T06_PERIODE_COMPLET_MS    60000U /* état complet 0x301 toutes les 60 s */
#define T06_DELAI_RECONNEXION_MS  2000U  /* nouvel essai d'une ClickBoard muette */

/* ========================================================================= */
/* T06 — détecteur IR de la rampe et ses DEL (STM32 Bas)                     */
/* ========================================================================= */
/* Code dans Core/Taches/T06_Rampe. PCB-09 Rampe (J1) sur les PMOD P11 et P9 :
 *   IR_PWM -> P11 br. 1 (PB14, TIM12_CH1)   IR_OUT -> P11 br. 2 (PC8)
 *   GLED   -> P9  br. 1 (PC4)               RLED   -> P9  br. 4 (PB0)
 *   P3V3   -> P11 br. 6                     GND    -> P11 br. 5
 * Le protocole met la rampe sur le Haut; ici le Haut n'est pas branché.
 * Une seule carte doit avoir RAMPE_ACTIVE à 1. */
#if CARTE == CARTE_BAS
  #define RAMPE_ACTIVE              1
#else
  #define RAMPE_ACTIVE              0
#endif

/* Même circuit que les places (IR928 + TSSP4038, comme le PCB-03).
 * 1 : véhicule présent = porteuse reçue (IR réfléchi par le véhicule). Sur le
 *     banc, la rampe était rouge sans véhicule avec 0 : rien au-dessus de la
 *     rampe ne renvoie l'IR, contrairement aux places (plaque au-dessus).
 * 0 : véhicule présent = porteuse NON reçue.
 * Si les DEL de la rampe sont à l'envers, changer ici et reflasher.
 * test_t06_03_rampe.py (RPi) affiche ce que lit le capteur et la bonne valeur. */
#define RAMPE_PRESENCE_SI_RECU      1

#define RAMPE_ATTENTE_US            600U   /* porteuse allumée avant la lecture (puis éteinte avant le diagnostic) */
#define RAMPE_PERIODE_MS            10U    /* une mesure toutes les 10 ms */
#define RAMPE_LECTURES_CONFIRMATION 3U     /* mesures identiques de suite pour un changement */
#define RAMPE_PERIODE_COMPLET_MS    60000U /* état complet 0x311 toutes les 60 s */

/* ========================================================================= */
/* Autres tâches : ajouter ici leur section (T01, T05)                       */
/* ========================================================================= */

#endif /* INC_CARTE_CONFIG_H_ */
