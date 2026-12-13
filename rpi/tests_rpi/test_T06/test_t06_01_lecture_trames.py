"""T06-01 — Lecture des trames IR par le RPi (présent / absent / inconnu).

Essai (fiche T06, « Intégration RPi ») : le RPi reçoit et décode les trames
IR en distinguant absence (False), présence (True) et inconnu (None).
Une resynchronisation ne crée pas de fausse transition, un événement perdu
déclenche une demande d'état complet (0x302), et un STM32 muet rend ses
capteurs inconnus.

Ce que le terminal montre : chaque trame envoyée au module ou reçue du bus,
l'état des 14 places et de la rampe, et les demandes 0x302 du RPi.

Matériel minimal
    MATERIEL_REEL = False : aucun (trames construites par le test).
    MATERIEL_REEL = True  : RPi avec can0 + STM32 Bas flashé (code T06) et
                            ses deux ClickBoards câblées aux plaques IR.
                            Le STM32 Haut n'est pas nécessaire.

Exécution : python3 test_t06_01_lecture_trames.py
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
from models.stationnement import Stationnement
from models.t06_detection_ir import EtatsIR


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai bus can0 et STM32 Bas | False = simulation
PLACE_ESSAI = "E1.3"       # mode réel : place où l'opérateur met la main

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


def texte_etat(valeur) -> str:
    return {True: "présent", False: "absent", None: "inconnu"}[valeur]


def afficher_places(etats: EtatsIR):
    for niveau in (1, 2):
        noms = [nom for nom, place in config.PLACES.items() if place["niveau"] == niveau]
        ligne = "  ".join(f"{nom}={texte_etat(etats.obtenir_place(config.PLACES[nom]['indice_ir']))}"
                          for nom in noms)
        info(f"Étage {niveau} : {ligne}")
    info(f"Rampe  : {texte_etat(etats.obtenir_rampe())}")


def trame_hex(can_id: int, donnees) -> str:
    return f"0x{can_id:03X} [" + " ".join(f"{octet:02X}" for octet in donnees) + "]"


# ======================================================================
# Doublures pour la simulation
# ======================================================================
class FausseHorloge:
    def __init__(self):
        self.t = 1000.0

    def monotone(self) -> float:
        return self.t

    def maintenant(self) -> float:
        return self.t

    def avancer(self, secondes: float):
        self.t += secondes


class FauxCan:
    """Garde les trames envoyées par le RPi."""

    def __init__(self):
        self.envoyees = []

    def send(self, can_id: int, data: list) -> bool:
        self.envoyees.append((can_id, list(data)))
        info(f"RPi -> bus : {trame_hex(can_id, data)}")
        return True

    def demandes(self, cible=None) -> int:
        return len([1 for can_id, data in self.envoyees
                    if can_id == proto.IR_LECTURE_CMD and (cible is None or data == [cible])])


# ======================================================================
# Essai en simulation
# ======================================================================
def essai_simule():
    titre("T06-01 — Lecture des trames IR par le RPi", "SIMULATION (aucun matériel)")
    horloge = FausseHorloge()
    bus = FauxCan()
    stationnement = Stationnement(horloge)
    changements = []
    config.CARTE_RAMPE = "BAS"      # banc : la rampe est lue par le STM32 Bas
    etats = EtatsIR(bus, stationnement, horloge, journal=info,
                    signaler_presence=lambda capteur, valeur: changements.append((capteur, valeur)))

    def recevoir(can_id, donnees):
        info(f"bus -> RPi : {trame_hex(can_id, donnees)}")
        etats.traiter_trame(can_id, bytes(donnees))

    indice_e2_4 = config.PLACES["E2.4"]["indice_ir"]   # indice 10 par défaut
    indice_e1_3 = config.PLACES["E1.3"]["indice_ir"]   # indice 2 par défaut

    etape("1. Au démarrage, rien n'est connu")
    afficher_places(etats)
    verifier("Place E1.3 avant toute trame", etats.obtenir_place(indice_e1_3), None)
    verifier("Rampe avant toute trame", etats.obtenir_rampe(), None)

    etape("2. Heartbeat du Bas : le RPi demande l'état complet (0x302 [01])")
    recevoir(proto.HEARTBEAT_BAS, [0, proto.HEARTBEAT_PRET])
    verifier("Demande 0x302 envoyée au Bas", bus.demandes(0x01), 1)

    etape("3. État complet valide 0x301 : E2.4 présente, les autres absentes")
    masque = 1 << indice_e2_4
    recevoir(proto.IR_BAS_COMPLET, [masque & 0xFF, masque >> 8, 0, 1])
    afficher_places(etats)
    verifier("E2.4 présente", etats.obtenir_place(indice_e2_4), True)
    verifier("E1.3 absente", etats.obtenir_place(indice_e1_3), False)
    verifier("Modèle partagé mis à jour (E2.4)", stationnement.presence_places["E2.4"], True)
    verifier("T12 prévenu de E2.4", ("E2.4", True) in changements, True)

    etape("4. Événement 0x300 : voiture sur E1.3")
    changements.clear()
    recevoir(proto.IR_BAS_CHANGEMENT, [indice_e1_3, 1, 1])
    verifier("E1.3 présente", etats.obtenir_place(indice_e1_3), True)
    verifier("Un seul changement signalé", changements, [("E1.3", True)])

    etape("5. Resynchronisation identique : aucune fausse transition")
    changements.clear()
    masque = (1 << indice_e2_4) | (1 << indice_e1_3)
    recevoir(proto.IR_BAS_COMPLET, [masque & 0xFF, masque >> 8, 1, 1])
    verifier("Aucun changement signalé", changements, [])

    etape("6. Trou dans le compteur (2 manquant) : état complet redemandé")
    horloge.avancer(2)
    avant = bus.demandes(0x01)
    recevoir(proto.IR_BAS_CHANGEMENT, [indice_e1_3, 0, 3])
    verifier("E1.3 absente", etats.obtenir_place(indice_e1_3), False)
    verifier("Nouvelle demande 0x302 [01]", bus.demandes(0x01), avant + 1)

    etape("7. Trames invalides : ignorées")
    recevoir(proto.IR_BAS_CHANGEMENT, [14, 1, 4])          # indice hors limites
    recevoir(proto.IR_BAS_CHANGEMENT, [indice_e1_3, 7, 4])  # présence ni 0 ni 1
    recevoir(proto.IR_BAS_CHANGEMENT, [indice_e1_3, 1])     # trop courte
    verifier("E1.3 toujours absente", etats.obtenir_place(indice_e1_3), False)

    etape("8. État complet NON valide (validité 0) : places inconnues, pas libres")
    recevoir(proto.IR_BAS_COMPLET, [0, 0, 4, 0])
    afficher_places(etats)
    verifier("E2.4 inconnue", etats.obtenir_place(indice_e2_4), None)
    verifier("E1.3 inconnue (et non « absente »)", etats.obtenir_place(indice_e1_3), None)
    verifier("Modèle partagé : E1.3 inconnue", stationnement.presence_places["E1.3"], None)

    etape("9. Retour à un état valide")
    recevoir(proto.IR_BAS_COMPLET, [0, 0, 4, 1])
    verifier("E1.3 absente", etats.obtenir_place(indice_e1_3), False)

    etape("10. Heartbeat du Bas perdu : places inconnues")
    horloge.avancer(config.DELAI_PERTE_HEARTBEAT_S + 0.5)
    etats.mettre_a_jour()
    verifier("E1.3 inconnue après la perte", etats.obtenir_place(indice_e1_3), None)

    etape("11. Le Bas revient : nouvelle demande d'état complet")
    avant = bus.demandes(0x01)
    recevoir(proto.HEARTBEAT_BAS, [1, proto.HEARTBEAT_PRET])
    verifier("Demande 0x302 [01] au retour", bus.demandes(0x01), avant + 1)

    etape("12. Rampe : 0x311 puis 0x310")
    recevoir(proto.IR_ENTREE_COMPLET, [0, 0, 1])
    verifier("Rampe libre", etats.obtenir_rampe(), False)
    recevoir(proto.IR_ENTREE_CHANGEMENT, [0, 1, 1])
    verifier("Rampe occupée", etats.obtenir_rampe(), True)
    verifier("Modèle partagé : rampe", stationnement.presence_rampe, True)

    etape("13. Rampe lue par le Bas : compteur séparé, inconnue si le Bas se tait")
    recevoir(proto.IR_BAS_COMPLET, [0, 0, 10, 1])          # places : compteur 10
    avant = bus.demandes()
    recevoir(proto.IR_ENTREE_CHANGEMENT, [0, 0, 2])         # rampe : compteur 1 -> 2
    recevoir(proto.IR_BAS_CHANGEMENT, [indice_e1_3, 1, 11])  # places : compteur 10 -> 11
    verifier("Rampe libre", etats.obtenir_rampe(), False)
    verifier("Aucun faux « événement perdu » (compteurs séparés)", bus.demandes(), avant)
    horloge.avancer(2)                                       # au plus une demande par seconde
    recevoir(proto.IR_ENTREE_CHANGEMENT, [0, 1, 4])         # rampe : 3 manquant
    verifier("Trou du compteur de la rampe : 0x302 [01] au Bas", bus.demandes(0x01) > 0 and bus.demandes() == avant + 1, True)
    recevoir(proto.IR_ENTREE_COMPLET, [1, 4, 0])            # validité 0
    verifier("Rampe inconnue (validité 0)", etats.obtenir_rampe(), None)
    verifier("Places toujours connues", etats.obtenir_place(indice_e1_3), True)
    recevoir(proto.IR_ENTREE_COMPLET, [1, 4, 1])
    verifier("Rampe occupée de nouveau", etats.obtenir_rampe(), True)
    horloge.avancer(2)
    recevoir(proto.HEARTBEAT_HAUT, [0, proto.HEARTBEAT_PRET])
    horloge.avancer(config.DELAI_PERTE_HEARTBEAT_S - 1)
    recevoir(proto.HEARTBEAT_BAS, [2, proto.HEARTBEAT_PRET])
    horloge.avancer(1.5)
    etats.mettre_a_jour()                                    # Haut perdu, Bas encore vu
    verifier("Haut perdu : rampe toujours connue", etats.obtenir_rampe(), True)
    horloge.avancer(config.DELAI_PERTE_HEARTBEAT_S)
    etats.mettre_a_jour()                                    # Bas perdu
    verifier("Bas perdu : rampe inconnue", etats.obtenir_rampe(), None)
    verifier("Bas perdu : places inconnues", etats.obtenir_place(indice_e1_3), None)

    etape("14. Demande manuelle et paramètres invalides")
    etats.demander_synchronisation()
    verifier("0x302 [FF] envoyée", bus.demandes(0xFF), 1)
    for mauvais in (0, 3, "1", True):
        try:
            etats.demander_synchronisation(mauvais)
            refuse = False
        except Exception:
            refuse = True
        verifier(f"Cible {mauvais!r} refusée", refuse, True)
    try:
        etats.obtenir_place(14)
        refuse = False
    except Exception:
        refuse = True
    verifier("Indice 14 refusé", refuse, True)


# ======================================================================
# Essai avec le vrai STM32 Bas
# ======================================================================
def essai_reel():
    titre("T06-01 — Lecture des trames IR par le RPi", "MATÉRIEL RÉEL (can0 + STM32 Bas)")
    can_bus = CanManager(simulate=False)
    if not can_bus.connect():
        arreter_test(f"can0 indisponible : {can_bus.last_error}")

    horloge = Horloge()
    stationnement = Stationnement(horloge)
    changements = []
    etats = EtatsIR(can_bus, stationnement, horloge, journal=info,
                    signaler_presence=lambda capteur, valeur: changements.append((capteur, valeur)))

    def ecouter(secondes: float, jusqua=None):
        """Lit le bus pendant quelques secondes. Retourne True si jusqua() devient vrai."""
        fin = time.monotonic() + secondes
        while time.monotonic() < fin:
            message = can_bus.receive()
            if message is None:
                time.sleep(0.002)
            else:
                if message.arbitration_id in (proto.IR_BAS_CHANGEMENT, proto.IR_BAS_COMPLET):
                    info(f"bus -> RPi : {trame_hex(message.arbitration_id, message.data)}")
                etats.traiter_trame_can(message)
            etats.mettre_a_jour()
            if jusqua is not None and jusqua():
                return True
        return False

    indice = config.PLACES[PLACE_ESSAI]["indice_ir"]

    etape("1. Heartbeat du STM32 Bas (0x042)")
    vu = ecouter(3, jusqua=lambda: etats._suivi["BAS"]["vu"] is not None)
    if not vu:
        arreter_test("aucun heartbeat du STM32 Bas en 3 s (carte flashée ? bus branché ?)")
    verifier("Heartbeat du Bas reçu", vu, True)

    etape("2. État complet des 14 places (demandé avec 0x302 [01])")
    etats.demander_synchronisation(0x01)
    complet = ecouter(3, jusqua=lambda: None not in etats.places)
    afficher_places(etats)
    verifier("État complet valide reçu (aucune place inconnue)", complet, True)

    etape(f"3. Présence sur {PLACE_ESSAI} (indice IR {indice})")
    consigne(f"Mettez la main (ou une voiture) sur {PLACE_ESSAI}, dans les 15 s")
    vue = ecouter(15, jusqua=lambda: etats.obtenir_place(indice) is True)
    verifier(f"{PLACE_ESSAI} présente", etats.obtenir_place(indice), True)
    if not vue:
        afficher_places(etats)
        info("Si une autre place a changé : corriger l'ordre (T06_CANAUX_MIKROBUS1/2 "
             "côté STM32, ou indice_ir dans config.PLACES)")

    consigne(f"Retirez la main de {PLACE_ESSAI}, dans les 15 s")
    ecouter(15, jusqua=lambda: etats.obtenir_place(indice) is False)
    verifier(f"{PLACE_ESSAI} absente", etats.obtenir_place(indice), False)

    etape("Changements reçus pendant l'essai")
    for capteur, valeur in changements:
        info(f"{capteur} -> {texte_etat(valeur)}")

    can_bus.disconnect()


if MATERIEL_REEL:
    essai_reel()
else:
    essai_simule()

terminer()
