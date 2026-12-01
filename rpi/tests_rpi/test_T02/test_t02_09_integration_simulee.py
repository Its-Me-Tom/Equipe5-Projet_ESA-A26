"""T02-09 — Intégration simulée.

Essai (énoncé T02) : un T04 fictif et un T13 fictif utilisent seulement
les interfaces publiques de T02 (obtenir_solde, verifier_solde,
ajouter_credit, debiter), sans jamais modifier les fichiers eux-mêmes.

Ce que le terminal montre : chaque appel des modules fictifs, la réponse
de T02, puis les fichiers à la fin (modifiés seulement par T02).

Matériel minimal
    MATERIEL_REEL = False : aucun (cartes fictives, fichiers temporaires).
    MATERIEL_REEL = True  : lecteur RFID ID-12LA (config.PORT_RFID) et
                            une puce, qui jouent la carte C.
                            Les comptes restent dans des fichiers
                            temporaires : data/ n'est jamais touché.

Exécution : python3 test_t02_09_integration_simulee.py
"""


import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# Ce test est dans rpi/tests_rpi/test_TXX/ : le dossier rpi/ (qui contient src/)
# est ajouté au chemin de Python pour que « from src import ... » fonctionne.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src import config
from src.format_carte import carte_vers_texte, decrire_carte
from src.hardware.t02_lecteur_rfid import LecteurRFID
from src.horloge import Horloge
from src.models.erreurs import ErreurEsa
from src.models.t02_fichier_comptes import FichierComptes
from src.models.t02_gestion_comptes import GestionComptes


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = la carte C = vraies puces passées au lecteur RFID | False = simulation

# lancer_tous_les_tests.py force la simulation (ESA_SIMULATION=1) sans modifier les réglages
if os.environ.get("ESA_SIMULATION") == "1":
    MATERIEL_REEL = False


# ======================================================================
# OUTILS DU TEST — recopiés dans chaque test pour qu'il soit autonome :
# ce fichier n'a besoin d'aucun autre fichier de test, seulement de src/.
# Rien n'est écrit sur le disque : tout s'affiche dans le terminal.
# ======================================================================
# ---------- Affichage et vérifications : tout est écrit dans le terminal ----------
_VERIFICATIONS = []                     # (description, réussie)
_DEBUT = time.monotonic()
_EN_ATTENTE = []                        # lignes venues d'un autre thread (ex. MQTT), affichées dans l'ordre


def afficher_en_attente():
    """Affiche les lignes produites par les autres threads (réseau MQTT)."""
    while _EN_ATTENTE:
        print(_EN_ATTENTE.pop(0), flush=True)


def titre(nom: str, mode: str):
    """En-tête du test."""
    print("\n" + "=" * 78)
    print(nom)
    print(f"Mode : {mode}")
    print("=" * 78)


def etape(texte: str):
    """Début d'une étape de l'essai."""
    afficher_en_attente()
    print(f"\n--- {texte} " + "-" * max(3, 72 - len(texte)))


def info(texte: str = ""):
    """Donnée ou explication affichée pendant l'essai."""
    afficher_en_attente()
    print(f"    {texte}", flush=True)


def verifier(description: str, obtenu, attendu) -> bool:
    """Compare la valeur obtenue à la valeur attendue et affiche le verdict."""
    reussie = obtenu == attendu
    _VERIFICATIONS.append((description, reussie))
    afficher_en_attente()

    if reussie:
        valeur = repr(obtenu)
        separateur = "\n            " if len(valeur) + len(description) > 90 else " "
        print(f"  [OK]    {description} :{separateur}{valeur}")
    else:
        print(f"  [ÉCHEC] {description}")
        print(f"            attendu : {attendu!r}")
        print(f"            obtenu  : {obtenu!r}")

    return reussie


def consigne(texte: str):
    """Action à faire par l'opérateur (mode réel)."""
    afficher_en_attente()
    print(f"\n>>> {texte}", flush=True)


def confirmer(question: str) -> bool:
    """Demande à l'opérateur ce qu'il voit (mode réel)."""
    reponse = input(f"\n>>> {question} (o/n) : ").strip().lower()
    return verifier(f"Observation : {question}", reponse, "o")


def erreur_de(fonction, *arguments, **options) -> str:
    """Nom de l'exception levée par l'appel (affichée), ou "aucune"."""
    try:
        fonction(*arguments, **options)
    except Exception as erreur:
        info(f"exception levée : {type(erreur).__name__} — {erreur}")
        return type(erreur).__name__

    return "aucune"


