"""T03 (côté RPi) — sélection d'un emplacement de parking.

Quand l'utilisateur touche un emplacement :
    1. T04 crée la transaction  -> son numéro (6 chiffres) est le numéro du billet;
    2. le modèle partagé note la place : LIBRE -> RESERVE (DEL bleue, écran « Réservé »);
    3. T05 imprime le billet (numéro, place, date);
    4. billet imprimé -> la séquence de dépôt est lancée (point d'appel plus bas);
       billet refusé  -> transaction annulée et place remise LIBRE.

Une place LIBRE où l'IR (T06) voit déjà un véhicule est refusée, avec une
anomalie non critique pour T13 (une seule par place), seulement si
config.SELECTION_VERIFIE_IR est à True.

États de la sélection (pour l'écran) : INACTIF, IMPRESSION, DEPOT, ECHEC.
"""

import config
from models import stationnement as etats
from models.erreurs import ErreurEsa

INACTIF = "INACTIF"
IMPRESSION = "IMPRESSION"    # billet en cours d'impression
DEPOT = "DEPOT"              # billet imprimé, séquence de dépôt lancée
ECHEC = "ECHEC"              # sélection refusée ou impression échouée


class GestionSelection:
    def __init__(self, stationnement, transactions, impression, journal=None, depot=None):
        self.stationnement = stationnement
        self.transactions = transactions      # GestionTransactions (T04)
        self.impression = impression          # GestionImpression (T05)
        self.depot = depot                    # GestionDepot (T11), dépôt sans paiement
        self.journal = journal or (lambda texte: None)

        self.etat = INACTIF
        self.message = ""
        self.transaction_id = None
        self.place = None                     # ex. "E1.3"

        # numéro d'emplacement 1..14 -> nom de place
        self._noms = {p["numero"]: nom for nom, p in config.PLACES.items()}

    def selectionner(self, numero_emplacement: int) -> bool:
        """Traite le toucher d'un emplacement. Retourne True si le billet est lancé."""
        if self.etat in (IMPRESSION, DEPOT):
            # Ne touche pas à l'état : la sélection en cours continue
            self.journal("T03 : sélection ignorée (une sélection est déjà en cours)")
            return False

        place = self._noms.get(numero_emplacement)
        if place is None:
            return self._refuser(f"Emplacement {numero_emplacement} invalide")

        if not self.stationnement.nouvelles_transactions_permises():
            return self._refuser("Borne hors service : nouveau dépôt impossible")

        if self.stationnement.etats_places.get(place) != etats.PLACE_LIBRE:
            return self._refuser(f"La place {numero_emplacement} n'est pas libre")

        if config.SELECTION_VERIFIE_IR and self.stationnement.presence_places.get(place) is True:
            self._signaler_vehicule_non_prevu(place)
            return self._refuser(f"Un véhicule est déjà détecté sur la place {numero_emplacement}")

        # 1) Numéro de transaction (T04)
        try:
            transaction_id = self.transactions.creer_transaction(place)
        except ErreurEsa as erreur:
            return self._refuser(f"Transaction impossible : {erreur}")

        # 2) État de la place (modèle partagé de Thomas)
        self.stationnement.etats_places[place] = etats.PLACE_RESERVEE

        self.transaction_id = transaction_id
        self.place = place

        # 3) Impression du billet (T05)
        if not self.impression.imprimer(transaction_id, numero_emplacement):
            self._annuler(transaction_id, place)
            return self._refuser("Imprimante occupée")

        self.etat = IMPRESSION
        self.message = f"Impression du billet {transaction_id:06d} (place {numero_emplacement})"
        self.journal(f"T03 : place {place} réservée, transaction {transaction_id:06d}")
        return True

    def billet_termine(self, transaction_id: int, reussi: bool, message: str):
        """Appelée par T05 à la fin de l'impression."""
        if transaction_id != self.transaction_id:
            return

        if not reussi:
            self._annuler(transaction_id, self.place)
            self.etat = ECHEC
            self.message = message
            return

        self.etat = DEPOT
        self.message = f"Billet {transaction_id:06d} imprimé : dépôt du véhicule"
        self.lancer_sequence_depot(transaction_id, self.place)

    def lancer_sequence_depot(self, transaction_id: int, place: str):
        """Billet imprimé : T11 effectue la transaction de dépôt (aucun paiement).

        T11 confirme le rangement (début de la facturation, T04) et passe la
        place à OCCUPE. Sans T11 branché, le dépôt reste à faire (journal seulement).
        """
        if self.depot is None:
            self.journal(f"T03 : séquence de dépôt à lancer (transaction {transaction_id:06d}, place {place})")
            return

        if not self.depot.effectuer_depot(transaction_id, place):
            self.etat = ECHEC
            self.message = f"Dépôt impossible : {self.depot.derniere_erreur}"
        elif self.depot.en_attente(transaction_id):
            self.message = f"Billet {transaction_id:06d} imprimé : déposez le véhicule à la place {place}"
        else:
            self.message = f"Billet {transaction_id:06d} imprimé : dépôt effectué à la place {place}"

    def depot_termine(self, transaction_id: int, reussi: bool, message: str):
        """Appelée par T11 quand un dépôt qui attendait l'IR se termine."""
        if transaction_id != self.transaction_id:
            return

        if reussi:
            self.message = f"Billet {transaction_id:06d} : dépôt effectué à la place {self.place}"
        else:
            self.etat = ECHEC
            self.message = f"Dépôt impossible : {message}"

    def terminer(self):
        """L'écran a fini d'afficher le résultat : retour à l'état de repos."""
        if self.etat in (DEPOT, ECHEC):
            self.etat = INACTIF
            self.message = ""
            self.transaction_id = None
            self.place = None

    # ------------------------------------------------------------------

    def _annuler(self, transaction_id: int, place: str):
        self.transactions.annuler_transaction(transaction_id)
        if self.stationnement.etats_places.get(place) == etats.PLACE_RESERVEE:
            self.stationnement.etats_places[place] = etats.PLACE_LIBRE

    def _signaler_vehicule_non_prevu(self, place: str):
        deja = any(anomalie["code"] == "VEHICULE_NON_PREVU" and anomalie["place"] == place
                   for anomalie in self.stationnement.anomalies)
        if not deja:
            self.stationnement.ajouter_anomalie(
                "T03", "VEHICULE_NON_PREVU", f"Véhicule détecté sur la place libre {place}",
                place=place, critique=False,
            )

    def _refuser(self, message: str) -> bool:
        self.etat = ECHEC
        self.message = message
        self.journal(f"T03 : {message}")
        return False
