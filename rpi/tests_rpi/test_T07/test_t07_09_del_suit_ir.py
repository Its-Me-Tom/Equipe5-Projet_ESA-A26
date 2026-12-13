"""T07-09 — Les DEL suivent l'IR (état matériel prioritaire).

Essai (réglage config.DEL_SUIT_IR) :
    - place LIBRE + IR « présent » -> DEL rouge (couleur OCCUPE);
    - le véhicule part (IR « absent ») -> DEL verte de nouveau;
    - place OCCUPÉE (ancienne transaction) + IR « absent » -> DEL verte;
    - IR inconnu (STM32 Bas muet, ClickBoard en panne) -> DEL selon l'état logique;
    - seule la DEL change : l'état de la place reste le même (écran, PC);
    - RÉSERVÉE, MAINTENANCE et DÉFAUT gardent leur couleur;
    - réglage à False -> la DEL suit seulement l'état de la place.

Ce que le terminal montre : les trames IR reçues, les trames DEL 0x340
envoyées (place, couleur) et l'état logique de la place.

Matériel minimal
    MATERIEL_REEL = False : aucun (trames IR construites par le test).
    MATERIEL_REEL = True  : RPi avec can0 + STM32 Bas flashé (code T06) avec la
                            plaque IR de PLACE_ESSAI + le STM32 qui porte sa DEL
                            (E1.x -> STM32 Borne, E2.x -> STM32 Bas).

Exécution : python3 test_t07_09_del_suit_ir.py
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
from models import stationnement as etats
from models.stationnement import Stationnement
from models.t06_detection_ir import EtatsIR
from models.t07_gestion_eclairage import GestionEclairage


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai bus can0 + STM32 | False = simulation
PLACE_ESSAI = "E1.3"       # mode réel : place vide où l'opérateur met la main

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


def consigne(texte: str):
    print(f"\n>>> {texte}", flush=True)


def confirmer(question: str) -> bool:
    """Demande à l'opérateur ce qu'il voit (mode réel)."""
    reponse = input(f"\n>>> {question} (o/n) : ").strip().lower()
    return verifier(f"Observation : {question}", reponse, "o")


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


def trame_hex(can_id: int, donnees) -> str:
    return f"0x{can_id:03X} [" + " ".join(f"{octet:02X}" for octet in donnees) + "]"


NOMS_COULEURS = {tuple(valeur): nom for nom, valeur in config.COULEURS_DEL.items()}


# ======================================================================
# Doublures
# ======================================================================
class FausseHorloge:
    """Horloge arrêtée : aucune retransmission DEL pendant l'essai."""

    def __init__(self):
        self.debut = time.time()

    def monotone(self) -> float:
        return 0.0

    def maintenant(self) -> float:
        return self.debut


class FauxCan:
    """Garde la dernière couleur envoyée à chaque DEL."""

    def __init__(self):
        self.sequence = 0
        self.couleurs = {}                  # numéro de place -> nom de couleur

    def next_sequence(self) -> int:
        self.sequence = (self.sequence + 1) & 0xFF
        return self.sequence

    def send(self, can_id: int, data: list) -> bool:
        if can_id == proto.DEL_PLACE_CMD:
            couleur = NOMS_COULEURS.get(tuple(data[2:6]), tuple(data[2:6]))
            self.couleurs[data[1]] = couleur
            info(f"RPi -> bus : {trame_hex(can_id, data)}  (DEL P{data[1]} : {couleur})")
        return True


class Banc:
    """T06 + T07 assemblés comme dans le service."""

    def __init__(self, horloge, can):
        self.can = can
        self.stationnement = Stationnement(horloge)
        self.ir = EtatsIR(can, self.stationnement, horloge, journal=info)
        self.eclairage = GestionEclairage(can, self.stationnement, horloge, info)

    def tour(self):
        self.ir.mettre_a_jour()
        self.eclairage.mettre_a_jour()

    def etat(self, place: str) -> str:
        return self.stationnement.etats_places[place]


def numero(place: str) -> int:
    return config.PLACES[place]["numero"]


