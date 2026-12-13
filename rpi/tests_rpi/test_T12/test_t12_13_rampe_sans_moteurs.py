"""T12-13 — Retrait sans moteurs, avec l'IR de la rampe branché sur le STM32 Bas.

Essai :
    config.MOTEURS_BRANCHES = False, config.IR_RAMPE_PRESENT = True,
    config.CARTE_RAMPE = "BAS" (le banc : la rampe est lue par le Bas).
    - Le retrait démarre seulement si la rampe est libre (IR absent).
    - Le véhicule est enlevé de la place à la main, puis POSÉ sur la rampe à
      la main : l'écran le demande (« Posez le véhicule sur la rampe de
      sortie »), et T12 attend l'IR de la rampe (présent), puis son départ
      (absent) avant de clore la transaction.
    - Si l'IR de la rampe ne confirme pas à temps (DELAI_RAMPE_SANS_MOTEURS_S),
      le retrait se termine quand même avec une anomalie NON critique.
    - Rampe inconnue (Bas muet) : retrait refusé.

Ce que le terminal montre : les trames reçues et envoyées par le RPi, l'état
de T12, son message à l'écran, l'état de la place.

Matériel minimal : aucun (trames IR construites par le test).

Exécution : python3 test_t12_13_rampe_sans_moteurs.py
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
        self.dossier = Path(tempfile.mkdtemp(prefix="esa_t12_13_"))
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
        self._compteur_rampe = 0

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

    def ir_rampe(self, present: bool, complet: bool = False, valide: bool = True):
        """Trame de la rampe, comme l'envoie le STM32 Bas (0x310, ou 0x311 si complet)."""
        if complet:
            can_id, donnees = proto.IR_ENTREE_COMPLET, [1 if present else 0, self._compteur_rampe,
                                                         1 if valide else 0]
        else:
            self._compteur_rampe = (self._compteur_rampe + 1) & 0xFF
            can_id, donnees = proto.IR_ENTREE_CHANGEMENT, [0, 1 if present else 0, self._compteur_rampe]
        info(f"bus -> RPi : {trame_hex(can_id, donnees)}  (IR rampe "
             f"{'présent' if present else 'absent'}{'' if valide else ', non fiable'})")
        self.ir.traiter_trame(can_id, bytes(donnees))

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
    titre("T12-13 — Retrait sans moteurs, IR de la rampe sur le STM32 Bas",
          "SIMULATION (aucun matériel)")
    reglages = (config.MOTEURS_BRANCHES, config.IR_RAMPE_PRESENT, config.CARTE_RAMPE)
    config.MOTEURS_BRANCHES = False
    config.IR_RAMPE_PRESENT = True
    config.CARTE_RAMPE = "BAS"
    duree_etape = config.DUREE_MOUVEMENT_SIMULE_S
    delai = config.DELAI_RAMPE_SANS_MOTEURS_S
    banc = Banc()

    try:
        etape("1. Rampe inconnue (aucune trame du Bas) : retrait refusé")
        transaction_id = banc.deposer("E1.3")
        verifier("Paiement accepté", banc.payer(transaction_id), True)
        verifier("T12 reste AUTORISE", banc.retrait.etat, etats_retrait.AUTORISE)
        verifier("Écran : « Zone de sortie occupée ou inconnue »",
                 banc.retrait.message, "Zone de sortie occupée ou inconnue")

        etape("2. Le Bas annonce la rampe libre (0x311) : le retrait démarre")
        banc.ir_rampe(False, complet=True)
        banc.avancer(config.PERIODE_BOUCLE_S)
        verifier("T12 en MOUVEMENT", banc.retrait.etat, etats_retrait.MOUVEMENT)

        etape("3. Véhicule enlevé de la place à la main")
        banc.avancer_jusqua(etats_retrait.ATTENTE_PLACE_LIBRE, 10 * duree_etape)
        banc.ir_place("E1.3", False)
        banc.avancer(config.PERIODE_BOUCLE_S)

        etape("4. Transport simulé, puis l'écran demande de poser le véhicule sur la rampe")
        banc.avancer_jusqua(etats_retrait.ATTENTE_ARRIVEE_SORTIE, 10 * duree_etape)
        banc.afficher("E1.3")
        verifier("T12 attend l'arrivée sur la rampe", banc.retrait.etat, etats_retrait.ATTENTE_ARRIVEE_SORTIE)
        verifier("Écran : « Posez le véhicule sur la rampe de sortie »",
                 banc.retrait.message, "Posez le véhicule sur la rampe de sortie")
        banc.avancer(delai - 5)
        verifier(f"Toujours en attente avant {delai:.0f} s", banc.retrait.etat,
                 etats_retrait.ATTENTE_ARRIVEE_SORTIE)

        etape("5. Véhicule posé sur la rampe (0x310 présent)")
        banc.ir_rampe(True)
        banc.avancer(config.PERIODE_BOUCLE_S)
        banc.afficher("E1.3")
        verifier("T12 attend le départ", banc.retrait.etat, etats_retrait.ATTENTE_DEPART)
        verifier("Écran : « Retirez votre véhicule devant la barrière »",
                 banc.retrait.message, "Retirez votre véhicule devant la barrière")
        banc.avancer(delai - 5)
        verifier("Pas encore clos tant que le véhicule est sur la rampe", banc.retrait.etat,
                 etats_retrait.ATTENTE_DEPART)

        etape("6. Véhicule enlevé de la rampe (0x310 absent) : retrait terminé")
        banc.ir_rampe(False)
        banc.avancer_jusqua(etats_retrait.INACTIF, 5 * duree_etape)
        banc.afficher("E1.3")
        verifier("T12 INACTIF", banc.retrait.etat, etats_retrait.INACTIF)
        verifier("Transaction TERMINEE", banc.etat_transaction(transaction_id), etats_transaction.TERMINEE)
        verifier("E1.3 LIBRE", banc.stationnement.etats_places["E1.3"], etats.PLACE_LIBRE)
        verifier("Aucune commande moteur", banc.can.commandes_moteurs(), 0)
        verifier("Aucune anomalie", len(banc.stationnement.anomalies), 0)

        etape(f"7. Véhicule jamais posé sur la rampe : anomalie non critique après {delai:.0f} s")
        transaction_id = banc.deposer("E2.2")
        banc.payer(transaction_id)
        banc.avancer_jusqua(etats_retrait.ATTENTE_PLACE_LIBRE, 10 * duree_etape)
        banc.ir_place("E2.2", False)
        banc.avancer_jusqua(etats_retrait.ATTENTE_ARRIVEE_SORTIE, 10 * duree_etape)
        banc.avancer(delai + 0.1)
        banc.afficher("E2.2")
        verifier("T12 pas en DEFAUT", banc.retrait.etat != etats_retrait.DEFAUT, True)
        sortie = [a for a in banc.stationnement.anomalies if a["code"] == "SORTIE_NON_DETECTEE"]
        verifier("Anomalie SORTIE_NON_DETECTEE", len(sortie), 1)
        verifier("Non critique", bool(sortie) and sortie[0]["critique"], False)
        banc.avancer_jusqua(etats_retrait.INACTIF, 5 * duree_etape)
        verifier("Retrait terminé : T12 INACTIF", banc.retrait.etat, etats_retrait.INACTIF)
        verifier("Transaction TERMINEE", banc.etat_transaction(transaction_id), etats_transaction.TERMINEE)

        etape(f"8. Véhicule oublié sur la rampe : anomalie non critique après {delai:.0f} s")
        transaction_id = banc.deposer("E1.6")
        banc.payer(transaction_id)
        banc.avancer_jusqua(etats_retrait.ATTENTE_PLACE_LIBRE, 10 * duree_etape)
        banc.ir_place("E1.6", False)
        banc.avancer_jusqua(etats_retrait.ATTENTE_ARRIVEE_SORTIE, 10 * duree_etape)
        banc.ir_rampe(True)
        banc.avancer(config.PERIODE_BOUCLE_S)
        verifier("T12 attend le départ", banc.retrait.etat, etats_retrait.ATTENTE_DEPART)
        banc.avancer(delai + 0.1)
        depart = [a for a in banc.stationnement.anomalies if a["code"] == "DEPART_NON_CONFIRME"]
        verifier("Anomalie DEPART_NON_CONFIRME", len(depart), 1)
        verifier("Non critique", bool(depart) and depart[0]["critique"], False)
        banc.avancer_jusqua(etats_retrait.INACTIF, 5 * duree_etape)
        verifier("Retrait terminé : T12 INACTIF", banc.retrait.etat, etats_retrait.INACTIF)

        etape("9. Véhicule encore sur la rampe : le retrait suivant est refusé")
        transaction_id = banc.deposer("E2.5")
        banc.payer(transaction_id)
        verifier("T12 reste AUTORISE", banc.retrait.etat, etats_retrait.AUTORISE)
        verifier("Écran : « Zone de sortie occupée ou inconnue »",
                 banc.retrait.message, "Zone de sortie occupée ou inconnue")
        banc.ir_rampe(False)
        banc.avancer(config.PERIODE_BOUCLE_S)
        verifier("Rampe libérée : retrait démarré", banc.retrait.etat, etats_retrait.MOUVEMENT)

        etape("10. Rampe non fiable (0x311 validité 0) : inconnue, jamais « libre »")
        banc.ir_rampe(False, complet=True, valide=False)
        verifier("Rampe inconnue", banc.stationnement.presence_rampe, None)
    finally:
        banc.fermer()
        config.MOTEURS_BRANCHES, config.IR_RAMPE_PRESENT, config.CARTE_RAMPE = reglages


essai_simule()
terminer()
