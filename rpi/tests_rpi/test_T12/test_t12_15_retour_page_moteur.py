"""T12-15 — Retour de la page « Test moteur (P5) » : barrière remise à sa position.

Essai : la page « Test moteur (P5) » de l'écran (PageMoteur, code de David)
met le servomoteur à 0 % en arrivant, le bouge avec son curseur, puis le remet
à 0 % en partant. La barrière (models/barriere.py) croit alors être encore à
sa position. Quand on quitte cette page (← Retour, accueil ou veille), le pont
de l'écran (controleur_ecran.py) le voit et la barrière renvoie sa position :
BARRIERE_FERMEE_PCT, ou BARRIERE_OUVERTE_PCT si un dépôt ou une sortie est en
cours. Rien n'est renvoyé tant qu'on reste sur la page, ni quand on y entre,
ni en quittant une autre page.

Ce que le terminal montre : chaque commande envoyée au servomoteur (canal, %),
par la page de test et par la barrière, et chaque changement de page.

Matériel minimal
    MATERIEL_REEL = False : aucun (servomoteur simulé, la vraie PageMoteur
                            pilote le faux servomoteur).
    MATERIEL_REEL = True  : RPi avec le HAT Pi-CAN_PWM (PCA9685 à 0x40) et le
                            servomoteur de la barrière sur P5. Fermer main.py
                            avant. L'opérateur regarde la barrière.

Exécution : python3 test_t12_15_retour_page_moteur.py
"""


import os
import sys
import time

# Pas de fenêtre : la pile de pages Qt existe sans être affichée à l'écran
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Ce test est dans rpi/tests_rpi/test_TXX/ : le dossier rpi/
# est ajouté au chemin de Python pour que « import config », « from models... » fonctionnent.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from PyQt6.QtWidgets import QApplication, QPushButton, QStackedWidget, QWidget

import config
from horloge import Horloge
from models import barriere as etats_barriere
from models.barriere import Barriere
from views import pages_annexes
from views.pages_annexes import PageMoteur
from controllers.controleur_ecran import ControleurEcran


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai servomoteur sur P5 | False = simulation
DUREE_POSITION_S = 3.0     # mode réel : temps pour regarder chaque position
POSITION_TEST_PCT = 60     # % mis par le curseur de la page de test

# lancer_tous_les_tests.py force la simulation (ESA_SIMULATION=1) sans modifier les réglages
if os.environ.get("ESA_SIMULATION") == "1":
    MATERIEL_REEL = False


# ======================================================================
# OUTILS DU TEST — recopiés dans chaque test pour qu'il soit autonome :
# ce fichier n'a besoin d'aucun autre fichier de test, seulement du code de rpi/.
# ======================================================================
_VERIFICATIONS = []                     # (description, réussie)
_DEBUT = time.monotonic()


def titre(nom: str, mode: str):
    print("\n" + "=" * 78)
    print(nom)
    print(f"Mode : {mode}")
    print("=" * 78)


def etape(texte: str):
    print(f"\n--- {texte} " + "-" * max(3, 72 - len(texte)))


def info(texte: str = ""):
    print(f"    {texte}", flush=True)


def consigne(texte: str):
    print(f"\n>>> {texte}", flush=True)


def verifier(description: str, obtenu, attendu) -> bool:
    """Compare la valeur obtenue à la valeur attendue et affiche le verdict."""
    reussie = obtenu == attendu and type(obtenu) is type(attendu)
    _VERIFICATIONS.append((description, reussie))

    if reussie:
        print(f"  [OK]    {description} : {obtenu!r}")
    else:
        print(f"  [ÉCHEC] {description}")
        print(f"            attendu : {attendu!r}")
        print(f"            obtenu  : {obtenu!r}")

    return reussie


def arreter_test(message: str):
    print(f"\nTEST IMPOSSIBLE : {message}")
    print("RÉSULTAT : NON EXÉCUTÉ (matériel absent ou mal configuré)")
    sys.exit(2)


