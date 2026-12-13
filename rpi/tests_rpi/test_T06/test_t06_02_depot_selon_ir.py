"""T06-02 — Les IR des places dans la sélection (T03) et le dépôt (T11).

Essai (fiche T06, section 7) :
    T03 : une place libre où l'IR voit déjà un véhicule est refusée.
    T11 : après le billet, la place reste RÉSERVÉE jusqu'à ce que l'IR de la
          place voie le véhicule; elle passe alors à OCCUPÉ et la facturation
          commence. Après config.DELAI_DEPOT_IR_S :
            IR « absent » -> dépôt annulé, place remise LIBRE;
            IR inconnu    -> dépôt confirmé sans détection (anomalie), pour ne
                             jamais perdre le véhicule ni son billet.
          Un IR inconnu ne confirme jamais AVANT le délai.

Ce que le terminal montre : les trames IR reçues, l'état de la place, de la
transaction (T04) et le message de T03 affiché à l'écran.

Matériel minimal
    MATERIEL_REEL = False : aucun (trames IR construites par le test).
    MATERIEL_REEL = True  : RPi avec can0 + STM32 Bas flashé (code T06) et la
                            plaque IR de PLACE_ESSAI. Le billet n'est pas
                            imprimé (imprimante simulée), le Haut n'est pas utilisé.

Exécution : python3 test_t06_02_depot_selon_ir.py
"""


import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# Ce test est dans rpi/tests_rpi/test_TXX/ : le dossier rpi/
# est ajouté au chemin de Python pour que « import config », « from models... » fonctionnent.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import config
# Ce test valide le refus de T03 : la vérification IR est activée,
# même si config.py la désactive pour le banc.
config.SELECTION_VERIFIE_IR = True
from hardware import protocole_can as proto
from hardware.can_manager import CanManager
from horloge import Horloge
from models import stationnement as etats
from models import t03_selection_emplacement as selection_etats
from models import t04_gestion_transactions as etats_transaction
from models.stationnement import Stationnement
from models.t02_fichier_comptes import FichierComptes
from models.t02_gestion_comptes import GestionComptes
from models.t03_selection_emplacement import GestionSelection
from models.t04_gestion_transactions import GestionTransactions
from models.t06_detection_ir import EtatsIR
from models.t11_gestion_depot import GestionDepot


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = True       # True = vrai bus can0 et STM32 Bas | False = simulation
PLACE_ESSAI = "E1.3"       # mode réel : place vide où l'opérateur met la main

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


def trame_hex(can_id: int, donnees) -> str:
    return f"0x{can_id:03X} [" + " ".join(f"{octet:02X}" for octet in donnees) + "]"


# ======================================================================
# Doublures
# ======================================================================
class FausseHorloge:
    """Horloge qu'on avance à la main (maintenant() reste une vraie date)."""

    def __init__(self):
        self.debut = time.time() - 60
        self.t = 0.0

    def monotone(self) -> float:
        return self.t

    def maintenant(self) -> float:
        return self.debut + self.t

    def avancer(self, secondes: float):
        self.t += secondes


class FauxCan:
    def send(self, can_id: int, data: list) -> bool:
        info(f"RPi -> bus : {trame_hex(can_id, data)}")
        return True


class FausseImpression:
    """T05 simulée : le billet est toujours accepté (pas d'imprimante)."""

    def imprimer(self, transaction_id: int, numero: int) -> bool:
        info(f"(billet {transaction_id:06d} de la place {numero} : imprimante simulée)")
        return True


