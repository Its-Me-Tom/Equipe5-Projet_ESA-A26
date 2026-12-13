"""T06-03 — Diagnostic de l'IR de la rampe (PCB-09 sur le STM32 Bas).

But : savoir pourquoi la rampe ne réagit pas, sans oscilloscope. Le STM32 Bas
ajoute 3 octets de diagnostic à IR_ENTREE_COMPLET (0x311) :
    DB3 bit 0 : dernière mesure, porteuse reçue (émetteur allumé)
        bit 1 : IR_OUT à 0 même émetteur éteint (récepteur bloqué ?)
        bit 2 : timer et broches de la rampe démarrés
    DB4 : mesures « porteuse reçue » parmi les 16 dernières (émetteur allumé)
    DB5 : IR_OUT à 0 parmi les 16 dernières (émetteur éteint)

Le test lit la rampe VIDE, puis avec la MAIN, puis avec la VOITURE, compare
et dit quoi faire : câblage ou émetteur, récepteur bloqué, émetteur qui
éclaire directement le récepteur, voiture qui ne renvoie pas l'IR, ou valeur
de RAMPE_PRESENCE_SI_RECU (carte_config.h du STM32 Bas) à mettre.

Sur le banc, les places reçoivent l'IR SANS voiture (renvoyé par la plaque
du dessus) et le perdent AVEC la voiture : la voiture renvoie mal l'IR. Sans
rien au-dessus de la rampe, la voiture peut donc passer inaperçue.

Matériel minimal
    MATERIEL_REEL = False : aucun (trames construites par le test).
    MATERIEL_REEL = True  : RPi avec can0 + STM32 Bas flashé avec le code de la
                            rampe à jour (0x311 de 6 octets) + PCB-09 branché
                            (P11 et P9). Fermer main.py avant le test.

Exécution : python3 test_t06_03_rampe.py
"""


import os
import sys
import time

# Ce test est dans rpi/tests_rpi/test_TXX/ : le dossier rpi/
# est ajouté au chemin de Python pour que « import config », « from models... » fonctionnent.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from hardware import protocole_can as proto
from hardware.can_manager import CanManager
from horloge import Horloge
from models.stationnement import Stationnement
from models.t06_detection_ir import EtatsIR


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai bus can0 et STM32 Bas | False = simulation
DUREE_PHASE_S = 6.0        # mode réel : durée de chaque lecture (rampe vide, puis main)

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


def trame_hex(can_id: int, donnees) -> str:
    return f"0x{can_id:03X} [" + " ".join(f"{octet:02X}" for octet in donnees) + "]"


# ======================================================================
# Lecture du diagnostic et conseil
# ======================================================================
HAUT = 12       # sur 16 : « presque toujours »
BAS = 4         # sur 16 : « presque jamais »


def lire_diagnostic(donnees) -> dict | None:
    """0x311 de 6 octets -> dict. None si l'ancienne trame de 3 octets (code pas à jour)."""
    if len(donnees) < 6:
        return None
    return {
        "presence": donnees[0] == 1,
        "valide": donnees[2] == 1,
        "recue": bool(donnees[3] & 0x01),
        "bloquee": bool(donnees[3] & 0x02),
        "materiel": bool(donnees[3] & 0x04),
        "recues_16": donnees[4],
        "bloquees_16": donnees[5],
    }


def texte_diagnostic(d: dict) -> str:
    return (f"présence={'oui' if d['presence'] else 'non'} valide={'oui' if d['valide'] else 'non'}  "
            f"porteuse reçue {d['recues_16']:2d}/16  IR_OUT à 0 émetteur éteint {d['bloquees_16']:2d}/16"
            + ("" if d["materiel"] else "  TIMER NON DÉMARRÉ"))


