#include "Module_ROT.h"
#include "Moteur_Step.h"
#include <stddef.h>

#define ROT_PERIODE_MS       40U
#define DIST_ESPACE_STEPS    25U

/*
 * Le module garde le pointeur fourni par l'appelant afin que la position
 * mise a jour par Stepper_Update() reste accessible au getter.
 * Le pointeur doit donc rester valide pendant toute la vie du module.
 */
static uint8_t *s_position_actuelle = NULL;
static uint8_t s_position_cible = 0xFFU;
static MouvementEtat s_etat = MVT_INACTIF;

void Rotation_Init(void)
{
    if (Stepper_IsBusy(Moteur_ROT))
    {
        Stepper_StopMove(Moteur_ROT);
    }

    s_position_actuelle = NULL;
    s_position_cible = 0xFFU;
    s_etat = MVT_INACTIF;
}

MouvementDemarrage Rotation_DeplacerVers(uint8_t position, uint8_t *Pos_Act)
{
    uint8_t position_calcul;
    uint32_t steps;
    GPIO_PinState direction;

    /* Mettre a jour l'etat a la demande, sans fonction Rotation_Update. */
    (void)Rotation_ObtenirEtat();

    /* Verifier les parametres. */
    if ((Pos_Act == NULL) || (position > 7U) || (*Pos_Act > 7U))
    {
        return MVT_REFUSE;
    }

    /* Ne pas remplacer le pointeur pendant un mouvement en cours. */
    if (Stepper_IsBusy(Moteur_ROT) || (s_etat == MVT_EN_COURS))
    {
        return MVT_REFUSE;
    }

    s_position_actuelle = Pos_Act;

    /* Depart depuis l'origine. */
    if (*Pos_Act == 0U)
    {
        if (position == 0U)
        {
            s_position_cible = 0U;
            s_etat = MVT_TERMINE;
            return MVT_ACCEPTE;
        }

        position_calcul = position;
        direction = (position <= 4U) ? GPIO_PIN_RESET : GPIO_PIN_SET;
    }
    /* Depuis une autre position, le seul deplacement permis est le retour a 0. */
    else
    {
        if (position != 0U)
        {
            return MVT_REFUSE;
        }

        position_calcul = *Pos_Act;
        direction = (position_calcul <= 4U) ? GPIO_PIN_SET : GPIO_PIN_RESET;
    }

    /* Calcul du nombre de pas sur le plus court chemin vers/depuis 0. */
    if (position_calcul <= 4U)
    {
        steps = (uint32_t)position_calcul * DIST_ESPACE_STEPS;
    }
    else
    {
        steps = (uint32_t)(8U - position_calcul) * DIST_ESPACE_STEPS;
    }

    s_position_cible = position;

    Stepper_StartMove(
        Moteur_ROT,
        steps,
        direction,
        ROT_PERIODE_MS,
        Pos_Act,
        position);

    /* Stepper_StartMove() ne retourne pas de code: verifier qu'il a demarre. */
    if (!Stepper_IsBusy(Moteur_ROT))
    {
        s_position_cible = 0xFFU;
        return MVT_REFUSE;
    }

    s_etat = MVT_EN_COURS;
    return MVT_ACCEPTE;
}

void Rotation_Arreter(void)
{
    if (Stepper_IsBusy(Moteur_ROT))
    {
        Stepper_StopMove(Moteur_ROT);
        s_etat = MVT_INTERROMPU;
        s_position_cible = 0xFFU;
    }
}

MouvementEtat Rotation_ObtenirEtat(void)
{
    /* Le moteur est encore en mouvement. */
    if (Stepper_IsBusy(Moteur_ROT))
    {
        return MVT_EN_COURS;
    }

    /*
     * Le moteur etait en mouvement, mais il est maintenant arrete.
     * Stepper_Update() a ecrit la position cible si le mouvement
     * s'est termine normalement. Stepper_StopMove() ecrit 0xFF
     * si le mouvement a ete interrompu.
     */
    if (s_etat == MVT_EN_COURS)
    {
        if ((s_position_actuelle != NULL) &&
            (s_position_cible <= 7U) &&
            (*s_position_actuelle == s_position_cible))
        {
            s_etat = MVT_TERMINE;
        }
        else
        {
            s_etat = MVT_INTERROMPU;
        }
    }

    return s_etat;
}

uint8_t Rotation_ObtenirPosition(void)
{
    /* 0xFF signifie que la position n'est pas encore connue. */
    if (s_position_actuelle == NULL)
    {
        return 0xFFU;
    }

    return *s_position_actuelle;
}