class Banc:
    """T03 + T04 + T06 + T11 assemblés comme dans le service, fichiers temporaires."""

    def __init__(self, horloge, can):
        self.dossier = Path(tempfile.mkdtemp(prefix="esa_t06_"))
        (self.dossier / "comptes.csv").write_text("rfid,nom,solde\n", encoding="utf-8")
        (self.dossier / "operations.csv").write_text("operation_id,rfid,type,montant\n", encoding="utf-8")

        self.horloge = horloge
        self.stationnement = Stationnement(horloge)
        comptes = GestionComptes(FichierComptes(self.dossier / "comptes.csv", self.dossier / "operations.csv"))
        self.transactions = GestionTransactions(comptes, self.dossier / "transactions.csv", horloge)
        self.ir = EtatsIR(can, self.stationnement, horloge, journal=info)
        self.depot = GestionDepot(self.stationnement, self.transactions, horloge, info)
        self.selection = GestionSelection(self.stationnement, self.transactions, FausseImpression(),
                                          info, depot=self.depot)
        self.depot.a_la_fin = self.selection.depot_termine

    def choisir(self, place: str) -> bool:
        """Toucher la place à l'écran, puis billet imprimé."""
        if not self.selection.selectionner(config.PLACES[place]["numero"]):
            return False
        self.selection.billet_termine(self.selection.transaction_id, True, "")
        return True

    def etat_transaction(self, transaction_id):
        transaction = self.transactions.obtenir_transaction(transaction_id)
        return None if transaction is None else transaction["etat"]

    def afficher(self, place: str):
        info(f"{place} : place {self.stationnement.etats_places[place]}, "
             f"IR {self.stationnement.presence_places[place]} | écran T03 : "
             f"{self.selection.etat} — {self.selection.message}")

    def fermer(self):
        shutil.rmtree(self.dossier, ignore_errors=True)


def masque_de(*places) -> list:
    masque = 0
    for place in places:
        masque |= 1 << config.PLACES[place]["indice_ir"]
    return [masque & 0xFF, masque >> 8]