def conseil(vide: dict, main: dict, voiture: dict) -> tuple[str, str]:
    """Compare la rampe vide, avec la main et avec la voiture. Retourne (code, texte)."""
    phases = (vide, main, voiture)

    if not all(d["materiel"] for d in phases):
        return ("MATERIEL", "Le timer TIM12 ou les broches de la rampe n'ont pas démarré : "
                            "Clean, Build, puis reflasher le STM32 Bas.")

    if all(d["bloquees_16"] >= HAUT for d in phases):
        return ("BLOQUE", "IR_OUT reste à 0 même émetteur éteint : fil IR_OUT (J1-3) touché à la "
                          "masse ou sur la mauvaise broche (doit être P11 broche 2 = PC8), ou "
                          "TSSP4038 en panne.")

    if all(d["recues_16"] <= BAS for d in phases):
        return ("JAMAIS", "Le récepteur ne voit jamais la porteuse, même avec la main : regarder "
                          "l'IR928 avec la caméra d'un cellulaire (il doit scintiller). S'il reste "
                          "noir : IR_PWM (J1-2 -> P11 broche 1 = PB14) ou 3,3 V (J1-1 -> P11 "
                          "broche 6). S'il scintille : IR_OUT (J1-3 -> P11 broche 2 = PC8), masse "
                          "(J1-6 -> P11 broche 5), ou TSSP4038 mal orienté.")

    if all(d["recues_16"] >= HAUT for d in phases):
        return ("TOUJOURS", "Le récepteur voit toujours la porteuse : l'IR928 éclaire directement "
                            "le TSSP4038, ou un objet fixe renvoie l'IR. Masquer les côtés de "
                            "l'émetteur (gaine, ruban noir) ou enlever l'objet.")

    if vide["recues_16"] <= BAS and voiture["recues_16"] >= HAUT:
        return ("SI_RECU_1", "Ça marche : la voiture renvoie l'IR. Garder RAMPE_PRESENCE_SI_RECU 1 "
                             "dans carte_config.h (valeur actuelle).")

    if vide["recues_16"] >= HAUT and voiture["recues_16"] <= BAS:
        return ("SI_RECU_0", "Ça marche, mais à l'envers : la voiture COUPE l'IR. Mettre "
                             "RAMPE_PRESENCE_SI_RECU 0 dans carte_config.h, puis reflasher le Bas.")

    if vide["recues_16"] <= BAS and main["recues_16"] >= HAUT and voiture["recues_16"] <= BAS:
        return ("VOITURE", "Le capteur marche (la main est vue) mais la voiture ne renvoie pas "
                           "l'IR, comme sur les places. Solution 1 : coller un carton ou papier "
                           "BLANC au-dessus du capteur de la rampe (à la hauteur des plaques "
                           "au-dessus des places), puis mettre RAMPE_PRESENCE_SI_RECU 0 et "
                           "reflasher le Bas. Solution 2 : coller du papier blanc sous la "
                           "voiture (RAMPE_PRESENCE_SI_RECU 1 reste bon). Relancer ce test après.")

    return ("INSTABLE", "Lecture instable (entre les deux) : rapprocher la main ou la voiture "
                        "(2-5 cm), vérifier l'alignement de l'IR928 et du TSSP4038, puis relancer.")


def moyenne(diagnostics: list) -> dict:
    """Moyenne des comptes sur les dernières trames d'une phase (les 3 dernières)."""
    derniers = diagnostics[-3:]
    resultat = dict(derniers[-1])
    resultat["recues_16"] = round(sum(d["recues_16"] for d in derniers) / len(derniers))
    resultat["bloquees_16"] = round(sum(d["bloquees_16"] for d in derniers) / len(derniers))
    resultat["materiel"] = all(d["materiel"] for d in derniers)
    return resultat


# ======================================================================
# Essai en simulation
# ======================================================================
def trame(presence, recues, bloquees, materiel=True, valide=True, recue=None):
    recue = recues >= 8 if recue is None else recue
    return [int(presence), 5, int(valide),
            (1 if recue else 0) | (2 if bloquees >= 8 else 0) | (4 if materiel else 0),
            recues, bloquees]


def essai_simule():
    titre("T06-03 — Diagnostic de l'IR de la rampe", "SIMULATION (trames construites par le test)")

    etape("1. Lecture des octets de diagnostic")
    donnees = trame(True, 16, 0)
    d = lire_diagnostic(donnees)
    info(f"{trame_hex(proto.IR_ENTREE_COMPLET, donnees)} -> {texte_diagnostic(d)}")
    verifier("Présence", d["presence"], True)
    verifier("Porteuse reçue 16/16", d["recues_16"], 16)
    verifier("Récepteur non bloqué", d["bloquee"], False)
    verifier("Matériel démarré", d["materiel"], True)
    verifier("Ancienne trame de 3 octets : pas de diagnostic", lire_diagnostic([0, 1, 1]), None)

    etape("2. Le RPi lit toujours l'état de la rampe dans une trame de 6 octets")
    journal = []

    class FauxCan:
        def send(self, can_id, data):
            return True

    horloge = Horloge()
    etats = EtatsIR(FauxCan(), Stationnement(horloge), horloge, journal=journal.append)
    etats.traiter_trame(proto.IR_ENTREE_COMPLET, bytes(trame(True, 16, 0)))
    verifier("Rampe présente (6 octets)", etats.obtenir_rampe(), True)
    etats.traiter_trame(proto.IR_ENTREE_COMPLET, bytes(trame(False, 0, 0)))
    verifier("Rampe absente (6 octets)", etats.obtenir_rampe(), False)
    verifier("Aucune trame rejetée", [ligne for ligne in journal if "ignorée" in ligne], [])

    etape("3. Conseils selon ce que voit le capteur")
    rien, tout = trame(0, 0, 0), trame(1, 16, 0)
    cas = [
        ("vide 0, main 16, voiture 16", rien, tout, tout, "SI_RECU_1"),
        ("vide 16, main 0, voiture 0", tout, rien, rien, "SI_RECU_0"),
        ("vide 0, main 16, voiture 0", rien, tout, rien, "VOITURE"),
        ("toujours 0/16", rien, rien, rien, "JAMAIS"),
        ("toujours 16/16", tout, tout, tout, "TOUJOURS"),
        ("bloqué à 0 émetteur éteint", trame(1, 16, 16), trame(1, 16, 16), trame(1, 16, 16), "BLOQUE"),
        ("timer non démarré", trame(0, 0, 0, materiel=False), rien, rien, "MATERIEL"),
        ("entre les deux", trame(0, 7, 0), trame(0, 9, 0), trame(0, 8, 0), "INSTABLE"),
    ]
    for nom, vide, main, voiture, attendu in cas:
        code, texte = conseil(lire_diagnostic(vide), lire_diagnostic(main), lire_diagnostic(voiture))
        verifier(f"{nom} -> {attendu}", code, attendu)
        info(texte)


