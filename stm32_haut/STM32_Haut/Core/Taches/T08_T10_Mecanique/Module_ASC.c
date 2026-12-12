/*
 * Module_ASC.c
 * Gestion non bloquante de l'elevation a l'aide des detecteurs d'etage.
 */

#include "Module_ASC.h"
#include "Moteur_Step.h"
#include <stddef.h>

/* A AJUSTER selon le sens reel du pilote et la vitesse mecanique.
 * Si la cabine descend lorsque ELEVATION_DIR_MONTER est utilise, inverser
 * les deux niveaux logiques ci-dessous. */
#define ELEVATION_DIR_MONTER          GPIO_PIN_RESET
#define ELEVATION_DIR_DESCENDRE       GPIO_PIN_SET
#define ELEVATION_STEP_PERIOD_MS      2U			//2ms de periode equivaut environ a 500Hz ou 500 steps par secondes
#define ELEVATION_TIMEOUT_MS          50000U
#define ELEVATION_CONFIRMATIONS       3U

static DetecteurEtage_HandleTypeDef *s_detecteurs = NULL;
static uint8_t s_niveau_actuel = ELEVATION_NIVEAU_INCONNU;
static uint8_t s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
static MouvementEtat s_etat = MVT_INACTIF;
static PositionFiabilite s_fiabilite = POSITION_INCONNUE;
static uint8_t s_defaut = ELEVATION_DEFAUT_AUCUN;
static uint32_t s_debut_mouvement = 0U;
static uint8_t s_confirmations_cible = 0U;

/* Retourne 0, 1 ou 2 si un seul detecteur est actif; sinon 0xFF. */
static uint8_t NiveauDepuisMasque(uint8_t masque)
{
    switch (masque & 0x07U)
    {
        case 0x01U: return ELEVATION_NIVEAU_1;
        case 0x02U: return ELEVATION_NIVEAU_2;
        case 0x04U: return ELEVATION_NIVEAU_3;
        default:   return ELEVATION_NIVEAU_INCONNU;
    }
}

static void MarquerPositionInconnue(void)
{
    s_niveau_actuel = ELEVATION_NIVEAU_INCONNU;
    s_fiabilite = POSITION_INCONNUE;
}

static void ArreterSurDefaut(uint8_t code_defaut)
{
    Stepper_StopMove(Moteur_ASC);
    MarquerPositionInconnue();
    s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
    s_confirmations_cible = 0U;
    s_defaut = code_defaut;
    s_etat = MVT_DEFAUT;
}

HAL_StatusTypeDef Elevation_Init(DetecteurEtage_HandleTypeDef *detecteurs)
{
    uint8_t masque = 0U;
    HAL_StatusTypeDef status;

    if (detecteurs == NULL)
        return HAL_ERROR;

    if (Stepper_IsBusy(Moteur_ASC))
        Stepper_StopMove(Moteur_ASC);

    s_detecteurs = detecteurs;
    s_niveau_actuel = ELEVATION_NIVEAU_INCONNU;
    s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
    s_etat = MVT_INACTIF;
    s_fiabilite = POSITION_INCONNUE;
    s_defaut = ELEVATION_DEFAUT_AUCUN;
    s_confirmations_cible = 0U;

    status = Detecteur_Etage_LireTous(s_detecteurs, &masque);
    if (status != HAL_OK)
    {
        s_defaut = ELEVATION_DEFAUT_LECTURE_CAPTEUR;
        s_etat = MVT_DEFAUT;
        return status;
    }

    if (masque == 0U)
    {
        /* L'ascenseur peut demarrer entre deux detecteurs. */
        return HAL_OK;
    }

    s_niveau_actuel = NiveauDepuisMasque(masque);
    if (s_niveau_actuel == ELEVATION_NIVEAU_INCONNU)
    {
        s_defaut = ELEVATION_DEFAUT_CAPTEURS_AMBIGUS;
        s_etat = MVT_DEFAUT;
        return HAL_ERROR;
    }

    s_fiabilite = REFERENCE_CAPTEUR_DETECTEE;
    return HAL_OK;
}

