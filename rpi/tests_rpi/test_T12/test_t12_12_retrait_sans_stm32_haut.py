"""T12-12 — Retrait complet sans STM32 Haut (solutions temporaires du banc).

Essai :
    config.MOTEURS_BRANCHES = False : aucune commande moteur n'est envoyée;
        chaque étape mécanique est faite après DUREE_MOUVEMENT_SIMULE_S.
        Le véhicule est enlevé de la place à la main : l'IR de la place doit
        devenir absent avant DELAI_PLACE_LIBRE_SANS_MOTEURS_S. Sinon (oubli,
        IR inconnu ou coincé), le retrait se termine quand même avec une
        anomalie NON critique : sans moteurs, la borne n'est pas verrouillée.
    config.IR_RAMPE_PRESENT = False : le retrait démarre même si l'IR de la
        rampe est inconnu; l'arrivée devant la barrière est immédiate et le
        départ est supposé après DELAI_DEPART_SANS_RAMPE_S.
    Les deux réglages à True : le comportement normal revient (rampe
    inconnue = retrait refusé, commandes moteurs envoyées sur le CAN).

Ce que le terminal montre : les trames envoyées par le RPi, l'état de T12,
son message à l'écran, l'état de la place et de la transaction (T04).

Matériel minimal : aucun (trames IR construites par le test).

Exécution : python3 test_t12_12_retrait_sans_stm32_haut.py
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
from format_carte import carte_vers_texte
from hardware import protocole_can as proto
from models import stationnement as etats
from models import t04_gestion_transactions as etats_transaction
from models import t12_gestion_retrait as etats_retrait
from models.stationnement import Stationnement
from models.t02_fichier_comptes import FichierComptes
from models.t02_gestion_comptes import GestionComptes
from models.t04_gestion_transactions import GestionTransactions
from models.t06_detection_ir import EtatsIR
from models.t12_gestion_retrait import GestionRetrait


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
COMMANDES_MOTEURS = (proto.ELEVATION_CMD, proto.ROTATION_CMD, proto.BRAS_CMD)
CARTE = 1111111111              # 2500 ¢ au départ


class FausseHorloge:
    """Horloge qu'on avance à la main (maintenant() reste une vraie date)."""

    def __init__(self):
        self.debut = time.time() - 3600
        self.t = 0.0

    def monotone(self) -> float:
        return self.t

    def maintenant(self) -> float:
        return self.debut + self.t

    def avancer(self, secondes: float):
        self.t += secondes


class FauxCan:
    """Bus CAN du RPi : garde les trames envoyées."""

    def __init__(self):
        self.envoyees = []
        self._sequence = 0

    def next_sequence(self) -> int:
        self._sequence = (self._sequence + 1) & 0xFF
        return self._sequence

    def send(self, can_id: int, data: list) -> bool:
        info(f"RPi -> bus : {trame_hex(can_id, data)}")
        self.envoyees.append(can_id)
        return True

    def commandes_moteurs(self) -> int:
        return sum(1 for can_id in self.envoyees if can_id in COMMANDES_MOTEURS)


