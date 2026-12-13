"""T06-04 — IR de la rampe qui commande la barrière (servomoteur sur P5).

Essai : le signal IR de la rampe est bloqué (main ou voiture devant le
capteur) -> la barrière s'ouvre (BARRIERE_OUVERTE_PCT). Le signal n'est plus
bloqué -> elle se ferme (BARRIERE_FERMEE_PCT). Le test tourne DUREE_S
secondes (Ctrl+C pour arrêter plus tôt) et referme la barrière à la fin.

Ce que le terminal montre : chaque changement de l'IR de la rampe, chaque
commande envoyée au servomoteur et, toutes les secondes, l'état lu.

Matériel minimal
    MATERIEL_REEL = False : aucun (trames et servomoteur simulés).
    MATERIEL_REEL = True  : RPi avec can0 et le HAT Pi-CAN_PWM (servomoteur
                            de la barrière sur P5), STM32 Bas flashé avec le
                            code de la rampe, PCB-09 branché sur P11/P9.
                            main.py doit être FERMÉ (il utilise aussi can0 et P5).

Exécution : python3 test_t06_04_rampe_barriere.py
"""


import os
import sys
import time

# Ce test est dans rpi/tests_rpi/test_TXX/ : le dossier rpi/
# est ajouté au chemin de Python pour que « import config », « from models... » fonctionnent.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import config
from hardware import protocole_can as proto
from hardware.can_manager import CanManager
from horloge import Horloge
from models import barriere as etats_barriere
from models.barriere import Barriere


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai can0, STM32 Bas et servomoteur | False = simulation
DUREE_S = 60.0             # durée de l'essai en mode réel
INVERSER = False           # True si la barrière fait l'inverse (ouvre quand rien ne bloque)

# lancer_tous_les_tests.py force la simulation (ESA_SIMULATION=1) sans modifier les réglages
if os.environ.get("ESA_SIMULATION") == "1":
    MATERIEL_REEL = False



# ======================================================================
# OUTILS DU TEST — recopiés dans chaque test pour qu'il soit autonome :
# ce fichier n'a besoin d'aucun autre fichier de test, seulement du code de rpi/.
# Rien n'est écrit sur le disque : tout s'affiche dans le terminal.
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
# Logique du test : signal bloqué -> ouverte, sinon fermée
# ======================================================================
def lire_rampe(donnees) -> bool | None:
    """0x311 (3 ou 6 octets) -> True = signal bloqué, False = libre, None = lecture non fiable."""
    if len(donnees) < 3 or donnees[2] != 1:
        return None
    bloque = donnees[0] == 1
    return (not bloque) if INVERSER else bloque


def texte(bloque) -> str:
    return {True: "BLOQUÉ", False: "libre", None: "inconnu (non fiable)"}[bloque]


class Commande:
    """Garde le dernier état de l'IR et met la barrière à jour (une commande par changement)."""

    def __init__(self, barriere: Barriere):
        self.barriere = barriere
        self.bloque = None
        self.changements = 0

    def traiter(self, donnees) -> None:
        bloque = lire_rampe(donnees)
        if bloque != self.bloque:
            self.changements += 1
            info(f"IR de la rampe : {texte(bloque)} -> barrière "
                 f"{'OUVERTE' if bloque else 'FERMÉE'}")
        self.bloque = bloque
        self.barriere.mettre_a_jour(bloque is True)     # inconnu = fermée (sécurité)


# ======================================================================
# Essai en simulation
# ======================================================================
class FauxServo:
    def __init__(self):
        self.commandes = []

    def ouvrir(self, frequence_hz=None):
        pass

    def definir_rapport(self, canal, pourcentage):
        self.commandes.append((canal, pourcentage))
        info(f"servomoteur : canal {canal} -> {pourcentage} %")

    def invalider(self):
        pass