# ======================================================================
# Essai en simulation
# ======================================================================
def essai_simule():
    titre("T06-02 — IR des places dans la sélection (T03) et le dépôt (T11)", "SIMULATION (aucun matériel)")
    horloge = FausseHorloge()
    banc = Banc(horloge, FauxCan())

    def recevoir(can_id, donnees):
        info(f"bus -> RPi : {trame_hex(can_id, donnees)}")
        banc.ir.traiter_trame(can_id, bytes(donnees))

    def tour(secondes=0.0):
        horloge.avancer(secondes)
        banc.depot.mettre_a_jour()

    try:
        etape("1. État complet du Bas : un véhicule non prévu sur E1.5")
        recevoir(proto.IR_BAS_COMPLET, masque_de("E1.5") + [0, 1])

        etape("2. T03 : E1.5 est libre mais un véhicule y est détecté -> refusée")
        verifier("Sélection de E1.5 refusée", banc.choisir("E1.5"), False)
        banc.afficher("E1.5")
        verifier("E1.5 reste LIBRE", banc.stationnement.etats_places["E1.5"], etats.PLACE_LIBRE)
        banc.selection.terminer()
        banc.choisir("E1.5")
        banc.selection.terminer()
        non_prevus = [a for a in banc.stationnement.anomalies if a["code"] == "VEHICULE_NON_PREVU"]
        verifier("Une seule anomalie VEHICULE_NON_PREVU (2 essais)", len(non_prevus), 1)
        verifier("Anomalie non critique", bool(non_prevus) and non_prevus[0]["critique"], False)

        etape("3. T03 + T11 : E1.3 choisie, billet imprimé -> attente du véhicule")
        verifier("Sélection de E1.3 acceptée", banc.choisir("E1.3"), True)
        transaction_id = banc.selection.transaction_id
        banc.afficher("E1.3")
        verifier("E1.3 RÉSERVÉE", banc.stationnement.etats_places["E1.3"], etats.PLACE_RESERVEE)
        verifier("T11 attend le véhicule", banc.depot.en_attente(transaction_id), True)
        verifier("Transaction encore CREEE (pas de facturation)",
                 banc.etat_transaction(transaction_id), etats_transaction.CREEE)
        verifier("Écran : « déposez le véhicule »", "déposez" in banc.selection.message, True)

        etape("4. 10 s sans véhicule : toujours réservée")
        tour(10)
        verifier("E1.3 toujours RÉSERVÉE", banc.stationnement.etats_places["E1.3"], etats.PLACE_RESERVEE)

        etape("5. L'IR de E1.3 voit le véhicule -> OCCUPÉ, facturation commencée")
        recevoir(proto.IR_BAS_CHANGEMENT, [config.PLACES["E1.3"]["indice_ir"], 1, 1])
        tour()
        banc.afficher("E1.3")
        verifier("E1.3 OCCUPÉE", banc.stationnement.etats_places["E1.3"], etats.PLACE_OCCUPEE)
        verifier("Transaction EN_STATIONNEMENT", banc.etat_transaction(transaction_id),
                 etats_transaction.EN_STATIONNEMENT)
        verifier("T11 n'attend plus", banc.depot.en_attente(transaction_id), False)
        verifier("Écran : « dépôt effectué »", "dépôt effectué" in banc.selection.message, True)
        banc.selection.terminer()

        etape("6. IR non fiable (validité 0) : un IR inconnu ne confirme pas avant le délai")
        recevoir(proto.IR_BAS_COMPLET, [0, 0, 1, 0])
        verifier("E1.3 reste OCCUPÉE (l'IR ne décide pas l'état métier)",
                 banc.stationnement.etats_places["E1.3"], etats.PLACE_OCCUPEE)
        verifier("Sélection de E1.4 acceptée (IR inconnu, pas présent)", banc.choisir("E1.4"), True)
        transaction_id = banc.selection.transaction_id
        tour(config.DELAI_DEPOT_IR_S - 1)
        verifier("E1.4 encore RÉSERVÉE juste avant le délai",
                 banc.stationnement.etats_places["E1.4"], etats.PLACE_RESERVEE)
        verifier("Transaction encore CREEE juste avant le délai",
                 banc.etat_transaction(transaction_id), etats_transaction.CREEE)

        etape(f"7. Délai de {config.DELAI_DEPOT_IR_S:.0f} s dépassé, IR inconnu : dépôt confirmé sans détection")
        tour(2)
        banc.afficher("E1.4")
        verifier("E1.4 OCCUPÉE (véhicule gardé)", banc.stationnement.etats_places["E1.4"], etats.PLACE_OCCUPEE)
        verifier("Transaction EN_STATIONNEMENT", banc.etat_transaction(transaction_id),
                 etats_transaction.EN_STATIONNEMENT)
        verifier("Écran : « dépôt effectué »", "dépôt effectué" in banc.selection.message, True)
        sans_detection = [a for a in banc.stationnement.anomalies
                          if a["code"] == "DEPOT_SANS_DETECTION" and a["place"] == "E1.4"]
        verifier("Anomalie DEPOT_SANS_DETECTION", len(sans_detection), 1)
        verifier("Anomalie non critique", bool(sans_detection) and sans_detection[0]["critique"], False)
        banc.selection.terminer()

        etape(f"7b. IR fiable, place vide pendant {config.DELAI_DEPOT_IR_S:.0f} s : dépôt annulé")
        recevoir(proto.IR_BAS_COMPLET, masque_de("E1.3", "E1.4") + [2, 1])
        verifier("Sélection de E1.6 acceptée (IR « absent »)", banc.choisir("E1.6"), True)
        transaction_id = banc.selection.transaction_id
        tour(config.DELAI_DEPOT_IR_S + 1)
        banc.afficher("E1.6")
        verifier("E1.6 remise LIBRE", banc.stationnement.etats_places["E1.6"], etats.PLACE_LIBRE)
        verifier("Transaction ANNULEE", banc.etat_transaction(transaction_id), etats_transaction.ANNULEE)
        verifier("Écran : sélection en échec", banc.selection.etat, selection_etats.ECHEC)
        verifier("Anomalie DEPOT_NON_DETECTE",
                 any(a["code"] == "DEPOT_NON_DETECTE" and a["place"] == "E1.6"
                     for a in banc.stationnement.anomalies), True)
        banc.selection.terminer()

        etape("8. Redémarrage du RPi pendant une attente : l'attente reprend")
        recevoir(proto.IR_BAS_COMPLET, masque_de("E1.3", "E1.4") + [3, 1])
        banc.choisir("E2.2")
        transaction_id = banc.selection.transaction_id
        depot_apres = GestionDepot(banc.stationnement, banc.transactions, horloge, info)
        banc.stationnement.reconstruire_places(banc.transactions.obtenir_transactions())
        depot_apres.reprendre(banc.transactions.obtenir_transactions())
        verifier("Attente reprise pour E2.2", depot_apres.en_attente(transaction_id), True)
        recevoir(proto.IR_BAS_CHANGEMENT, [config.PLACES["E2.2"]["indice_ir"], 1, 2])
        depot_apres.mettre_a_jour()
        verifier("E2.2 OCCUPÉE après la reprise", banc.stationnement.etats_places["E2.2"], etats.PLACE_OCCUPEE)
        banc.selection.terminer()

        etape("9. DEPOT_ATTEND_IR = False : dépôt confirmé dès le billet (sans IR)")
        config.DEPOT_ATTEND_IR = False
        try:
            banc.choisir("E2.5")
            verifier("E2.5 OCCUPÉE tout de suite", banc.stationnement.etats_places["E2.5"], etats.PLACE_OCCUPEE)
        finally:
            config.DEPOT_ATTEND_IR = True
    finally:
        banc.fermer()