def tableau(entetes: list, lignes: list):
    """Affiche un petit tableau aligné."""
    lignes = [[("" if valeur is None else str(valeur)) for valeur in ligne] for ligne in lignes]
    largeurs = [max(len(str(texte)) for texte in colonne) for colonne in zip(entetes, *lignes)]
    print("    " + "  ".join(str(texte).ljust(largeur) for texte, largeur in zip(entetes, largeurs)))
    print("    " + "  ".join("-" * largeur for largeur in largeurs))

    for ligne in lignes:
        print("    " + "  ".join(texte.ljust(largeur) for texte, largeur in zip(ligne, largeurs)))

    if not lignes:
        print("    (aucune ligne)")


def arreter_test(message: str):
    """Arrête le test quand le matériel demandé ne répond pas."""
    print(f"\nTEST IMPOSSIBLE : {message}")
    print("RÉSULTAT : NON EXÉCUTÉ (matériel absent ou mal configuré)")
    sys.exit(2)


def terminer():
    """Affiche le bilan et termine (code 0 = réussi, 1 = échoué)."""
    echecs = [description for description, reussie in _VERIFICATIONS if not reussie]
    afficher_en_attente()
    print("\n" + "=" * 78)

    if echecs:
        print(f"RÉSULTAT : ÉCHOUÉ — {len(echecs)} vérification(s) en échec sur {len(_VERIFICATIONS)}")
        for description in echecs:
            print(f"   - {description}")
    else:
        print(f"RÉSULTAT : RÉUSSI — {len(_VERIFICATIONS)}/{len(_VERIFICATIONS)} vérifications "
              f"({time.monotonic() - _DEBUT:.1f} s)")

    print("=" * 78)
    sys.exit(1 if echecs else 0)


def _sur_exception(type_erreur, erreur, trace):
    sys.__excepthook__(type_erreur, erreur, trace)
    print("RÉSULTAT : ERREUR — le test s'est arrêté sur l'exception ci-dessus")


sys.excepthook = _sur_exception


# ---------- Données de départ (dossier temporaire, effacé à la fin) ----------
# data/ n'est jamais touché : le test travaille dans une copie temporaire.
# Cartes fictives sur 4 octets : valides en DECIMAL et en BRUT (config.FORMAT_CARTE).
# Leur texte suit le format choisi : "1111111111" en DECIMAL, "00423A35C7" en BRUT.
CARTE_A = 1111111111            # 2500 ¢ au départ
CARTE_B = 2222222222            # 1000 ¢
CARTE_C = 3333333333            #    0 ¢
CARTE_INCONNUE = 4000000000     # aucun compte
TXT_A, TXT_B, TXT_C, TXT_INCONNUE = (carte_vers_texte(c) for c in (CARTE_A, CARTE_B, CARTE_C, CARTE_INCONNUE))
COMPTES_DEPART = {TXT_A: 2500, TXT_B: 1000, TXT_C: 0}
NOMS_DEPART = {TXT_A: "Carte A", TXT_B: "Carte B", TXT_C: "Carte C"}


# ---------- Vraies puces (MATERIEL_REEL = True) ----------
# En mode réel, les cartes A, B, C sont remplacées par de vraies puces lues
# par l'ID-12LA. Les comptes restent dans le dossier temporaire, avec les
# mêmes soldes de départ : le test peut donc vérifier des valeurs exactes.
def utiliser_cartes(carte_a: int, carte_b: int, carte_c: int):
    """Donne ces identifiants aux cartes A, B et C (soldes de départ inchangés)."""
    global CARTE_A, CARTE_B, CARTE_C, TXT_A, TXT_B, TXT_C, COMPTES_DEPART, NOMS_DEPART
    CARTE_A, CARTE_B, CARTE_C = carte_a, carte_b, carte_c
    TXT_A, TXT_B, TXT_C = (carte_vers_texte(c) for c in (CARTE_A, CARTE_B, CARTE_C))
    COMPTES_DEPART = {TXT_A: 2500, TXT_B: 1000, TXT_C: 0}
    NOMS_DEPART = {TXT_A: "Carte A", TXT_B: "Carte B", TXT_C: "Carte C"}