class Banc:
    """T04 + T06 + T12 assemblés comme dans le service, fichiers temporaires."""

    def __init__(self):
        self.dossier = Path(tempfile.mkdtemp(prefix="esa_t12_"))
        (self.dossier / "comptes.csv").write_text(
            f"rfid,nom,solde\n{carte_vers_texte(CARTE)},Carte A,2500\n", encoding="utf-8")
        (self.dossier / "operations.csv").write_text("operation_id,rfid,type,montant\n", encoding="utf-8")

        self.horloge = FausseHorloge()
        self.can = FauxCan()
        self.stationnement = Stationnement(self.horloge)
        comptes = GestionComptes(FichierComptes(self.dossier / "comptes.csv", self.dossier / "operations.csv"))
        self.transactions = GestionTransactions(comptes, self.dossier / "transactions.csv", self.horloge)
        self.retrait = GestionRetrait(self.can, self.stationnement, self.transactions, self.horloge, info)
        self.ir = EtatsIR(self.can, self.stationnement, self.horloge, journal=info,
                          signaler_presence=self.retrait.traiter_presence_ir)

    def deposer(self, place: str) -> int:
        """Véhicule rangé sur la place (dépôt terminé), IR de la place présent."""
        transaction_id = self.transactions.creer_transaction(place)
        self.transactions.confirmer_rangement(transaction_id, self.horloge.maintenant())
        self.stationnement.etats_places[place] = etats.PLACE_OCCUPEE
        self.ir_place(place, True)
        self.horloge.avancer(600)       # 10 min de stationnement
        return transaction_id

    def ir_place(self, place: str, present: bool):
        indice = config.PLACES[place]["indice_ir"]
        donnees = [indice, 1 if present else 0, len(self.can.envoyees) & 0xFF]
        info(f"bus -> RPi : {trame_hex(proto.IR_BAS_CHANGEMENT, donnees)}  (IR {place} "
             f"{'présent' if present else 'absent'})")
        self.ir.traiter_trame(proto.IR_BAS_CHANGEMENT, bytes(donnees))

    def payer(self, transaction_id: int) -> bool:
        """Numéro saisi, coût confirmé, carte présentée."""
        return (self.retrait.demander_retrait(transaction_id)
                and self.retrait.confirmer_retrait_et_figer_montant()
                and self.retrait.presenter_carte(CARTE))

    def avancer(self, secondes: float):
        """Fait passer le temps par petits pas, comme la boucle du service."""
        fin = self.horloge.t + secondes
        while self.horloge.t < fin:
            self.horloge.avancer(min(config.PERIODE_BOUCLE_S, fin - self.horloge.t))
            self.retrait.mettre_a_jour()

    def avancer_jusqua(self, etat: str, maximum_s: float) -> float:
        """Fait tourner la boucle jusqu'à l'état de T12 voulu. Retourne la durée."""
        debut = self.horloge.t
        while self.retrait.etat != etat and self.horloge.t - debut < maximum_s:
            self.avancer(config.PERIODE_BOUCLE_S)
        info(f"(T12 {self.retrait.etat} après {self.horloge.t - debut:.2f} s)")
        return self.horloge.t - debut

    def afficher(self, place: str):
        info(f"T12 {self.retrait.etat} — « {self.retrait.message} » | place {place} "
             f"{self.stationnement.etats_places[place]}")

    def etat_transaction(self, transaction_id: int):
        return self.transactions.obtenir_transaction(transaction_id)["etat"]

    def fermer(self):
        shutil.rmtree(self.dossier, ignore_errors=True)


