"""T07-10 — Ordre des DEL et des IR d'un étage (diagnostic du banc).

Essai : pour chaque place de l'étage, SEULE sa DEL devient bleue.
L'opérateur pose la voiture sur la place bleue et le test lit quel IR la
voit. Si l'IR donne une autre place, la DEL et l'IR ne concordent pas :
le test affiche la ligne T06_CANAUX_MIKROBUS à recopier dans le
carte_config.h du STM32 Bas pour que l'IR suive les DEL.

Pourquoi aligner l'IR sur les DEL : à l'écran, le client choisit une place,
sa DEL devient bleue et il y pose sa voiture. Le dépôt n'est confirmé que
si l'IR voit la voiture sur CETTE place.

Matériel minimal
    MATERIEL_REEL = False : aucun (faux STM32, DEL et IR dans le même ordre).
    MATERIEL_REEL = True  : can0 + STM32 Bas (IR) + la carte des DEL de
                            l'étage (Borne pour l'étage 1, Bas pour l'étage 2)
                            + une voiture. Le STM32 Haut n'est pas nécessaire.

Exécution : python3 test_t07_10_ordre_del_ir.py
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
from models.t07_gestion_eclairage import GestionEclairage
from simulation.faux_stm32 import FauxStm32


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai bus can0 + vrais STM32 | False = simulation
ETAGE = 1                  # 1 = E1.1 à E1.7 (DEL : Borne) | 2 = E2.1 à E2.7 (DEL : Bas)

# lancer_tous_les_tests.py force la simulation (ESA_SIMULATION=1) sans modifier les réglages
if os.environ.get("ESA_SIMULATION") == "1":
    MATERIEL_REEL = False


# ======================================================================
# OUTILS DU TEST — recopiés dans chaque test pour qu'il soit autonome :
# ce fichier n'a besoin d'aucun autre fichier de test, seulement du code de rpi/.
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


# ---------- Décodage lisible des trames CAN (protocole ESA v1.6) ----------
NOMS_CAN = {
    0x001: "ARRET_HAUT", 0x002: "ARRET_BAS", 0x003: "ARRET_BORNE", 0x004: "ARRET_RPI",
    0x010: "DEFAUT_HAUT", 0x011: "DEFAUT_BAS", 0x012: "DEFAUT_BORNE",
    0x040: "HEARTBEAT_RPI", 0x041: "HEARTBEAT_HAUT", 0x042: "HEARTBEAT_BAS", 0x043: "HEARTBEAT_BORNE",
    0x050: "REARMEMENT_CMD", 0x051: "REARMEMENT_HAUT", 0x052: "REARMEMENT_BAS", 0x053: "REARMEMENT_BORNE",
    0x080: "SYNCHRO_CMD",
    0x100: "ELEVATION_CMD", 0x110: "ROTATION_CMD", 0x120: "BRAS_CMD", 0x130: "ECLAIRAGE_CMD",
    0x200: "ELEVATION_ETAT", 0x210: "ROTATION_ETAT", 0x220: "BRAS_ETAT",
    0x300: "IR_BAS_CHANGEMENT", 0x301: "IR_BAS_COMPLET", 0x302: "IR_LECTURE_CMD",
    0x310: "IR_ENTREE_CHANGEMENT", 0x311: "IR_ENTREE_COMPLET",
    0x340: "DEL_PLACE_CMD", 0x341: "DEL_ETAGE1_ETAT", 0x342: "DEL_ETAGE2_ETAT",
    0x350: "ECLAIRAGE_NIVEAU0_ETAT", 0x351: "ECLAIRAGE_NIVEAU1_ETAT", 0x352: "ECLAIRAGE_NIVEAU2_ETAT",
}
ACTIONS_CAN = {
    0x100: {0: "arrêt", 1: "déplacer", 3: "soulever", 4: "abaisser"},
    0x110: {0: "arrêt", 1: "déplacer"},
    0x120: {0: "arrêt", 1: "déployer", 2: "rétracter"},
}
RESULTATS_CAN = {0: "refusé", 1: "accepté", 2: "terminé", 3: "interrompu", 4: "défaut"}
ETATS_HEARTBEAT = {0: "initialisation", 1: "prêt", 2: "occupé", 3: "verrouillé", 4: "défaut"}
HEARTBEATS = (0x040, 0x041, 0x042, 0x043)


def decoder_trame(can_id: int, donnees) -> str:
    """Une trame CAN en texte : identifiant, nom, octets bruts et champs."""
    d = list(donnees)
    brut = " ".join(f"{octet:02X}" for octet in d)

    try:
        if can_id in ACTIONS_CAN:
            cible = {0x100: "niveau", 0x110: "angle", 0x120: "réservé"}[can_id]
            champs = f"séq={d[0]} action={ACTIONS_CAN[can_id].get(d[1], d[1])} {cible}={d[2]}"
        elif can_id in (0x200, 0x210, 0x220):
            champs = f"séq={d[0]} résultat={RESULTATS_CAN.get(d[1], d[1])} position={d[2]} défaut={d[3]}"
        elif can_id == 0x340:
            mode = "clignotant 1 Hz" if d[5] else "fixe"
            champs = f"séq={d[0]} place={d[1]} R={d[2]} V={d[3]} B={d[4]} mode={mode}"
        elif can_id in (0x341, 0x342):
            champs = f"séq={d[0]} place={d[1]} résultat={'appliqué' if d[2] == 1 else 'REFUSÉ'}"
        elif can_id == 0x130:
            champs = f"séq={d[0]} niveau={d[1]} R={d[2]} V={d[3]} B={d[4]}"
        elif can_id in (0x350, 0x351, 0x352):
            champs = f"séq={d[0]} niveau={d[1]} résultat={'appliqué' if d[2] == 1 else 'REFUSÉ'}"
        elif can_id in (0x001, 0x002, 0x003, 0x004):
            champs = f"motif={d[0]} source={d[1]} détail={d[2]}"
        elif can_id in (0x010, 0x011, 0x012):
            champs = f"source={d[0]} code={d[1]} gravité={d[2]} détail={d[3]}"
        elif can_id in HEARTBEATS:
            champs = f"compteur={d[0]} état={ETATS_HEARTBEAT.get(d[1], d[1])}"
        elif can_id == 0x050:
            champs = f"séq={d[0]} action={d[1]}"
        elif can_id in (0x051, 0x052, 0x053):
            champs = f"séq={d[0]} résultat={'accepté' if d[1] == 1 else 'REFUSÉ'} motif={d[2]}"
        elif can_id == 0x080:
            champs = f"cible={ {1: 'capteurs', 2: 'moteurs', 3: 'tous'}.get(d[0], d[0]) }"
        elif can_id == 0x300:
            champs = f"IR place {d[0]} -> {'présent' if d[1] else 'absent'} compteur={d[2]}"
        elif can_id == 0x301:
            masque = d[0] | (d[1] << 8)
            presents = [indice for indice in range(14) if masque & (1 << indice)]
            champs = f"IR présents={presents} compteur={d[2]} valide={d[3] == 1}"
        elif can_id == 0x310:
            champs = f"IR rampe -> {'présent' if d[1] else 'absent'} compteur={d[2]}"
        elif can_id == 0x311:
            champs = f"IR rampe={'présent' if d[0] else 'absent'} compteur={d[1]} valide={d[2] == 1}"
        else:
            champs = ""
    except IndexError:
        champs = "(trame trop courte)"

    return f"0x{can_id:03X} {NOMS_CAN.get(can_id, '?'):<20} [{brut}]  {champs}"


# ---------- Banc CAN seul (T07) : bus + faux STM32, avec trace des trames ----------
# Couleurs lues dans config.COULEURS_DEL (les valeurs peuvent changer)
NOMS_COULEURS = {
    config.COULEURS_DEL["LIBRE"]: "vert", config.COULEURS_DEL["RESERVE"]: "bleu",
    config.COULEURS_DEL["OCCUPE"]: "rouge", config.COULEURS_DEL["MAINTENANCE"]: "orange",
    config.COULEURS_DEL["DEFAUT"]: "jaune clignotant", (0, 0, 0, 0): "éteinte",
}


def nom_couleur(couleur) -> str:
    couleur = tuple(couleur)
    return NOMS_COULEURS.get(couleur, "R={} V={} B={} mode={}".format(*couleur))


class BancCan:
    """Bus CAN + faux STM32, rien d'autre. Chaque trame est affichée.

    fonctions_reelles = None : bus virtuel, tout est simulé.
    fonctions_reelles = {"del_niveau1"} : vrai bus can0; le vrai STM32
        fournit ces fonctions, le faux STM32 simule les autres.
    """

    def __init__(self, fonctions_reelles=None, trace: bool = True):
        reel = fonctions_reelles is not None
        self.trace = trace
        self.horloge = HorlogeTest(temps_reel=reel)
        self.can = CanManager(simulate=not reel)

        if not self.can.connect():
            arreter_test(f"Bus CAN inaccessible : {self.can.last_error}")

        info(f"Bus CAN ouvert : {'can0 (réel)' if reel else 'bus virtuel (simulation)'}")
        self.faux_stm32 = FauxStm32(self.horloge, bus_reel=reel, fonctions_reelles=fonctions_reelles or ())
        self.envoyees = []      # (identifiant, données) envoyées par le RPi
        self.recues = []        # (identifiant, données) reçues des STM32
        self.receveurs = []     # fonctions(message) appelées pour chaque trame reçue
        self.taches = []        # fonctions appelées à chaque tour

        envoyer = self.can.send

        def envoyer_et_afficher(can_id, donnees):
            resultat = envoyer(can_id, donnees)
            self.envoyees.append((can_id, list(donnees)))
            if self.trace:
                self._afficher("RPi -> CAN", can_id, donnees)
            return resultat

        self.can.send = envoyer_et_afficher

    def _afficher(self, sens: str, can_id: int, donnees):
        if can_id not in HEARTBEATS:
            temps = self.horloge.monotone() - 1000.0
            print(f"      [t={temps:7.2f} s] {sens} {decoder_trame(can_id, donnees)}")

    def executer(self, secondes: float, jusqua=None) -> bool:
        """Fait tourner le bus pendant « secondes » (ou jusqu'à la condition)."""
        for _ in range(max(1, int(secondes / config.PERIODE_BOUCLE_S))):
            self.faux_stm32.mettre_a_jour()
            message = self.can.receive()

            while message is not None:
                self.recues.append((message.arbitration_id, list(message.data)))
                if self.trace:
                    self._afficher("CAN -> RPi", message.arbitration_id, message.data)
                for receveur in self.receveurs:
                    receveur(message)
                message = self.can.receive()

            for tache in self.taches:
                tache()

            un_tour_de_temps(self.horloge)

            if jusqua is not None and jusqua():
                return True

        return False

    def trames(self, can_id: int) -> list:
        """Données des trames de cet identifiant envoyées par le RPi."""
        return [donnees for identifiant, donnees in self.envoyees if identifiant == can_id]

    def afficher_del(self, numeros=range(1, 15)):
        """Couleur que chaque DEL a reçue du point de vue du faux STM32."""
        lignes = []
        for numero in numeros:
            couleur = self.faux_stm32.del_places.get(numero)
            lignes.append([numero, "(aucune consigne)" if couleur is None else nom_couleur(couleur)])
        tableau(["DEL n°", "couleur appliquée (faux STM32)"], lignes)

    def fermer(self):
        self.can.disconnect()
        self.faux_stm32.fermer()


# ======================================================================
# ESSAI
# ======================================================================
PLACES = [nom for nom, place in config.PLACES.items() if place["niveau"] == ETAGE]
PLACES.sort(key=lambda nom: config.PLACES[nom]["numero"])
BASE = 0 if ETAGE == 1 else 7                       # premier indice IR de l'étage
MIKROBUS = "MIKROBUS2" if ETAGE == 1 else "MIKROBUS1"
CARTE_DEL = "Borne" if ETAGE == 1 else "Bas"

titre(f"T07-10 — Ordre des DEL et des IR de l'étage {ETAGE}",
      "MATÉRIEL RÉEL : can0 + STM32 Bas et " + CARTE_DEL if MATERIEL_REEL
      else "SIMULATION : faux STM32 sur bus virtuel")

# Mode réel : le faux STM32 ne simule rien (les vrais STM32 répondent)
banc = BancCan({"BAS", "BORNE", "HAUT"} if MATERIEL_REEL else None, trace=False)
stationnement = Stationnement(banc.horloge)
eclairage = GestionEclairage(banc.can, horloge=banc.horloge)
ir = EtatsIR(banc.can, stationnement, banc.horloge, journal=info)
banc.receveurs += [ir.traiter_trame_can,
                   lambda message: eclairage.traiter_retour_can(message.arbitration_id, message.data)]
banc.taches += [eclairage.mettre_a_jour, ir.mettre_a_jour]


def presents() -> list:
    """Places (des deux étages) où l'IR voit un véhicule."""
    return [nom for nom, presence in stationnement.presence_places.items() if presence]


def poser(nom: str, present: bool):
    """Simulation : la voiture est posée sur la place (DEL et IR dans le même ordre)."""
    banc.faux_stm32.definir_ir_place(config.PLACES[nom]["indice_ir"], present)


etape("1. STM32 présents")
etage_connu = lambda: all(stationnement.presence_places[nom] is not None for nom in PLACES)
banc.executer(5, jusqua=etage_connu)
verifier(f"IR de l'étage {ETAGE} fiables (STM32 Bas)", etage_connu(), True)
if not etage_connu():
    arreter_test("Le STM32 Bas ne donne pas l'état des IR : vérifier son flash, can0 et "
                 "l'alimentation 3,3 V des PCB-06")

if MATERIEL_REEL and ETAGE == 1:
    # Le code de la Borne du 11 décembre (ordre des DEL inversé) envoie aussi
    # la luminosité 0x320 toutes les 500 ms : c'est la preuve qu'il est flashé.
    banc.executer(2, jusqua=lambda: any(i == proto.LUMINOSITE_ETAT for i, _ in banc.recues))
    nouveau = any(i == proto.LUMINOSITE_ETAT for i, _ in banc.recues)
    verifier("Borne avec le code à jour (luminosité 0x320 reçue)", nouveau, True)
    if not nouveau:
        arreter_test("La Borne n'a pas le code à jour (ordre des DEL de l'étage 1). "
                     "Faire git pull, puis Clean, Build et flasher STM32_Borne, et relancer ce test")

etape(f"2. Étage {ETAGE} au vert, sans véhicule")
eclairage.appliquer_etats_complets({nom: "LIBRE" for nom in PLACES})
banc.executer(2)
if MATERIEL_REEL and presents():
    consigne(f"Enlever tout véhicule ({', '.join(presents())}), puis Entrée")
    input()
    banc.executer(1.5)
verifier("Aucun véhicule détecté au départ", presents(), [])

etape("3. Une place bleue à la fois : poser la voiture dessus")
resultats = {}                      # place bleue -> places vues par l'IR
for nom in PLACES:
    eclairage.definir_etat_place(nom, "RESERVE")
    banc.executer(1)

    if MATERIEL_REEL:
        reponse = input(f"\n>>> {nom} : poser la voiture sur la place où la DEL est BLEUE, "
                        "puis Entrée ('s' = sauter) : ").strip().lower()
        if reponse == "s":
            eclairage.definir_etat_place(nom, "LIBRE")
            banc.executer(1)
            continue
    else:
        poser(nom, True)

    banc.executer(1.5)
    resultats[nom] = presents()
    info(f"DEL bleue de {nom} -> IR : {', '.join(resultats[nom]) or 'aucune place'}")

    if MATERIEL_REEL:
        input(">>> Enlever la voiture, puis Entrée : ")
    else:
        poser(nom, False)
    eclairage.definir_etat_place(nom, "LIBRE")
    banc.executer(1.5)

etape("4. Bilan")
tableau(["DEL bleue", "IR qui voit la voiture", "concorde"],
        [[nom, ", ".join(vus) or "aucune", "oui" if vus == [nom] else "NON"]
         for nom, vus in resultats.items()])
for nom, vus in resultats.items():
    verifier(f"{nom} : l'IR voit la voiture sur la même place", vus, [nom])

CORRECTION_RPI = MATERIEL_REEL and (
    (ETAGE == 1 and (config.IR_ETAGE1_ORDRE_INVERSE or config.IR_ETAGE1_PRESENCE_INVERSEE))
    or (ETAGE == 2 and config.IR_ETAGE2_PRESENCE_INVERSEE))

if CORRECTION_RPI and any(vus != [nom] for nom, vus in resultats.items()):
    info("")
    info(f"Les IR de l'étage {ETAGE} sont déjà corrigés par le RPi (config.py) :")
    info(f"    IR_ETAGE1_ORDRE_INVERSE = {config.IR_ETAGE1_ORDRE_INVERSE}")
    info(f"    IR_ETAGE1_PRESENCE_INVERSEE = {config.IR_ETAGE1_PRESENCE_INVERSEE}")
    info(f"    IR_ETAGE2_PRESENCE_INVERSEE = {config.IR_ETAGE2_PRESENCE_INVERSEE}")
    info("Changer l'un ou l'autre dans config.py et relancer ce test (rien à flasher).")
elif resultats and any(vus != [nom] for nom, vus in resultats.items()):
    # Canal de la ClickBoard (0-7) -> indice de place. Départ : le réglage
    # actuel du STM32 Bas (T06_CANAUX_... de carte_config.h, places dans l'ordre).
    canaux = [BASE + c for c in range(7)] + [None]
    nouveaux = [None] * 8
    non_vues = []

    for nom, vus in resultats.items():
        voulu = config.PLACES[nom]["indice_ir"]
        if len(vus) == 1 and config.PLACES[vus[0]]["niveau"] == ETAGE:
            canal = canaux.index(config.PLACES[vus[0]]["indice_ir"])
            nouveaux[canal] = voulu
        else:
            non_vues.append(nom)

    # Place jamais vue : elle garde son canal actuel s'il est libre
    for nom in non_vues:
        voulu = config.PLACES[nom]["indice_ir"]
        canal = canaux.index(voulu)
        if nouveaux[canal] is None:
            nouveaux[canal] = voulu

    texte = ", ".join("0xFFU" if v is None else f"{v}U" for v in nouveaux)
    info("")
    info("CORRECTION à recopier dans stm32_bas/STM32_Bas/Core/Commun/carte_config.h,")
    info("puis Clean, Build et flasher le STM32 Bas, et relancer ce test :")
    info("")
    info(f"#define T06_CANAUX_{MIKROBUS}      {{ {texte} }}")
    info("")
    info("(Calculée à partir du réglage d'origine, places dans l'ordre. Si la ligne a déjà été")
    info(" changée, ne pas la recopier : m'envoyer le tableau ci-dessus.)")
    if non_vues:
        info(f"Jamais vue(s) par l'IR : {', '.join(non_vues)} — capteur, câble J1, ou capteur")
        info("branché sur le canal 8 (IR_IN8) de la ClickBoard, que le STM32 n'écoute pas.")
    if any(vus and config.PLACES[vus[0]]["niveau"] != ETAGE for vus in resultats.values()):
        info("Une voiture a été vue sur l'AUTRE étage : câbles IR des deux étages inversés ?")
elif resultats:
    info(f"Les DEL et les IR de l'étage {ETAGE} concordent : rien à changer.")

banc.fermer()
terminer()