def essai_simule():
    titre("T06-04 — IR de la rampe qui commande la barrière", "SIMULATION")
    servo = FauxServo()
    barriere = Barriere(Horloge(), info, simuler=False, pilote=servo)
    barriere.demarrer()
    commande = Commande(barriere)
    ouverte = (config.BARRIERE_CANAL, config.BARRIERE_OUVERTE_PCT)
    fermee = (config.BARRIERE_CANAL, config.BARRIERE_FERMEE_PCT)

    etape("1. Rien ne bloque le signal")
    commande.traiter([0, 0, 1, 0x05, 16, 0])
    verifier("Barrière fermée", barriere.etat(), etats_barriere.FERMEE)

    etape("2. Signal bloqué")
    commande.traiter([1, 1, 1, 0x04, 0, 0])
    verifier("Barrière ouverte", barriere.etat(), etats_barriere.OUVERTE)
    verifier("Commande d'ouverture", servo.commandes[-1], ouverte)
    avant = len(servo.commandes)
    for _ in range(20):
        commande.traiter([1, 1, 1])                 # ancienne trame de 3 octets acceptée
    verifier("Toujours bloqué : aucune commande de plus", len(servo.commandes), avant)

    etape("3. Signal libéré")
    commande.traiter([0, 2, 1])
    verifier("Barrière refermée", barriere.etat(), etats_barriere.FERMEE)
    verifier("Commande de fermeture", servo.commandes[-1], fermee)

    etape("4. Lecture non fiable (ClickBoard ou rampe en défaut)")
    commande.traiter([1, 3, 1])
    commande.traiter([1, 3, 0])
    verifier("Non fiable : barrière fermée par sécurité", barriere.etat(), etats_barriere.FERMEE)


# ======================================================================
# Essai réel
# ======================================================================
def essai_reel():
    titre("T06-04 — IR de la rampe qui commande la barrière",
          "MATÉRIEL RÉEL (can0 + STM32 Bas + PCB-09 + servomoteur P5)")
    can_bus = CanManager(simulate=False)
    if not can_bus.connect():
        arreter_test(f"can0 indisponible : {can_bus.last_error}")

    barriere = Barriere(Horloge(), info, simuler=False)
    barriere.demarrer()
    if barriere.etat() != etats_barriere.FERMEE:
        can_bus.disconnect()
        arreter_test("servomoteur indisponible (HAT Pi-CAN_PWM branché ? main.py fermé ?)")

    commande = Commande(barriere)
    vu_bloque = vu_libre = False
    trames = 0

    consigne(f"Bloquez le signal de la rampe (main ou voiture), puis enlevez-la, plusieurs fois. "
             f"Durée : {DUREE_S:.0f} s (Ctrl+C pour arrêter).")
    fin = time.monotonic() + DUREE_S
    prochaine_demande = prochain_affichage = 0.0

    try:
        while time.monotonic() < fin:
            maintenant = time.monotonic()
            if maintenant >= prochaine_demande:
                prochaine_demande = maintenant + 0.1
                can_bus.send(proto.IR_LECTURE_CMD, [0x01])     # 0x302 : état complet de la rampe
            if maintenant >= prochain_affichage:
                prochain_affichage = maintenant + 1.0
                info(f"[{fin - maintenant:4.0f} s] IR {texte(commande.bloque)}, "
                     f"barrière {barriere.etat()}")

            message = can_bus.receive()
            if message is None:
                time.sleep(0.002)
                continue
            if message.arbitration_id != proto.IR_ENTREE_COMPLET:
                continue

            trames += 1
            commande.traiter(list(message.data))
            vu_bloque = vu_bloque or commande.bloque is True
            vu_libre = vu_libre or commande.bloque is False
    except KeyboardInterrupt:
        info("arrêt demandé (Ctrl+C)")
    finally:
        barriere.arreter()
        can_bus.disconnect()

    etape("Bilan")
    if trames == 0:
        arreter_test("aucune trame 0x311 du STM32 Bas (flashé ? bus branché ?)")
    verifier("Signal libre vu (barrière fermée)", vu_libre, True)
    verifier("Signal bloqué vu (barrière ouverte)", vu_bloque, True)
    verifier("Barrière fermée à la fin", barriere.etat(), etats_barriere.FERMEE)
    if not vu_bloque:
        consigne("L'IR de la rampe n'a jamais été vu bloqué : lancer test_t06_03_rampe.py "
                 "pour le diagnostic (masse J1-6, IR928 à la caméra du cellulaire).")


if MATERIEL_REEL:
    essai_reel()
else:
    essai_simule()

terminer()