def indice(place: str) -> int:
    return config.PLACES[place]["indice_ir"]


# ======================================================================
# Essai en simulation
# ======================================================================
def essai_simule():
    titre("T07-09 — Les DEL suivent l'IR (état matériel prioritaire)",
          "SIMULATION (aucun matériel)")
    reglage = config.DEL_SUIT_IR
    config.DEL_SUIT_IR = True
    can = FauxCan()
    banc = Banc(FausseHorloge(), can)
    compteur = [0]

    def ir(place: str, present: bool):
        compteur[0] += 1
        donnees = [indice(place), int(present), compteur[0]]
        info(f"bus -> RPi : {trame_hex(proto.IR_BAS_CHANGEMENT, donnees)}  "
             f"(IR {place} {'présent' if present else 'absent'})")
        banc.ir.traiter_trame(proto.IR_BAS_CHANGEMENT, bytes(donnees))
        banc.tour()

    try:
        etape("1. Démarrage : E1.4 et E2.5 OCCUPÉES par d'anciennes transactions, IR tous absents")
        banc.stationnement.etats_places["E1.4"] = etats.PLACE_OCCUPEE
        banc.stationnement.etats_places["E2.5"] = etats.PLACE_OCCUPEE
        banc.tour()
        verifier("IR encore inconnu : DEL P4 rouge (état logique)", can.couleurs.get(4), "OCCUPE")
        banc.ir.traiter_trame(proto.IR_BAS_COMPLET, bytes([0, 0, 0, 1, 0x03]))
        banc.tour()
        verifier("14 DEL vertes (aucun véhicule détecté)",
                 [can.couleurs.get(n) for n in range(1, 15)], ["LIBRE"] * 14)
        verifier("E1.4 reste OCCUPEE (écran et PC)", banc.etat("E1.4"), etats.PLACE_OCCUPEE)
        banc.stationnement.etats_places["E1.4"] = etats.PLACE_LIBRE
        banc.stationnement.etats_places["E2.5"] = etats.PLACE_LIBRE
        banc.tour()

        etape("2. Véhicule posé sur E1.3 (libre, non réservée)")
        ir("E1.3", True)
        verifier("DEL P3 rouge", can.couleurs.get(3), "OCCUPE")
        verifier("E1.3 reste LIBRE (écran et PC)", banc.etat("E1.3"), etats.PLACE_LIBRE)
        verifier("Les autres DEL restent vertes", can.couleurs.get(4), "LIBRE")

        etape("3. Le véhicule part")
        ir("E1.3", False)
        verifier("DEL P3 verte de nouveau", can.couleurs.get(3), "LIBRE")

        etape("4. Étage 2 : véhicule sur E2.4, puis le STM32 Bas devient non fiable")
        ir("E2.4", True)
        verifier("DEL P11 rouge", can.couleurs.get(11), "OCCUPE")
        banc.ir.traiter_trame(proto.IR_BAS_COMPLET, bytes([0, 0, 0, 0, 0x00]))
        banc.tour()
        verifier("IR inconnu : DEL P11 verte (l'état de la place)", can.couleurs.get(11), "LIBRE")
        banc.stationnement.etats_places["E2.6"] = etats.PLACE_OCCUPEE
        banc.tour()
        verifier("IR inconnu : place OCCUPÉE E2.6 rouge (l'état de la place)",
                 can.couleurs.get(13), "OCCUPE")
        banc.stationnement.etats_places["E2.6"] = etats.PLACE_LIBRE
        banc.ir.traiter_trame(proto.IR_BAS_COMPLET, bytes([0, 0, 1, 1, 0x03]))
        banc.tour()

        etape("5. Place RÉSERVÉE avec un véhicule détecté : le bleu reste")
        banc.stationnement.etats_places["E1.5"] = etats.PLACE_RESERVEE
        banc.tour()
        ir("E1.5", True)
        verifier("DEL P5 bleue", can.couleurs.get(5), "RESERVE")
        banc.stationnement.etats_places["E1.6"] = etats.PLACE_MAINTENANCE
        banc.tour()
        verifier("Place en MAINTENANCE sans véhicule : DEL P6 orange", can.couleurs.get(6), "MAINTENANCE")
        banc.stationnement.etats_places["E1.6"] = etats.PLACE_DEFAUT
        banc.tour()
        verifier("Place en DÉFAUT sans véhicule : DEL P6 jaune", can.couleurs.get(6), "DEFAUT")

        etape("6. Redémarrage de la Borne : la DEL rouge est renvoyée rouge")
        ir("E1.7", True)
        can.couleurs.clear()
        banc.eclairage.renvoyer_consignes("BORNE")
        verifier("DEL P7 renvoyée rouge", can.couleurs.get(7), "OCCUPE")
        verifier("DEL P1 renvoyée verte", can.couleurs.get(1), "LIBRE")

        etape("7. DEL_SUIT_IR = False : la DEL suit seulement l'état")
        config.DEL_SUIT_IR = False
        banc.tour()
        verifier("DEL P7 verte (véhicule toujours détecté)", can.couleurs.get(7), "LIBRE")
    finally:
        config.DEL_SUIT_IR = reglage