def lire_vraies_puces(roles: list) -> list:
    """Demande une puce différente pour chaque rôle (ex. ["A", "C"]) au vrai lecteur.

    Retourne leurs identifiants dans le même ordre. Le lecteur est ouvert le
    temps de la lecture seulement. Arrête le test si une puce manque.
    """
    lecteur = LecteurRFID(simuler=False, horloge=Horloge())

    if not lecteur.connecter():
        arreter_test(lecteur.derniere_erreur)

    info(f"Lecteur ouvert : {config.PORT_RFID} à {config.VITESSE_RFID} bauds")
    cartes = []

    for role in roles:
        consigne(f"Passez la puce qui jouera la carte {role} (une puce différente à chaque fois, 20 s)")
        carte, fin = None, time.monotonic() + 20

        while (carte is None or carte in cartes) and time.monotonic() < fin:
            carte = lecteur.lire_identifiant()
            time.sleep(0.05)

        if carte is None or carte in cartes:
            lecteur.deconnecter()
            arreter_test(f"Aucune nouvelle puce lue pour la carte {role}")

        info(f"carte {role} = puce {decrire_carte(lecteur.dernier_brut)} -> {carte_vers_texte(carte)} "
             f"({config.FORMAT_CARTE})")
        cartes.append(carte)

    verifier("Aucune trame rejetée par le lecteur", lecteur.nombre_erreurs, 0)
    lecteur.deconnecter()
    return cartes