def terminer():
    """Affiche le bilan et termine (code 0 = réussi, 1 = échoué)."""
    echecs = [description for description, reussie in _VERIFICATIONS if not reussie]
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


# ======================================================================
# Doublures
# ======================================================================


def confirmer(question: str) -> bool:
    """Demande à l'opérateur ce qu'il voit (mode réel)."""
    reponse = input(f"\n>>> {question} (o/n) : ").strip().lower()
    return verifier(f"Observation : {question}", reponse, "o")


class ServoEnregistre:
    """Même interface que hardware/ServoMot.py; garde chaque commande.

    reel = None : servomoteur simulé.
    reel = le module ServoMot : chaque commande est aussi envoyée au vrai PCA9685.
    """

    def __init__(self, reel=None):
        self.reel = reel
        self.CANAL_P5 = 4 if reel is None else reel.CANAL_P5
        self.FREQUENCE_HZ = 600 if reel is None else reel.FREQUENCE_HZ
        self.commandes = []         # (canal, %)
        self.ouvert = False

    def ouvrir(self, frequence_hz=None):
        if self.reel is not None:
            self.reel.ouvrir()
        self.ouvert = True

    def definir_rapport(self, canal, pourcentage):
        if not self.ouvert:
            raise OSError("bus fermé")
        if self.reel is not None:
            self.reel.definir_rapport(canal, pourcentage)
        self.commandes.append((canal, pourcentage))
        info(f"servomoteur : canal {canal} -> {pourcentage} %")

    def invalider(self):
        if self.reel is not None:
            self.reel.invalider()
        self.ouvert = False

    def dernier(self):
        return self.commandes[-1] if self.commandes else None


# ======================================================================
# ESSAI
# ======================================================================
titre("T12-15 — Retour de la page « Test moteur (P5) »",
      "MATÉRIEL RÉEL (PCA9685 du HAT, servomoteur sur P5)" if MATERIEL_REEL
      else "SIMULATION : servomoteur simulé")

reel = None
if MATERIEL_REEL:
    try:
        from hardware import ServoMot as reel
    except Exception as erreur:
        arreter_test(f"hardware/ServoMot.py ne se charge pas : {erreur}")

servo = ServoEnregistre(reel)
pages_annexes.ServoMot = servo          # la vraie page de David pilote ce servomoteur
FERMEE = (config.BARRIERE_CANAL, config.BARRIERE_FERMEE_PCT)
OUVERTE = (config.BARRIERE_CANAL, config.BARRIERE_OUVERTE_PCT)
info(f"Canal {config.BARRIERE_CANAL}, fermée = {config.BARRIERE_FERMEE_PCT} %, "
     f"ouverte = {config.BARRIERE_OUVERTE_PCT} % (config.py)")

app = QApplication.instance() or QApplication(sys.argv)
journal = []
barriere = Barriere(Horloge(), lambda ligne: (journal.append(ligne), info(f"journal : {ligne}")),
                    simuler=False, pilote=servo)


def regarder(texte: str):
    if MATERIEL_REEL:
        consigne(f"{texte} (regardez pendant {DUREE_POSITION_S:.0f} s)")
        time.sleep(DUREE_POSITION_S)


etape("1. Démarrage : barrière fermée")
barriere.demarrer()
if barriere.etat() == etats_barriere.INDISPONIBLE:
    arreter_test(f"servomoteur introuvable : {barriere.derniere_erreur}")
verifier("Commande de fermeture envoyée", servo.dernier(), FERMEE)
regarder("La barrière doit être FERMÉE")

etape("2. Écran : accueil, menu de test, page « Test moteur (P5) », veille")
pile = QStackedWidget()
page_moteur = PageMoteur()
pages = {"accueil": QWidget(), "test": QWidget(), "moteur": page_moteur, "veille": QWidget()}
for page in pages.values():
    pile.addWidget(page)
