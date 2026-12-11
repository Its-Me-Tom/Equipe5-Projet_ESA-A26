"""T05 (côté RPi) — impression du billet de stationnement.

Même logique que la page de test CAN (views/page_can_test.py) : envoie
IMPRESSION_CMD (numéro de transaction + place) et IMPRESSION_DATE (date du
RPi) avec la MÊME séquence, puis compte les accusés IMPRESSION_ETAT de cette
séquence. Deux accusés (« validée », puis « envoyée sur UART ») = billet
imprimé. Un accusé « erreur » (résultat 0) = échec tout de suite, avec le
code d'erreur de la Borne (t05_impression.h du STM32 Borne).
Sans les deux accusés dans le délai : un renvoi, puis échec.
Ne bloque jamais : la machine à états avance dans mettre_a_jour().

    imprimer(numero, place_numero)   démarre l'impression (False si occupée)
    traiter_reponse_can(message)     à appeler pour chaque trame CAN reçue
    mettre_a_jour()                  à appeler à chaque tour de boucle

Le résultat est donné par la fonction `a_la_fin(numero, reussi, message)`.
"""

from datetime import datetime

import config
from hardware import protocole_can as proto
from horloge import Horloge

ACCUSES_ATTENDUS = 2    # « validée » puis « envoyée sur UART »

# IMPRESSION_ETAT, DB2 : code d'erreur de la Borne (t05_impression.h)
ERREURS_BORNE = {
    0x01: "type de billet inconnu",
    0x02: "numéro invalide",
    0x03: "place invalide",
    0x04: "date invalide",
    0x05: "date manquante",
    0x06: "commande manquante",
    0x07: "trame trop courte",
    0x08: "envoi à l'imprimante raté",
    0x09: "imprimante occupée",
}

INACTIF = "INACTIF"
EN_COURS = "EN_COURS"


class GestionImpression:
    def __init__(self, can, horloge: Horloge | None = None, journal=None, a_la_fin=None):
        self.can = can                      # CanManager
        self.horloge = horloge or Horloge()
        self.journal = journal or (lambda texte: None)
        self.a_la_fin = a_la_fin or (lambda numero, reussi, message: None)

        self.etat = INACTIF
        self.derniere_erreur = ""

        self._numero = None
        self._place = None
        self._sequence = None
        self._accuses = 0
        self._essais = 0
        self._echeance = 0.0

    def imprimer(self, numero: int, place_numero: int) -> bool:
        """Démarre l'impression du billet. False si une impression est en cours."""
        if self.etat != INACTIF:
            self.derniere_erreur = "IMPRIMANTE_OCCUPEE"
            return False

        self.etat = EN_COURS
        self._numero = numero
        self._place = place_numero
        self._essais = 0
        self._envoyer()
        return True

    def _envoyer(self):
        self._essais += 1
        self._accuses = 0
        self._sequence = self.can.next_sequence()
        date = datetime.fromtimestamp(self.horloge.maintenant())

        ok_cmd = self.can.send(proto.IMPRESSION_CMD, [
            self._sequence, proto.IMPRESSION_TYPE_BILLET,
            *self._numero.to_bytes(4, "little"), self._place, 0,
        ])
        ok_date = self.can.send(proto.IMPRESSION_DATE, [
            self._sequence, date.year - 2000, date.month, date.day,
            date.hour, date.minute, date.second,
        ])
        self._echeance = self.horloge.monotone() + config.DELAI_IMPRESSION_S

        if not (ok_cmd and ok_date):
            self.journal(f"T05 : envoi CAN impossible ({self.can.last_error})")

    def traiter_reponse_can(self, message) -> None:
        if self.etat != EN_COURS or message.arbitration_id != proto.IMPRESSION_ETAT:
            return

        donnees = message.data
        if not donnees or donnees[0] != self._sequence:
            return

        if len(donnees) >= 3 and donnees[1] == proto.IMPRESSION_RESULTAT_ERREUR:
            code = donnees[2]
            raison = ERREURS_BORNE.get(code, "erreur inconnue")
            self._terminer(False, f"Impression refusée par la Borne : {raison} (code {code})")
            return

        self._accuses += 1
        if self._accuses >= ACCUSES_ATTENDUS:
            self._terminer(True, "Billet imprimé")

    def mettre_a_jour(self) -> None:
        if self.etat != EN_COURS or self.horloge.monotone() < self._echeance:
            return

        if self._essais < config.ESSAIS_IMPRESSION:
            self.journal("T05 : pas de réponse de la Borne, nouvel essai")
            self._envoyer()
        else:
            self._terminer(False, f"Impression échouée : {self._accuses}/{ACCUSES_ATTENDUS} accusé(s) de la Borne")

    def _terminer(self, reussi: bool, message: str):
        numero = self._numero
        self.etat = INACTIF
        self._numero = None
        self.derniere_erreur = "" if reussi else message
        self.journal(f"T05 : billet {numero:06d} — {message}")
        self.a_la_fin(numero, reussi, message)