def creer_dossier_donnees(comptes: dict | None = None, noms: dict | None = None) -> Path:
    """Crée un dossier temporaire avec comptes.csv (rfid,nom,solde) et operations.csv."""
    dossier = Path(tempfile.mkdtemp(prefix="esa_test_"))
    atexit.register(shutil.rmtree, dossier, True)
    comptes = COMPTES_DEPART if comptes is None else comptes
    noms = NOMS_DEPART if noms is None else noms

    lignes = ["rfid,nom,solde"] + [f"{carte},{noms.get(carte, carte)},{solde}" for carte, solde in comptes.items()]
    (dossier / "comptes.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    (dossier / "operations.csv").write_text("operation_id,rfid,type,montant\n", encoding="utf-8")

    return dossier


def afficher_fichier(chemin: Path):
    """Affiche le contenu d'un fichier de données, ligne par ligne."""
    if not chemin.exists():
        info(f"{chemin.name} : (absent)")
        return

    info(f"{chemin.name} :")

    for ligne in chemin.read_text(encoding="utf-8").splitlines() or ["(vide)"]:
        info(f"   | {ligne}")


def carte_txt(identifiant: int | None) -> str | None:
    """Identifiant de carte en texte, format de config.FORMAT_CARTE (ex. "1111111111"), ou None."""
    return None if identifiant is None else carte_vers_texte(identifiant)


def argent(cents) -> str:
    """Montant lisible : 2500 -> "2500 ¢ (25,00 $)"."""
    if not isinstance(cents, int):
        return repr(cents)

    return f"{cents} ¢ ({cents / 100:.2f} $)".replace(".", ",")


# ---------- Horloge du test ----------
class HorlogeTest(Horloge):
    """Horloge qu'on peut faire avancer d'un coup (avancer(600) = 10 min).

    temps_reel = False : le temps n'avance QUE par avancer() (simulation :
                         60 s de délai passent instantanément).
    temps_reel = True  : le temps avance aussi tout seul (vrai matériel).
    """

    def __init__(self, temps_reel: bool = False):
        self.temps_reel = temps_reel
        self._depart = time.monotonic()
        self._decalage = 0.0

    def _ecoule(self) -> float:
        reel = time.monotonic() - self._depart if self.temps_reel else 0.0
        return reel + self._decalage

    def maintenant(self) -> float:
        return 1_800_000_000.0 + self._ecoule()

    def monotone(self) -> float:
        return 1000.0 + self._ecoule()

    def avancer(self, secondes: float):
        self._decalage += secondes


def un_tour_de_temps(horloge: HorlogeTest):
    """Fait passer une période de boucle (vraie attente en temps réel)."""
    if horloge.temps_reel:
        time.sleep(config.PERIODE_BOUCLE_S)
    else:
        horloge.avancer(config.PERIODE_BOUCLE_S)


# ---------- T02 seul : comptes dans un dossier temporaire ----------
def creer_comptes(dossier: Path | None = None):
    """Construit T02 (GestionComptes) sur un dossier. Retourne (comptes, dossier)."""
    dossier = dossier or creer_dossier_donnees()
    fichier = FichierComptes(dossier / "comptes.csv", dossier / "operations.csv")
    return GestionComptes(fichier), dossier


def afficher_comptes(comptes):
    """Soldes et journal des opérations, tels que T02 les lit dans ses fichiers."""
    info(f"Soldes (comptes.csv, cartes en format {config.FORMAT_CARTE}) :")
    noms = comptes.obtenir_noms()
    tableau(["carte", "nom", "solde"], [[carte, noms.get(carte, ""), argent(solde)]
                                        for carte, solde in sorted(comptes.obtenir_comptes().items())])
    info("Journal (operations.csv) :")
    tableau(["operation_id", "carte", "type", "montant (¢)"],
            [[o["operation_id"], o["rfid"], o["type"], o["montant"]] for o in comptes.obtenir_operations()])


# ======================================================================
# ESSAI
# ======================================================================
titre("T02-09 — Intégration simulée (T03, T04 et T13 fictifs)",
      (f"MATÉRIEL RÉEL : lecteur RFID sur {config.PORT_RFID}, la carte présentée est une vraie puce"
       if MATERIEL_REEL else "SIMULATION : aucun matériel"))

lecteur = LecteurRFID(simuler=True, horloge=HorlogeTest())


def t04_fictif_paiement(carte: int, montant: int, transaction_id: int) -> str:
    """T04 fictif : demande le débit complet d'une transaction."""
    try:
        comptes.debiter(carte, montant, transaction_id)
        resultat = "PAYE"
    except ErreurEsa as erreur:
        resultat = erreur.code
    info(f"T04 fictif : debiter({carte_txt(carte)}, {montant}, transaction {transaction_id}) -> {resultat}")
    return resultat


def t13_fictif_credit(carte: int, montant: int, id_commande: str) -> str:
    """T13 fictif : achemine un crédit reçu du PC par MQTT."""
    try:
        comptes.ajouter_credit(carte, montant, operation_id=id_commande)
        resultat = "OK"
    except ErreurEsa as erreur:
        resultat = erreur.code
    info(f"T13 fictif : ajouter_credit({carte_txt(carte)}, {montant}, {id_commande!r}) -> {resultat}")
    return resultat


etape("T03 fictif : la carte est lue, puis son solde affiché")
if MATERIEL_REEL:
    # La vraie puce devient la carte C (compte à 0 ¢ dans le fichier temporaire)
    (carte,) = lire_vraies_puces(["C"])
    utiliser_cartes(CARTE_A, CARTE_B, carte)
else:
    lecteur.simuler_carte(CARTE_C)
    carte = lecteur.lire_identifiant()

comptes, dossier = creer_comptes()
info(f"lecteur -> carte {carte_txt(carte)}; T02 obtenir_solde -> {argent(comptes.obtenir_solde(carte))}")
verifier("Carte lue par le lecteur", carte_txt(carte), TXT_C)
verifier("Solde consulté", comptes.obtenir_solde(carte), 0)

etape("T04 : paiement refusé, T13 crédite, T04 réessaie")
verifier("T04 : verifier_solde(300) avant de payer", comptes.verifier_solde(carte, 300), False)
verifier("T04 : paiement refusé (solde 0)", t04_fictif_paiement(carte, 300, 7), "SOLDE_INSUFFISANT")
verifier("T13 : crédit de 500 ¢", t13_fictif_credit(carte, 500, "PC-0001"), "OK")
verifier("T13 : même commande retransmise", t13_fictif_credit(carte, 500, "PC-0001"), "OPERATION_REPETEE")
verifier("T04 : paiement accepté", t04_fictif_paiement(carte, 300, 7), "PAYE")
verifier("T04 : même transaction rejouée", t04_fictif_paiement(carte, 300, 7), "OPERATION_REPETEE")
verifier("T13 : carte inconnue", t13_fictif_credit(CARTE_INCONNUE, 500, "PC-0002"), "CARTE_INCONNUE")

etape("Résultat : seuls les appels publics de T02 ont modifié les fichiers")
afficher_comptes(comptes)
verifier("Solde final de la carte (0 + 500 - 300)", comptes.obtenir_solde(CARTE_C), 200)
verifier("Solde de A jamais touché", comptes.obtenir_solde(CARTE_A), 2500)
verifier("Journal de T02", [(o["operation_id"], o["type"], o["montant"]) for o in comptes.obtenir_operations()],
         [("PC-0001", "credit", 500), ("T000007", "debit", 300)])
verifier("Contrôle de cohérence", comptes.verifier_coherence(), [])

terminer()