# ======================================================================
# Essai avec le vrai STM32 Bas
# ======================================================================
def essai_reel():
    titre("T06-03 — Diagnostic de l'IR de la rampe", "MATÉRIEL RÉEL (can0 + STM32 Bas + PCB-09)")
    can_bus = CanManager(simulate=False)
    if not can_bus.connect():
        arreter_test(f"can0 indisponible : {can_bus.last_error}")

    def lire_phase(secondes: float) -> list:
        """Demande l'état complet 4 fois par seconde et garde les diagnostics reçus."""
        diagnostics = []
        anciennes = 0
        fin = time.monotonic() + secondes
        prochaine_demande = 0.0

        while time.monotonic() < fin:
            if time.monotonic() >= prochaine_demande:
                prochaine_demande = time.monotonic() + 0.25
                can_bus.send(proto.IR_LECTURE_CMD, [0x01])

            message = can_bus.receive()
            if message is None:
                time.sleep(0.002)
                continue
            if message.arbitration_id != proto.IR_ENTREE_COMPLET:
                continue

            d = lire_diagnostic(message.data)
            if d is None:
                anciennes += 1
                continue
            diagnostics.append(d)
            info(texte_diagnostic(d))

        if not diagnostics and anciennes:
            arreter_test("le STM32 Bas envoie l'ancienne trame 0x311 (3 octets) : il n'a pas le "
                         "code de la rampe à jour. Clean, Build, puis reflasher le Bas.")
        if not diagnostics:
            arreter_test("aucune trame 0x311 du STM32 Bas (carte flashée ? bus branché ? "
                         "RAMPE_ACTIVE à 1 sur le Bas ?)")
        return diagnostics

    etape("1. Rampe VIDE")
    consigne(f"Rien sur la rampe, ne pas mettre la main ({DUREE_PHASE_S:.0f} s)")
    vide = moyenne(lire_phase(DUREE_PHASE_S))

    etape("2. Main sur la rampe")
    consigne(f"Mettez la main à 2-5 cm au-dessus du capteur de la rampe et laissez-la "
             f"({DUREE_PHASE_S:.0f} s)")
    time.sleep(2.0)
    main = moyenne(lire_phase(DUREE_PHASE_S))

    etape("3. Voiture sur la rampe")
    consigne(f"Enlevez la main et posez la VOITURE sur le capteur de la rampe ({DUREE_PHASE_S:.0f} s)")
    time.sleep(3.0)
    voiture = moyenne(lire_phase(DUREE_PHASE_S))

    etape("4. Bilan")
    info(f"Rampe vide : {texte_diagnostic(vide)}")
    info(f"Avec main  : {texte_diagnostic(main)}")
    info(f"Voiture    : {texte_diagnostic(voiture)}")
    code, texte = conseil(vide, main, voiture)
    consigne(texte)

    verifier("Timer et broches de la rampe démarrés",
             vide["materiel"] and main["materiel"] and voiture["materiel"], True)
    verifier("La voiture est détectée", code in ("SI_RECU_1", "SI_RECU_0"), True)
    if code == "SI_RECU_1":
        verifier("Rampe vide lue « absente »", vide["presence"], False)
        verifier("Voiture lue « présente »", voiture["presence"], True)

    can_bus.disconnect()


if MATERIEL_REEL:
    essai_reel()
else:
    essai_simule()

terminer()