# ======================================================================
# Essai avec le vrai STM32 Bas
# ======================================================================
def essai_reel():
    titre("T06-02 — IR des places dans la sélection (T03) et le dépôt (T11)",
          "MATÉRIEL RÉEL (can0 + STM32 Bas, imprimante simulée)")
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
                if message.arbitration_id in (proto.IR_BAS_CHANGEMENT, proto.IR_BAS_COMPLET):
                    info(f"bus -> RPi : {trame_hex(message.arbitration_id, message.data)}")
                banc.ir.traiter_trame_can(message)
            banc.ir.mettre_a_jour()
            banc.depot.mettre_a_jour()
            if jusqua is not None and jusqua():
                return True
        return False

    try:
        etape("1. État complet du STM32 Bas")
        ecouter(3, jusqua=lambda: banc.ir._suivi["BAS"]["vu"] is not None)
        banc.ir.demander_synchronisation(0x01)
        if not ecouter(3, jusqua=lambda: None not in banc.ir.places):
            arreter_test("aucun état complet valide du STM32 Bas en 6 s")
        verifier("État complet reçu", None not in banc.ir.places, True)

        consigne(f"Laissez la place {PLACE_ESSAI} VIDE (3 s)")
        ecouter(3)
        verifier(f"{PLACE_ESSAI} vide au départ", banc.stationnement.presence_places[PLACE_ESSAI], False)

        etape(f"2. {PLACE_ESSAI} choisie, billet « imprimé » : attente du véhicule")
        verifier("Sélection acceptée", banc.choisir(PLACE_ESSAI), True)
        transaction_id = banc.selection.transaction_id
        banc.afficher(PLACE_ESSAI)

        etape("3. Dépôt")
        consigne(f"Mettez la main (ou une voiture) sur {PLACE_ESSAI}, dans les 30 s")
        ecouter(30, jusqua=lambda: not banc.depot.en_attente(transaction_id))
        banc.afficher(PLACE_ESSAI)
        verifier(f"{PLACE_ESSAI} OCCUPÉE", banc.stationnement.etats_places[PLACE_ESSAI], etats.PLACE_OCCUPEE)
        verifier("Transaction EN_STATIONNEMENT", banc.etat_transaction(transaction_id),
                 etats_transaction.EN_STATIONNEMENT)
    finally:
        banc.fermer()
        can_bus.disconnect()


if MATERIEL_REEL:
    essai_reel()
else:
    essai_simule()

terminer()