# ======================================================================
# Essai avec le vrai matériel
# ======================================================================
def essai_reel():
    carte = "BORNE" if config.PLACES[PLACE_ESSAI]["niveau"] == 1 else "BAS"
    titre("T07-09 — Les DEL suivent l'IR (état matériel prioritaire)",
          f"MATÉRIEL RÉEL (can0 + STM32 Bas pour l'IR, STM32 {carte} pour la DEL)")
    if not config.DEL_SUIT_IR:
        arreter_test("config.DEL_SUIT_IR est à False")

    can_bus = CanManager(simulate=False)
    if not can_bus.connect():
        arreter_test(f"can0 indisponible : {can_bus.last_error}")

    banc = Banc(Horloge(), can_bus)

    def ecouter(secondes: float, jusqua=None) -> bool:
        fin = time.monotonic() + secondes
        while time.monotonic() < fin:
            message = can_bus.receive()
            if message is None:
                time.sleep(0.002)
            else:
                banc.ir.traiter_trame_can(message)
                banc.eclairage.traiter_retour_can(message.arbitration_id, message.data)
            banc.tour()
            if jusqua is not None and jusqua():
                return True
        return False

    try:
        etape("1. État complet du STM32 Bas")
        banc.ir.demander_synchronisation(0x01)
        if not ecouter(6, jusqua=lambda: None not in banc.ir.places):
            arreter_test("aucun état complet valide du STM32 Bas en 6 s")

        consigne(f"Laissez la place {PLACE_ESSAI} VIDE (3 s)")
        ecouter(3)
        verifier(f"IR {PLACE_ESSAI} absent", banc.stationnement.presence_places[PLACE_ESSAI], False)
        confirmer(f"La DEL de {PLACE_ESSAI} est VERTE ?")

        etape("2. Véhicule posé")
        consigne(f"Mettez la main (ou une voiture) sur {PLACE_ESSAI}, dans les 20 s")
        ecouter(20, jusqua=lambda: banc.stationnement.presence_places[PLACE_ESSAI] is True)
        ecouter(1)
        verifier(f"IR {PLACE_ESSAI} présent", banc.stationnement.presence_places[PLACE_ESSAI], True)
        verifier(f"{PLACE_ESSAI} reste LIBRE", banc.etat(PLACE_ESSAI), etats.PLACE_LIBRE)
        confirmer(f"La DEL de {PLACE_ESSAI} est ROUGE ?")

        etape("3. Véhicule enlevé")
        consigne(f"Enlevez la main de {PLACE_ESSAI}, dans les 20 s")
        ecouter(20, jusqua=lambda: banc.stationnement.presence_places[PLACE_ESSAI] is False)
        ecouter(1)
        confirmer(f"La DEL de {PLACE_ESSAI} est VERTE de nouveau ?")
    finally:
        can_bus.disconnect()


if MATERIEL_REEL:
    essai_reel()
else:
    essai_simule()

terminer()
