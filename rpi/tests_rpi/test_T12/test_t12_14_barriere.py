"""T12-14 — Barrière (servomoteur sur P5 du HAT) ouverte à l'entrée et à la sortie.

Essai :
    - Au démarrage du service, la barrière est fermée (BARRIERE_FERMEE_PCT).
    - Entrée : après le billet, T11 attend le véhicule sur sa place, la
      barrière s'ouvre (BARRIERE_OUVERTE_PCT); dès que l'IR de la place voit
      le véhicule, ou dès « Terminer » à l'écran, elle se ferme.
    - Un ancien dépôt repris au redémarrage du RPi n'ouvre pas la barrière.
    - Sortie : quand T12 attend que le client reprenne son véhicule sur la
      rampe (ATTENTE_DEPART), elle s'ouvre; dès que la rampe est libre, elle
      se ferme.
    - Servomoteur absent ou en erreur : aucune exception, la barrière est
      « INDISPONIBLE », une seule ligne au journal, le service continue, et
      un nouvel essai est fait après BARRIERE_REESSAI_S.
    - Une commande est envoyée seulement quand la position change.

Ce que le terminal montre : chaque commande envoyée au servomoteur (canal, %),
l'état de la barrière, de la sélection (T03), du dépôt (T11) et du retrait (T12).

Matériel minimal
    MATERIEL_REEL = False : aucun (servomoteur et STM32 simulés).
    MATERIEL_REEL = True  : RPi avec le HAT Pi-CAN_PWM (PCA9685 à 0x40) et le
                            servomoteur de la barrière sur P5. Rien d'autre :
                            le test ferme, ouvre et referme la barrière.

Exécution : python3 test_t12_14_barriere.py
"""


import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

# Ce test est dans rpi/tests_rpi/test_TXX/ : le dossier rpi/
# est ajouté au chemin de Python pour que « import config », « from models... » fonctionnent.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import config
from format_carte import carte_vers_texte
from hardware import protocole_can as proto
from horloge import Horloge
from models import barriere as etats_barriere
from models import t12_gestion_retrait as etats_retrait
from models.barriere import Barriere


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = False      # True = vrai servomoteur sur P5 | False = simulation
DUREE_POSITION_S = 3.0     # mode réel : temps pour regarder chaque position

# lancer_tous_les_tests.py force la simulation (ESA_SIMULATION=1) sans modifier les réglages
if os.environ.get("ESA_SIMULATION") == "1":
    MATERIEL_REEL = False


# ======================================================================
# OUTILS DU TEST — recopiés dans chaque test pour qu'il soit autonome :
# ce fichier n'a besoin d'aucun autre fichier de test, seulement du code de rpi/.
# Les fichiers CSV sont créés dans un dossier temporaire, effacé à la fin.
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
CARTE = 1111111111              # 2500 ¢ au départ
PLACE = "E1.3"


class FausseHorloge(Horloge):
    """Horloge qu'on avance à la main (maintenant() reste une vraie date)."""

    def __init__(self):
        self.t = 1000.0

    def monotone(self) -> float:
        return self.t

    def maintenant(self) -> float:
        return 1_800_000_000.0 + self.t

    def avancer(self, secondes: float):
        self.t += secondes


class FauxServo:
    """Remplace hardware/ServoMot.py : garde les commandes, peut tomber en panne."""

    def __init__(self):
        self.commandes = []         # (canal, %)
        self.panne = None           # exception levée par ouvrir(), ou None
        self.ouvert = False

    def ouvrir(self, frequence_hz=None):
        if self.panne is not None:
            raise self.panne
        self.ouvert = True

    def definir_rapport(self, canal, pourcentage):
        if not self.ouvert:
            raise OSError("bus fermé")
        self.commandes.append((canal, pourcentage))
        info(f"servomoteur : canal {canal} -> {pourcentage} %")

    def invalider(self):
        self.ouvert = False


