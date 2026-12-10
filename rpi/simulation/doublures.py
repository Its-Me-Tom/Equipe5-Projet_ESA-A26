"""Doublures des tâches des coéquipiers (PAS mes tâches).

Ces classes remplacent le strict minimum de T03 et T11 (dépôt) pour
pouvoir faire fonctionner T02, T04, T07, T12 et T13 seuls. À l'intégration,
chaque coéquipier remplace la doublure par son vrai module dans
controllers/service_rpi.py. T06 (IR, partie RPi) n'est plus une doublure :
voir models/t06_detection_ir.py.
"""

import config
from models import stationnement as etats


class DepotSimule:
    """Doublure de T03 + T11 : crée une transaction déjà rangée.

    Permet d'avoir un véhicule « stationné » pour tester le retrait.
    """

    def __init__(self, stationnement, transactions, horloge, faux_stm32=None):
        self.stationnement = stationnement
        self.transactions = transactions
        self.horloge = horloge
        self.faux_stm32 = faux_stm32      # pour allumer l'IR simulé de la place

    def deposer(self, place: str, identifiant_rfid: int) -> int | None:
        """Simule un dépôt complet. Retourne le numéro de transaction."""
        if not self.stationnement.nouvelles_transactions_permises():
            return None

        if self.stationnement.etats_places.get(place) != etats.PLACE_LIBRE:
            return None

        # T03 : réservation confirmée -> T04 crée la transaction
        transaction_id = self.transactions.creer_transaction(place, identifiant_rfid)

        # T11 : rangement confirmé par l'IR -> la facturation commence
        self.transactions.confirmer_rangement(transaction_id, self.horloge.maintenant())
        self.stationnement.etats_places[place] = etats.PLACE_OCCUPEE

        if self.faux_stm32 is not None:
            self.faux_stm32.definir_ir_place(config.PLACES[place]["indice_ir"], True)

        return transaction_id
