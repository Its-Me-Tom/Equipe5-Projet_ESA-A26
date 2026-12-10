"""T11 (côté RPi) — dépôt du véhicule : la transaction de dépôt.

Appelée par T03 quand le billet est imprimé. Le dépôt est GRATUIT : aucun
paiement, aucune carte, aucun appel à T02. La facturation (T04) commence
seulement ici, à la confirmation du rangement, et se règle au retrait (T12).

    effectuer_depot(transaction_id, place) -> bool
        1) T04 : CREEE -> EN_STATIONNEMENT (début de la facturation)
        2) modèle partagé : place RESERVE -> OCCUPE (DEL rouge)
        Si T04 refuse, la transaction est annulée et la place remise LIBRE.

Cette version confirme le dépôt dès le billet imprimé. La séquence
mécanique (ascenseur, rotation, bras, attente de l'IR de la place) viendra
s'insérer ICI, avant la confirmation.
"""

from models import stationnement as etats


class GestionDepot:
    def __init__(self, stationnement, transactions, horloge, journal=None):
        self.stationnement = stationnement
        self.transactions = transactions      # GestionTransactions (T04)
        self.horloge = horloge
        self.journal = journal or (lambda texte: None)
        self.derniere_erreur = ""

    def effectuer_depot(self, transaction_id: int, place: str) -> bool:
        """Confirme le dépôt. Retourne False (et libère la place) si T04 refuse."""
        self.derniere_erreur = ""

        if not self.transactions.confirmer_rangement(transaction_id, self.horloge.maintenant()):
            self.derniere_erreur = self.transactions.derniere_erreur
            self.transactions.annuler_transaction(transaction_id)

            if self.stationnement.etats_places.get(place) == etats.PLACE_RESERVEE:
                self.stationnement.etats_places[place] = etats.PLACE_LIBRE

            self.journal(f"T11 : dépôt refusé, transaction {transaction_id:06d} annulée "
                         f"({self.derniere_erreur})")
            return False

        self.stationnement.etats_places[place] = etats.PLACE_OCCUPEE
        self.journal(f"T11 : dépôt effectué, transaction {transaction_id:06d}, place {place} "
                     f"(aucun paiement)")
        return True