def creer_dossier_donnees() -> Path:
    dossier = Path(tempfile.mkdtemp(prefix="esa_test_"))
    atexit.register(shutil.rmtree, dossier, True)
    (dossier / "comptes.csv").write_text(f"rfid,nom,solde\n{carte_vers_texte(CARTE)},Carte A,2500\n",
                                         encoding="utf-8")
    (dossier / "operations.csv").write_text("operation_id,rfid,type,montant\n", encoding="utf-8")
    return dossier


# ======================================================================
# Essai en simulation
# ======================================================================
def essai_module():
    etape("1. Module seul : positions, une commande par changement")
    journal = []
    horloge = FausseHorloge()
    servo = FauxServo()
    barriere = Barriere(horloge, journal.append, simuler=False, pilote=servo)

    verifier("Avant le démarrage : position inconnue", barriere.etat(), etats_barriere.INCONNUE)
    barriere.demarrer()
    verifier("Démarrage : barrière fermée", barriere.etat(), etats_barriere.FERMEE)
    verifier("Commande de fermeture (canal, %)", servo.commandes[-1],
             (config.BARRIERE_CANAL, config.BARRIERE_FERMEE_PCT))

    barriere.mettre_a_jour(True)
    verifier("Ouverture", barriere.etat(), etats_barriere.OUVERTE)
    verifier("Commande d'ouverture (canal, %)", servo.commandes[-1],
             (config.BARRIERE_CANAL, config.BARRIERE_OUVERTE_PCT))

    avant = len(servo.commandes)
    for _ in range(50):
        barriere.mettre_a_jour(True)
    verifier("Position inchangée : aucune commande de plus", len(servo.commandes), avant)

    barriere.mettre_a_jour(False)
    verifier("Fermeture", barriere.etat(), etats_barriere.FERMEE)

    etape("2. Servomoteur en panne : rien ne plante, nouvel essai plus tard")
    servo.panne = RuntimeError("PCA9685 introuvable à 0x40")
    servo.invalider()
    journal.clear()
    try:
        barriere.mettre_a_jour(True)
        for _ in range(100):
            barriere.mettre_a_jour(True)
        sans_exception = True
    except Exception as erreur:
        sans_exception = False
        info(f"exception : {erreur!r}")
    verifier("Aucune exception quand le servomoteur ne répond pas", sans_exception, True)
    verifier("Barrière indisponible", barriere.etat(), etats_barriere.INDISPONIBLE)
    verifier("Une seule ligne au journal pour la panne",
             len([ligne for ligne in journal if "indisponible" in ligne]), 1)
    for ligne in journal:
        info(f"journal : {ligne}")

    servo.panne = None
    horloge.avancer(config.BARRIERE_REESSAI_S / 2)
    barriere.mettre_a_jour(True)
    verifier("Avant le délai de réessai : encore indisponible", barriere.etat(), etats_barriere.INDISPONIBLE)
    horloge.avancer(config.BARRIERE_REESSAI_S)
    barriere.mettre_a_jour(True)
    verifier("Après le délai : servomoteur revenu, barrière ouverte", barriere.etat(), etats_barriere.OUVERTE)
    verifier("Retour annoncé au journal", any("de nouveau disponible" in ligne for ligne in journal), True)

    barriere.arreter()
    verifier("Arrêt du service : barrière fermée", barriere.etat(), etats_barriere.FERMEE)

    etape("3. Pilote absent (smbus2 manquant) et barrière désactivée")
    sans_pilote = Barriere(horloge, journal.append, simuler=False, pilote=None)
    sans_pilote._pilote = None
    sans_pilote.demarrer()
    sans_pilote.mettre_a_jour(True)
    verifier("Sans pilote : indisponible, sans exception", sans_pilote.etat(), etats_barriere.INDISPONIBLE)

    active = config.BARRIERE_ACTIVE
    try:
        config.BARRIERE_ACTIVE = False
        servo_inactif = FauxServo()
        inactive = Barriere(horloge, journal.append, simuler=False, pilote=servo_inactif)
        inactive.demarrer()
        inactive.mettre_a_jour(True)
        inactive.arreter()
        verifier("BARRIERE_ACTIVE = False : aucune commande", len(servo_inactif.commandes), 0)
        verifier("BARRIERE_ACTIVE = False : état", inactive.etat(), etats_barriere.DESACTIVEE)
    finally:
        config.BARRIERE_ACTIVE = active