pile.setCurrentWidget(pages["accueil"])
pile.show()                     # hors écran : les vrais showEvent/hideEvent de la page s'exécutent


def aller(nom: str):
    pile.setCurrentWidget(pages[nom])
    app.processEvents()
    info(f"page affichée : {nom}  (demandes : {[f.__name__ for f, _ in demandes]})")


page_moteur.navigation_demandee.connect(aller)
demandes = []
service = type("ServiceEssai", (), {})()
service.restaurer_barriere = barriere.renvoyer
service.restaurer_eclairage = lambda: None
service.demander = lambda fonction, *arguments: demandes.append((fonction, arguments))


class ControleurEssai(ControleurEcran):
    """Le vrai pont de l'écran, sans le reste de l'écran ni le thread du service."""

    def __init__(self, interface, service):
        self.interface = interface
        self.service = service
        self._surveiller_page_test()


interface = type("InterfaceEssai", (), {"centralWidget": lambda self: pile})()
controleur = ControleurEssai(interface, service)   # gardé, comme dans main.py


def executer_demandes():
    """Ce que fait le thread du service à son prochain tour."""
    while demandes:
        fonction, arguments = demandes.pop(0)
        fonction(*arguments)


aller("test")
verifier("Accueil -> menu de test : rien de demandé", len(demandes), 0)

etape("3. Page de test moteur : la page bouge le servomoteur")
aller("moteur")
verifier("Entrée sur la page : la page met le servomoteur à 0 %", servo.dernier(), (servo.CANAL_P5, 0))
verifier("Entrée sur la page : rien de demandé", len(demandes), 0)
page_moteur._curseur.setValue(POSITION_TEST_PCT)
app.processEvents()
verifier(f"Curseur de la page : servomoteur à {POSITION_TEST_PCT} %",
         servo.dernier(), (servo.CANAL_P5, POSITION_TEST_PCT))
verifier("Pendant la page de test : rien de demandé", len(demandes), 0)
regarder(f"La barrière doit avoir bougé (curseur à {POSITION_TEST_PCT} %)")

etape("4. ← Retour : la barrière revient FERMÉE")
retour = next(b for b in page_moteur.findChildren(QPushButton) if b.text().startswith("←"))
retour.click()
app.processEvents()
verifier("En partant, la page met le servomoteur à 0 %", servo.dernier(), (servo.CANAL_P5, 0))
verifier("← Retour : la barrière est demandée", [f.__name__ for f, _ in demandes], ["renvoyer"])
executer_demandes()
verifier("Barrière renvoyée FERMÉE", servo.dernier(), FERMEE)
verifier("État de la barrière", barriere.etat(), etats_barriere.FERMEE)
if MATERIEL_REEL:
    confirmer("La barrière est revenue FERMÉE")
aller("accueil")
verifier("Menu de test -> accueil : aucune autre demande", len(demandes), 0)

etape("5. Dépôt en cours (barrière ouverte), puis page de test quittée par la veille")
barriere.mettre_a_jour(True)
verifier("Barrière ouverte pour le dépôt", servo.dernier(), OUVERTE)
regarder("La barrière doit être OUVERTE")
aller("test")
aller("moteur")
verifier("Entrée sur la page : servomoteur à 0 %", servo.dernier(), (servo.CANAL_P5, 0))
aller("veille")
verifier("Veille : la barrière est demandée", [f.__name__ for f, _ in demandes], ["renvoyer"])
executer_demandes()
verifier("Barrière renvoyée OUVERTE (le dépôt continue)", servo.dernier(), OUVERTE)
if MATERIEL_REEL:
    confirmer("La barrière est revenue OUVERTE")

etape("6. Fin : barrière fermée")
barriere.mettre_a_jour(False)
verifier("Barrière fermée à la fin", servo.dernier(), FERMEE)
verifier("Aucune ligne « indisponible » au journal",
         [ligne for ligne in journal if "indisponible" in ligne], [])
pile.hide()
terminer()