# ======================================================================
# Essai en simulation
# ======================================================================
def essai_simule():
    titre("T12-12 — Retrait complet sans STM32 Haut (moteurs et IR de rampe absents)",
          "SIMULATION (aucun matériel)")
    reglages = (config.MOTEURS_BRANCHES, config.IR_RAMPE_PRESENT)
    config.MOTEURS_BRANCHES = False
    config.IR_RAMPE_PRESENT = False
    banc = Banc()
    duree_etape = config.DUREE_MOUVEMENT_SIMULE_S

    try:
        etape("1. Véhicule rangé sur E1.3; IR de la rampe inconnu (pas de STM32 Haut)")
        transaction_id = banc.deposer("E1.3")
        verifier("IR de la rampe inconnu", banc.stationnement.presence_rampe, None)

        etape("2. Paiement : le retrait démarre malgré la rampe inconnue")
        verifier("Retrait payé et démarré", banc.payer(transaction_id), True)
        banc.afficher("E1.3")
        verifier("T12 en MOUVEMENT", banc.retrait.etat, etats_retrait.MOUVEMENT)

        etape("3. Étapes mécaniques faites sans moteurs (aucune commande CAN)")
        duree = banc.avancer_jusqua(etats_retrait.ATTENTE_PLACE_LIBRE, 10 * duree_etape)
        banc.afficher("E1.3")
        verifier("5 étapes d'environ 1 s chacune", 5 * duree_etape <= duree < 6 * duree_etape, True)
        verifier("T12 attend que la place se libère", banc.retrait.etat, etats_retrait.ATTENTE_PLACE_LIBRE)
        verifier("Écran : « Retirez le véhicule de la place E1.3 »",
                 banc.retrait.message, "Retirez le véhicule de la place E1.3")
        verifier("Aucune commande moteur envoyée", banc.can.commandes_moteurs(), 0)

        etape("4. 20 s plus tard, le véhicule est enlevé à la main")
        banc.avancer(20)
        verifier("Toujours en attente (délai de 30 s)", banc.retrait.etat, etats_retrait.ATTENTE_PLACE_LIBRE)
        banc.ir_place("E1.3", False)
        banc.avancer(config.PERIODE_BOUCLE_S)
        verifier("Écran : « Récupération du véhicule en cours »",
                 banc.retrait.message, "Récupération du véhicule en cours")

        etape("5. Transport vers la sortie, puis arrivée devant la barrière sans IR")
        banc.avancer_jusqua(etats_retrait.ATTENTE_DEPART, 10 * duree_etape)
        banc.afficher("E1.3")
        verifier("T12 attend le départ (arrivée supposée)", banc.retrait.etat, etats_retrait.ATTENTE_DEPART)
        verifier("Écran : « Retirez votre véhicule devant la barrière »",
                 banc.retrait.message, "Retirez votre véhicule devant la barrière")

        etape(f"6. Départ supposé après {config.DELAI_DEPART_SANS_RAMPE_S:.0f} s")
        banc.avancer(config.DELAI_DEPART_SANS_RAMPE_S - 1)
        verifier("Encore en attente juste avant le délai", banc.retrait.etat, etats_retrait.ATTENTE_DEPART)
        banc.avancer(1.1)
        banc.afficher("E1.3")
        verifier("Transaction TERMINEE", banc.etat_transaction(transaction_id), etats_transaction.TERMINEE)
        verifier("E1.3 LIBRE", banc.stationnement.etats_places["E1.3"], etats.PLACE_LIBRE)

        etape("7. Retour à la position de départ, puis fin du retrait")
        banc.avancer_jusqua(etats_retrait.INACTIF, 3 * duree_etape)
        banc.afficher("E1.3")
        verifier("T12 INACTIF", banc.retrait.etat, etats_retrait.INACTIF)
        verifier("Mécanique libérée", banc.stationnement.mecanique_occupee, False)
        verifier("Aucune commande moteur pendant tout le retrait", banc.can.commandes_moteurs(), 0)
        verifier("Aucune anomalie", len(banc.stationnement.anomalies), 0)

        etape("8. Véhicule jamais enlevé de la place : retrait terminé avec une anomalie non critique")
        transaction_id = banc.deposer("E2.2")
        banc.payer(transaction_id)
        banc.avancer_jusqua(etats_retrait.ATTENTE_PLACE_LIBRE, 10 * duree_etape)
        banc.avancer(config.DELAI_PLACE_LIBRE_SANS_MOTEURS_S + 0.1)
        banc.afficher("E2.2")
        verifier("T12 pas en DEFAUT (banc sans moteurs)", banc.retrait.etat != etats_retrait.DEFAUT, True)
        non_liberee = [a for a in banc.stationnement.anomalies if a["code"] == "PLACE_NON_LIBEREE"]
        verifier("Anomalie PLACE_NON_LIBEREE", len(non_liberee), 1)
        verifier("Anomalie non critique (borne non verrouillée)",
                 bool(non_liberee) and non_liberee[0]["critique"], False)
        banc.avancer_jusqua(etats_retrait.INACTIF, 20 * duree_etape + config.DELAI_DEPART_SANS_RAMPE_S)
        verifier("Retrait terminé : T12 INACTIF", banc.retrait.etat, etats_retrait.INACTIF)
        verifier("Transaction TERMINEE", banc.etat_transaction(transaction_id), etats_transaction.TERMINEE)
        verifier("E2.2 LIBRE", banc.stationnement.etats_places["E2.2"], etats.PLACE_LIBRE)
    finally:
        banc.fermer()

    etape("9. Matériel branché (réglages à True) : comportement normal")
    config.MOTEURS_BRANCHES = True
    config.IR_RAMPE_PRESENT = True
    banc = Banc()

    try:
        transaction_id = banc.deposer("E1.5")
        verifier("Paiement accepté", banc.payer(transaction_id), True)
        verifier("Rampe inconnue : T12 reste AUTORISE (aucun mouvement)", banc.retrait.etat,
                 etats_retrait.AUTORISE)
        verifier("Écran : « Zone de sortie occupée ou inconnue »",
                 banc.retrait.message, "Zone de sortie occupée ou inconnue")
        banc.retrait.traiter_presence_ir("RAMPE", False)
        banc.retrait.mettre_a_jour()
        banc.afficher("E1.5")
        verifier("Rampe libre : retrait démarré", banc.retrait.etat, etats_retrait.MOUVEMENT)
        verifier("Commande moteur envoyée sur le CAN", banc.can.commandes_moteurs(), 1)
    finally:
        banc.fermer()
        config.MOTEURS_BRANCHES, config.IR_RAMPE_PRESENT = reglages


essai_simule()
terminer()