def essai_service():
    """Service complet en simulation : la barrière suit T11 (entrée) et T12 (sortie)."""
    from controllers.service_rpi import ServiceRPi

    reglages = (config.MOTEURS_BRANCHES, config.IR_RAMPE_PRESENT, config.CARTE_RAMPE,
                config.DEPOT_ATTEND_IR, config.DUREE_MOUVEMENT_SIMULE_S)
    try:
        config.MOTEURS_BRANCHES = False
        config.IR_RAMPE_PRESENT = True
        config.CARTE_RAMPE = "BAS"
        config.DEPOT_ATTEND_IR = True
        config.DUREE_MOUVEMENT_SIMULE_S = 0.3

        horloge = FausseHorloge()
        dossier = creer_dossier_donnees()
        sequences = []          # séquences des IMPRESSION_CMD envoyées

        def preparer(nouveau):
            """Faux servomoteur et fausse imprimante de la Borne sur ce service.

            Le faux STM32 du dépôt ne simule pas l'imprimante : chaque
            IMPRESSION_CMD est notée, puis reçoit ses deux accusés dans imprimer_billet().
            """
            servo_neuf = FauxServo()
            nouveau.barriere.simuler = False        # le faux servomoteur reçoit les commandes
            nouveau.barriere._pilote = servo_neuf
            envoyer = nouveau.can.send

            def envoyer_et_noter(can_id, data):
                if can_id == proto.IMPRESSION_CMD:
                    sequences.append(data[0])
                return envoyer(can_id, data)

            nouveau.can.send = envoyer_et_noter
            return servo_neuf

        service = ServiceRPi(horloge, dossier,
                             simuler_rfid=True, simuler_can=True, simuler_mqtt=True)
        servo = preparer(service)
        indice = config.PLACES[PLACE]["indice_ir"]

        def executer(secondes: float, jusqua=None) -> bool:
            for _ in range(max(1, int(secondes / config.PERIODE_BOUCLE_S))):
                service.executer_tour()
                horloge.avancer(config.PERIODE_BOUCLE_S)
                if jusqua is not None and jusqua():
                    return True
            return False

        def etat() -> str:
            return service.instantane()["barriere"]

        def imprimer_billet() -> bool:
            if not executer(2, jusqua=lambda: bool(sequences)):
                return False
            sequence = sequences.pop()
            for _ in range(2):
                service.impression.traiter_reponse_can(
                    SimpleNamespace(arbitration_id=proto.IMPRESSION_ETAT, data=bytes([sequence, 1])))
            info(f"Borne (simulée) : billet imprimé, 2 accusés de la séquence {sequence}")
            return True

        etape("4. Service : démarrage")
        service.demarrer()
        executer(0.5)
        verifier("Barrière fermée au démarrage", etat(), etats_barriere.FERMEE)

        etape(f"5. Entrée : sélection de {PLACE}, billet, attente du véhicule (T11)")
        service.selectionner_emplacement(config.PLACES[PLACE]["numero"])
        verifier("Billet imprimé", imprimer_billet(), True)
        attend = executer(5, jusqua=service.gestion_depot.attente_en_cours)
        info(f"T03 : {service.selection.etat} — {service.selection.message}")
        verifier("T11 attend le véhicule après le billet", attend, True)
        executer(0.2)
        verifier("Barrière ouverte pendant l'attente du véhicule", etat(), etats_barriere.OUVERTE)
        transaction_id = service.selection.transaction_id

        info(f"Véhicule posé sur {PLACE} (IR présent)")
        service.faux_stm32.definir_ir_place(indice, True)
        depose = executer(3, jusqua=lambda: not service.gestion_depot.attente_en_cours())
        executer(0.2)
        verifier("Dépôt confirmé par l'IR", depose, True)
        verifier("Barrière fermée après le dépôt", etat(), etats_barriere.FERMEE)
        service.terminer_selection()
        executer(0.2)

        etape("6. Sortie : retrait payé, véhicule sur la rampe (T12 ATTENTE_DEPART)")
        service.demander_retrait(transaction_id)
        executer(0.2)
        service.retrait.confirmer_retrait_et_figer_montant()
        service.simuler_carte(carte_vers_texte(CARTE))
        executer(1, jusqua=lambda: service.retrait.etat == etats_retrait.ATTENTE_PLACE_LIBRE)
        info(f"T12 : {service.retrait.etat} — {service.retrait.message}")
        verifier("Barrière fermée pendant que le véhicule quitte sa place", etat(), etats_barriere.FERMEE)

        info(f"Véhicule enlevé de {PLACE} (IR absent)")
        service.faux_stm32.definir_ir_place(indice, False)
        executer(5, jusqua=lambda: service.retrait.etat == etats_retrait.ATTENTE_ARRIVEE_SORTIE)
        info(f"T12 : {service.retrait.etat} — {service.retrait.message}")
        verifier("Barrière fermée en attendant le véhicule sur la rampe", etat(), etats_barriere.FERMEE)

        info("Véhicule posé sur la rampe (IR de rampe présent)")
        service.faux_stm32.definir_ir_rampe(True)
        executer(3, jusqua=lambda: service.retrait.etat == etats_retrait.ATTENTE_DEPART)
        executer(0.2)
        info(f"T12 : {service.retrait.etat} — {service.retrait.message}")
        verifier("T12 attend le départ du client", service.retrait.etat, etats_retrait.ATTENTE_DEPART)
        verifier("Barrière ouverte pour la sortie", etat(), etats_barriere.OUVERTE)

        info("Le client reprend son véhicule (IR de rampe absent)")
        service.faux_stm32.definir_ir_rampe(False)
        executer(3, jusqua=lambda: service.retrait.etat != etats_retrait.ATTENTE_DEPART)
        executer(0.2)
        info(f"T12 : {service.retrait.etat} — {service.retrait.message}")
        verifier("Barrière fermée après la sortie", etat(), etats_barriere.FERMEE)

        ouvertures = [c for c in servo.commandes if c[1] == config.BARRIERE_OUVERTE_PCT]
        verifier("Deux ouvertures en tout (entrée puis sortie)", len(ouvertures), 2)

        etape("7. Service avec le servomoteur en panne : le service continue")
        servo.panne = OSError("[Errno 121] Remote I/O error")
        servo.invalider()
        service.barriere._prochain_essai = 0.0
        service.selectionner_emplacement(config.PLACES["E1.5"]["numero"])
        imprimer_billet()
        attend = executer(5, jusqua=service.gestion_depot.attente_en_cours)
        verifier("Le dépôt démarre quand même", attend, True)
        verifier("Barrière indisponible", etat(), etats_barriere.INDISPONIBLE)
        service.faux_stm32.definir_ir_place(config.PLACES["E1.5"]["indice_ir"], True)
        depose = executer(3, jusqua=lambda: not service.gestion_depot.attente_en_cours())
        verifier("Le dépôt se termine quand même", depose, True)
        service.terminer_selection()
        executer(0.2)

        etape("8. Bouton « Terminer » avant que le véhicule soit sur sa place")
        servo.panne = None
        service.barriere._prochain_essai = 0.0
        place_terminer = "E2.2"
        service.selectionner_emplacement(config.PLACES[place_terminer]["numero"])
        imprimer_billet()
        executer(5, jusqua=service.gestion_depot.attente_en_cours)
        executer(0.2)
        verifier("Barrière ouverte après le billet", etat(), etats_barriere.OUVERTE)
        info("Le client appuie sur « Terminer » (véhicule pas encore détecté)")
        service.terminer_selection()
        executer(0.2)
        verifier("Barrière fermée dès « Terminer »", etat(), etats_barriere.FERMEE)
        verifier("T11 attend encore le véhicule (barrière fermée)",
                 service.gestion_depot.attente_en_cours(), True)
        service.faux_stm32.definir_ir_place(config.PLACES[place_terminer]["indice_ir"], True)
        depose = executer(3, jusqua=lambda: not service.gestion_depot.attente_en_cours())
        executer(0.2)
        verifier("Dépôt confirmé ensuite par l'IR", depose, True)
        verifier("Barrière toujours fermée après ce dépôt", etat(), etats_barriere.FERMEE)

        etape("9. Ancien dépôt jamais terminé, repris au redémarrage du RPi")
        place_reprise = "E1.7"
        service.selectionner_emplacement(config.PLACES[place_reprise]["numero"])
        imprimer_billet()
        executer(5, jusqua=service.gestion_depot.attente_en_cours)
        info(f"RPi arrêté pendant que T11 attend le véhicule sur {place_reprise}")
        service.arreter()

        service = ServiceRPi(horloge, dossier,
                             simuler_rfid=True, simuler_can=True, simuler_mqtt=True)
        servo = preparer(service)
        service.demarrer()
        executer(2)
        verifier("Au redémarrage : T11 reprend l'attente de l'ancien dépôt",
                 service.gestion_depot.attente_en_cours(), True)
        verifier("Barrière fermée malgré l'ancien dépôt repris", etat(), etats_barriere.FERMEE)
        verifier("Aucune ouverture envoyée au servomoteur",
                 [c for c in servo.commandes if c[1] == config.BARRIERE_OUVERTE_PCT], [])

        service.arreter()
    finally:
        (config.MOTEURS_BRANCHES, config.IR_RAMPE_PRESENT, config.CARTE_RAMPE,
         config.DEPOT_ATTEND_IR, config.DUREE_MOUVEMENT_SIMULE_S) = reglages


