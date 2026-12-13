"""T11 (côté RPi) — dépôt du véhicule : la transaction de dépôt.

Appelée par T03 quand le billet est imprimé. Le dépôt est GRATUIT : aucun
paiement, aucune carte, aucun appel à T02. La facturation (T04) commence
seulement ici, à la confirmation du rangement, et se règle au retrait (T12).

    effectuer_depot(transaction_id, place) -> bool
        Lance le dépôt. False = refusé tout de suite.
        Avec config.DEPOT_ATTEND_IR (par défaut), la place reste RESERVE
        jusqu'à ce que l'IR de la place (T06) voie le véhicule :
            1) T04 : CREEE -> EN_STATIONNEMENT (début de la facturation)
            2) modèle partagé : place RESERVE -> OCCUPE (DEL rouge)
        Après config.DELAI_DEPOT_IR_S :
            IR « absent » -> transaction annulée, place remise LIBRE,
                             anomalie non critique DEPOT_NON_DETECTE;
            IR inconnu    -> dépôt confirmé quand même (un IR inconnu ne rend
                             jamais une place libre), anomalie non critique
                             DEPOT_SANS_DETECTION.
        Si T04 refuse, la transaction est annulée et la place remise LIBRE.

    en_attente(transaction_id) -> bool   le dépôt attend encore le véhicule
    mettre_a_jour()                      à chaque tour de boucle
    reprendre(transactions)              au démarrage : reprend l'attente des
                                         transactions CREEE
    a_la_fin(transaction_id, reussi, message)
                                         appelée quand une attente se termine

Un IR inconnu (STM32 Bas muet, ClickBoard en panne) ne confirme pas le
dépôt tout de suite : le dépôt attend, puis est confirmé à la fin du délai
avec une anomalie. Le véhicule et son billet ne sont donc jamais perdus.
Sans STM32 Bas, config.DEPOT_ATTEND_IR = False évite l'attente.

La séquence mécanique (ascenseur, rotation, bras) viendra s'insérer avant
l'attente de l'IR de la place.
"""

import config
from models import stationnement as etats
from models import t04_gestion_transactions as etats_transaction


class GestionDepot:
    def __init__(self, stationnement, transactions, horloge, journal=None, a_la_fin=None):
        self.stationnement = stationnement
        self.transactions = transactions      # GestionTransactions (T04)
        self.horloge = horloge
        self.journal = journal or (lambda texte: None)
        self.a_la_fin = a_la_fin or (lambda transaction_id, reussi, message: None)
        self.derniere_erreur = ""

        self._attentes = {}                   # transaction_id -> {"place", "echeance"}

    def effectuer_depot(self, transaction_id: int, place: str) -> bool:
        """Lance le dépôt. Retourne False (et libère la place) s'il est refusé."""
        self.derniere_erreur = ""

        if not config.DEPOT_ATTEND_IR:
            return self._confirmer(transaction_id, place)

        self._attendre(transaction_id, place)
        self.journal(f"T11 : transaction {transaction_id:06d}, attente du véhicule sur {place} "
                     f"(IR, {config.DELAI_DEPOT_IR_S:.0f} s au plus)")
        return True

    def en_attente(self, transaction_id: int) -> bool:
        return transaction_id in self._attentes

    def attente_en_cours(self) -> bool:
        """Au moins un dépôt attend son véhicule (la barrière d'entrée est ouverte)."""
        return bool(self._attentes)

    def reprendre(self, transactions: list) -> None:
        """Au démarrage : les transactions CREEE attendent de nouveau leur véhicule."""
        if not config.DEPOT_ATTEND_IR:
            return

        for transaction in transactions:
            if transaction["etat"] == etats_transaction.CREEE:
                self._attendre(transaction["id"], transaction["place"])
                self.journal(f"T11 : reprise, transaction {transaction['id']:06d}, "
                             f"attente du véhicule sur {transaction['place']}")

    def mettre_a_jour(self) -> None:
        """Confirme un dépôt dès que l'IR voit le véhicule, ou l'annule à la fin du délai."""
        maintenant = self.horloge.monotone()

        for transaction_id, attente in list(self._attentes.items()):
            place = attente["place"]

            # Réservation annulée ailleurs (ex. réinitialisation) : plus rien à attendre
            if self.stationnement.etats_places.get(place) != etats.PLACE_RESERVEE:
                del self._attentes[transaction_id]
                continue

            if self.stationnement.presence_places.get(place) is True:
                del self._attentes[transaction_id]
                reussi = self._confirmer(transaction_id, place)
                self.a_la_fin(transaction_id, reussi, self.derniere_erreur)

            elif maintenant >= attente["echeance"]:
                del self._attentes[transaction_id]

                if self.stationnement.presence_places.get(place) is None:
                    # IR inconnu : on ne peut pas dire que la place est vide.
                    # Le véhicule est gardé (dépôt confirmé) et on le signale.
                    message = f"IR de la place {place} inconnu : dépôt confirmé sans détection"
                    self.stationnement.ajouter_anomalie("T11", "DEPOT_SANS_DETECTION", message,
                                                        place=place, critique=False)
                    self.journal(f"T11 : {message}")
                    reussi = self._confirmer(transaction_id, place)
                    self.a_la_fin(transaction_id, reussi, self.derniere_erreur)
                    continue

                message = f"Véhicule non détecté sur la place {place}"
                self._annuler(transaction_id, place)
                self.stationnement.ajouter_anomalie("T11", "DEPOT_NON_DETECTE", message,
                                                    place=place, critique=False)
                self.journal(f"T11 : dépôt annulé, transaction {transaction_id:06d} ({message})")
                self.a_la_fin(transaction_id, False, message)

    # ------------------------------------------------------------------

    def _attendre(self, transaction_id: int, place: str) -> None:
        self._attentes[transaction_id] = {
            "place": place,
            "echeance": self.horloge.monotone() + config.DELAI_DEPOT_IR_S,
        }

    def _confirmer(self, transaction_id: int, place: str) -> bool:
        """Confirme le rangement (T04) et passe la place à OCCUPE."""
        if not self.transactions.confirmer_rangement(transaction_id, self.horloge.maintenant()):
            self.derniere_erreur = self.transactions.derniere_erreur
            self._annuler(transaction_id, place)
            self.journal(f"T11 : dépôt refusé, transaction {transaction_id:06d} annulée "
                         f"({self.derniere_erreur})")
            return False

        self.stationnement.etats_places[place] = etats.PLACE_OCCUPEE
        self.journal(f"T11 : dépôt effectué, transaction {transaction_id:06d}, place {place} "
                     f"(aucun paiement)")
        return True

    def _annuler(self, transaction_id: int, place: str) -> None:
        self.transactions.annuler_transaction(transaction_id)

        if self.stationnement.etats_places.get(place) == etats.PLACE_RESERVEE:
            self.stationnement.etats_places[place] = etats.PLACE_LIBRE