MouvementDemarrage Elevation_AllerNiveau(uint8_t niveau)
{
    uint8_t masque = 0U;
    uint8_t niveau_detecte;
    GPIO_PinState direction;

    if (niveau > ELEVATION_NIVEAU_3)
        return MVT_REFUSE;

    if (s_etat == MVT_EN_COURS || Stepper_IsBusy(Moteur_ASC))
        return MVT_REFUSE;

    /* Rafraichir la position si un detecteur est actuellement actif. */
    if (Detecteur_Etage_LireTous(s_detecteurs, &masque) != HAL_OK)
    {
        s_defaut = ELEVATION_DEFAUT_LECTURE_CAPTEUR;
        MarquerPositionInconnue();
        s_etat = MVT_DEFAUT;
        return MVT_REFUSE;
    }

    if (masque != 0U)
    {
        niveau_detecte = NiveauDepuisMasque(masque);
        if (niveau_detecte == ELEVATION_NIVEAU_INCONNU)
        {
            s_defaut = ELEVATION_DEFAUT_CAPTEURS_AMBIGUS;
            MarquerPositionInconnue();
            s_etat = MVT_DEFAUT;
            return MVT_REFUSE;
        }

        s_niveau_actuel = niveau_detecte;
        s_fiabilite = REFERENCE_CAPTEUR_DETECTEE;
    }

    /* Sans position de depart connue, le sens de deplacement est ambigu. */
    if (s_niveau_actuel == ELEVATION_NIVEAU_INCONNU)
        return MVT_REFUSE;

    if (niveau == s_niveau_actuel)
    {
        s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
        s_etat = MVT_TERMINE;
        s_defaut = ELEVATION_DEFAUT_AUCUN;
        return MVT_ACCEPTE;
    }

    direction = (niveau > s_niveau_actuel) ?
                ELEVATION_DIR_MONTER : ELEVATION_DIR_DESCENDRE;

    s_niveau_cible = niveau;
    s_confirmations_cible = 0U;
    s_debut_mouvement = HAL_GetTick();
    s_defaut = ELEVATION_DEFAUT_AUCUN;

    Stepper_StartContinuousMove(
        Moteur_ASC,
        direction,
        ELEVATION_STEP_PERIOD_MS);

    if (!Stepper_IsBusy(Moteur_ASC))
    {
        s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
        return MVT_REFUSE;
    }

    s_etat = MVT_EN_COURS;
    return MVT_ACCEPTE;
}

/* Soulever/abaisser deplacement vers le niveau adjacent, capteur a l'appui. */
MouvementDemarrage Elevation_Soulever(void)
{
    if (s_niveau_actuel == ELEVATION_NIVEAU_INCONNU ||
        s_niveau_actuel >= ELEVATION_NIVEAU_3)
        return MVT_REFUSE;

    return Elevation_AllerNiveau((uint8_t)(s_niveau_actuel + 1U));
}

MouvementDemarrage Elevation_Abaisser(void)
{
    if (s_niveau_actuel == ELEVATION_NIVEAU_INCONNU ||
        s_niveau_actuel == ELEVATION_NIVEAU_1)
        return MVT_REFUSE;

    return Elevation_AllerNiveau((uint8_t)(s_niveau_actuel - 1U));
}

void Elevation_Arreter(void)
{
    if (s_etat == MVT_EN_COURS || Stepper_IsBusy(Moteur_ASC))
    {
        Stepper_StopMove(Moteur_ASC);
        MarquerPositionInconnue();
        s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
        s_confirmations_cible = 0U;
        s_etat = MVT_INTERROMPU;
    }
}

void Elevation_Update(void)
{
    uint8_t masque = 0U;
    HAL_StatusTypeDef status;

    if (s_detecteurs == NULL)
        return;

    if (s_etat != MVT_EN_COURS)
    {
        /* Actualiser la position a l'arret si un seul detecteur est actif. */
        status = Detecteur_Etage_LireTous(s_detecteurs, &masque);
        if (status != HAL_OK)
        {
            s_defaut = ELEVATION_DEFAUT_LECTURE_CAPTEUR;
            MarquerPositionInconnue();
            if (s_etat != MVT_DEFAUT)
                s_etat = MVT_DEFAUT;
            return;
        }

        if (masque != 0U)
        {
            uint8_t niveau = NiveauDepuisMasque(masque);
            if (niveau != ELEVATION_NIVEAU_INCONNU)
            {
                s_niveau_actuel = niveau;
                s_fiabilite = REFERENCE_CAPTEUR_DETECTEE;
                if (s_etat == MVT_INACTIF || s_etat == MVT_INTERROMPU)
                    s_defaut = ELEVATION_DEFAUT_AUCUN;
            }
            else
            {
                s_defaut = ELEVATION_DEFAUT_CAPTEURS_AMBIGUS;
                MarquerPositionInconnue();
                s_etat = MVT_DEFAUT;
            }
        }
        return;
    }

    /* Une coupure du moteur non demandee par ce module est une interruption. */
    if (!Stepper_IsBusy(Moteur_ASC))
    {
        MarquerPositionInconnue();
        s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
        s_etat = MVT_INTERROMPU;
        s_defaut = ELEVATION_DEFAUT_MOTEUR_INATTENDU;
        return;
    }

    if ((HAL_GetTick() - s_debut_mouvement) >= ELEVATION_TIMEOUT_MS)
    {
        ArreterSurDefaut(ELEVATION_DEFAUT_TIMEOUT);
        return;
    }

    status = Detecteur_Etage_LireTous(s_detecteurs, &masque);
    if (status != HAL_OK)
    {
        ArreterSurDefaut(ELEVATION_DEFAUT_LECTURE_CAPTEUR);
        return;
    }

    /* Le bit cible doit etre detecte plusieurs lectures consecutives. */
    if ((masque & (uint8_t)(1U << s_niveau_cible)) != 0U)
    {
        if (s_confirmations_cible < ELEVATION_CONFIRMATIONS)
            s_confirmations_cible++;
    }
    else
    {
        s_confirmations_cible = 0U;
    }

    if (s_confirmations_cible >= ELEVATION_CONFIRMATIONS)
    {
        Stepper_StopMove(Moteur_ASC);
        s_niveau_actuel = s_niveau_cible;
        s_niveau_cible = ELEVATION_NIVEAU_INCONNU;
        s_fiabilite = REFERENCE_CAPTEUR_DETECTEE;
        s_defaut = ELEVATION_DEFAUT_AUCUN;
        s_etat = MVT_TERMINE;
        s_confirmations_cible = 0U;
    }
}