def essai_simule():
    titre("T12-14 — Barrière (servomoteur) à l'entrée et à la sortie", "SIMULATION")
    essai_module()
    essai_service()


# ======================================================================
# Essai avec le vrai servomoteur
# ======================================================================
def essai_reel():
    titre("T12-14 — Barrière (servomoteur) à l'entrée et à la sortie",
          "MATÉRIEL RÉEL (PCA9685 du HAT, servomoteur sur P5)")
    journal = []
    barriere = Barriere(Horloge(), lambda ligne: (journal.append(ligne), info(f"journal : {ligne}")),
                        simuler=False)
    info(f"Canal {config.BARRIERE_CANAL}, fermée = {config.BARRIERE_FERMEE_PCT} %, "
         f"ouverte = {config.BARRIERE_OUVERTE_PCT} % (config.py)")

    etape("1. Fermeture")
    barriere.demarrer()
    if barriere.etat() == etats_barriere.INDISPONIBLE:
        arreter_test(f"servomoteur introuvable : {barriere.derniere_erreur}")
    consigne(f"La barrière doit être FERMÉE (regardez pendant {DUREE_POSITION_S:.0f} s)")
    time.sleep(DUREE_POSITION_S)
    verifier("Commande de fermeture acceptée", barriere.etat(), etats_barriere.FERMEE)

    etape("2. Ouverture")
    barriere.mettre_a_jour(True)
    consigne(f"La barrière doit être OUVERTE (regardez pendant {DUREE_POSITION_S:.0f} s)")
    time.sleep(DUREE_POSITION_S)
    verifier("Commande d'ouverture acceptée", barriere.etat(), etats_barriere.OUVERTE)

    etape("3. Fermeture")
    barriere.mettre_a_jour(False)
    consigne("La barrière doit être de nouveau FERMÉE")
    time.sleep(1.0)
    verifier("Commande de fermeture acceptée", barriere.etat(), etats_barriere.FERMEE)

    info("Si les positions sont inversées ou pas assez grandes : trouver les bons % sur la page")
    info("« Test moteur (P5) » de l'écran, puis changer BARRIERE_FERMEE_PCT et")
    info("BARRIERE_OUVERTE_PCT dans config.py.")


if MATERIEL_REEL:
    essai_reel()
else:
    essai_simule()

terminer()
