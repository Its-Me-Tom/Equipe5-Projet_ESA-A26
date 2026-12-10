"""Crée les fichiers de données du RPi (T02) dans rpi/data/.

    python3 creer_donnees.py
        Crée rpi/data/, comptes.csv (vide) et operations.csv s'ils manquent.

    python3 creer_donnees.py 0008580808:Tom:1000 0012345678:David
        Fait la même chose, puis ajoute ces cartes à comptes.csv.
        Format d'une carte : NUMERO[:NOM[:SOLDE_EN_CENTS]]
          NUMERO : 10 caractères, dans le format de config.FORMAT_CARTE
          NOM    : facultatif (par défaut, le numéro de la carte)
          SOLDE  : facultatif, en cents (par défaut config.SOLDE_NOUVELLE_CARTE_CENTS)

Ne modifie jamais un compte qui existe déjà ni le journal des opérations :
une carte déjà présente est laissée telle quelle. transactions.csv (T04)
n'est pas créé ici, T04 le crée au premier dépôt.
"""

import csv
import sys

import config
from format_carte import carte_vers_texte, texte_vers_carte
from models.erreurs import ErreurFichier
from models.t02_fichier_comptes import COLONNES_COMPTES, COLONNES_OPERATIONS, FichierComptes


def lire_carte(argument: str) -> tuple[str, str, int]:
    """« NUMERO[:NOM[:SOLDE]] » -> (numéro normalisé, nom, solde en cents)."""
    morceaux = argument.split(":")

    if len(morceaux) > 3:
        raise ValueError(f"{argument!r} : format attendu NUMERO[:NOM[:SOLDE_EN_CENTS]]")

    carte = carte_vers_texte(texte_vers_carte(morceaux[0]))
    nom = morceaux[1].strip() if len(morceaux) > 1 and morceaux[1].strip() else carte

    if len(morceaux) > 2:
        try:
            solde = int(morceaux[2])
        except ValueError:
            raise ValueError(f"{argument!r} : le solde doit être un entier en cents")
    else:
        solde = config.SOLDE_NOUVELLE_CARTE_CENTS

    if solde < 0:
        raise ValueError(f"{argument!r} : le solde ne peut pas être négatif")

    return carte, nom, solde


def creer_si_absent(chemin, colonnes) -> None:
    """Crée le fichier avec seulement son en-tête, s'il n'existe pas."""
    if chemin.exists():
        print(f"Déjà présent : {chemin}")
        return

    with open(chemin, "w", newline="", encoding="utf-8") as fichier:
        csv.writer(fichier).writerow(colonnes)

    print(f"Créé : {chemin}")


def main(arguments: list[str]) -> int:
    # Vérifie toutes les cartes avant d'écrire quoi que ce soit
    try:
        nouvelles = [lire_carte(argument) for argument in arguments]
    except ValueError as erreur:
        print(f"Erreur : {erreur}")
        return 1

    config.DOSSIER_DONNEES.mkdir(parents=True, exist_ok=True)
    creer_si_absent(config.FICHIER_COMPTES, COLONNES_COMPTES)
    creer_si_absent(config.FICHIER_OPERATIONS, COLONNES_OPERATIONS)

    if not nouvelles:
        return 0

    fichier = FichierComptes()

    try:
        fiches = fichier.charger_fiches()
    except ErreurFichier as erreur:
        print(f"Erreur : {erreur}")
        return 1

    ajoutees = 0

    for carte, nom, solde in nouvelles:
        if carte in fiches:
            print(f"Carte {carte} déjà présente : laissée telle quelle")
            continue

        fiches[carte] = {"nom": nom, "solde": solde}
        ajoutees += 1
        print(f"Ajoutée : {carte}, {nom}, {solde / 100:.2f} $")

    if ajoutees:
        fichier.sauvegarder_comptes(
            {carte: fiche["solde"] for carte, fiche in fiches.items()},
            {carte: fiche["nom"] for carte, fiche in fiches.items()},
        )

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