MouvementEtat Elevation_ObtenirEtat(void)
{
    return s_etat;
}

uint8_t Elevation_ObtenirNiveau(void)
{
    return s_niveau_actuel;
}

PositionFiabilite Elevation_ObtenirFiabilite(void)
{
    return s_fiabilite;
}

uint8_t Elevation_ObtenirDefaut(void)
{
    return s_defaut;
}

MouvementDemarrage Elevation_DecalageHaut(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

	if(Stepper_IsBusy(Moteur_ROT))
	{
		return MVT_REFUSE;
	}

	Stepper_StartMove(
	        Moteur_ASC,
	        200,
			ELEVATION_DIR_MONTER,
	        20,
	        &position_bidon,
	        1);
	s_etat = MVT_EN_COURS;
	    return MVT_ACCEPTE;
}


MouvementDemarrage Elevation_ReplacerHaut(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

		if(Stepper_IsBusy(Moteur_ROT))
		{
			return MVT_REFUSE;
		}

		Stepper_StartMove(
		        Moteur_ASC,
		        200,
				ELEVATION_DIR_DESCENDRE,
		        20,
		        &position_bidon,
		        1);
		s_etat = MVT_EN_COURS;
		    return MVT_ACCEPTE;
}
MouvementDemarrage Elevation_Prendre_Initial(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

		if(Stepper_IsBusy(Moteur_ROT))
		{
			return MVT_REFUSE;
		}

		Stepper_StartMove(
		        Moteur_ASC,
		        400,
				ELEVATION_DIR_DESCENDRE,
		        20,
		        &position_bidon,
		        1);
		s_etat = MVT_EN_COURS;
		    return MVT_ACCEPTE;
}
MouvementDemarrage Elevation_Prendre_Middle(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

		if(Stepper_IsBusy(Moteur_ROT))
		{
			return MVT_REFUSE;
		}

		Stepper_StartMove(
		        Moteur_ASC,
		        600,
				ELEVATION_DIR_MONTER,
		        20,
		        &position_bidon,
		        1);
		s_etat = MVT_EN_COURS;
		    return MVT_ACCEPTE;
}
MouvementDemarrage Elevation_Prendre_Final(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

		if(Stepper_IsBusy(Moteur_ROT))
		{
			return MVT_REFUSE;
		}

		Stepper_StartMove(
		        Moteur_ASC,
		        200,
				ELEVATION_DIR_DESCENDRE,
		        20,
		        &position_bidon,
		        1);
		s_etat = MVT_EN_COURS;
		    return MVT_ACCEPTE;
}


MouvementDemarrage Elevation_Deposer_Initial(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

	if(Stepper_IsBusy(Moteur_ROT))
	{
		return MVT_REFUSE;
	}

	Stepper_StartMove(
	        Moteur_ASC,
	        200,
			ELEVATION_DIR_MONTER,
	        20,
	        &position_bidon,
	        1);
	s_etat = MVT_EN_COURS;
	    return MVT_ACCEPTE;
}
MouvementDemarrage Elevation_Deposer_Middle(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

		if(Stepper_IsBusy(Moteur_ROT))
		{
			return MVT_REFUSE;
		}

		Stepper_StartMove(
		        Moteur_ASC,
		        600,
				ELEVATION_DIR_DESCENDRE,
		        20,
		        &position_bidon,
		        1);
		s_etat = MVT_EN_COURS;
		    return MVT_ACCEPTE;
}
MouvementDemarrage Elevation_Deposer_Final(void)
{
	uint8_t position_bidon; //j'ai besoin d'une variable position pour que le mouvement marche, mais c'est inutile pour l'ascenseur

		if(Stepper_IsBusy(Moteur_ROT))
		{
			return MVT_REFUSE;
		}

		Stepper_StartMove(
		        Moteur_ASC,
		        400,
				ELEVATION_DIR_MONTER,
		        20,
		        &position_bidon,
		        1);
		s_etat = MVT_EN_COURS;
		    return MVT_ACCEPTE;
}
