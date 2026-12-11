"""T11 — Gestion du dépôt du véhicule (Raspberry Pi).

Machine à états non bloquante. Elle orchestre les mouvements du STM32 Haut,
attend la confirmation IR du STM32 Bas, confirme le rangement dans T04
(début de facturation), puis ramène la mécanique au niveau 0 / angle 0.

Compatibilité projet : T03 appelle effectuer_depot(transaction_id, place).
L'API demarrer(transaction_id, niveau, position) du contrat ESA v1.3 est
également exposée.
"""
import config
from hardware import protocole_can as proto
from models import stationnement as etats
from models import t04_gestion_transactions as etats_transaction

INACTIF = "INACTIF"
MOUVEMENT = "MOUVEMENT"
ATTENTE_IR = "ATTENTE_IR"
RETOUR = "RETOUR"
TERMINE = "TERMINE"
DEFAUT = "DEFAUT"


class GestionDepot:
    def __init__(self, stationnement, transactions, horloge, journal=None,
                 a_la_fin=None, can=None):
        self.stationnement = stationnement
        self.transactions = transactions
        self.horloge = horloge
        self.journal = journal or (lambda texte: None)
        self.a_la_fin = a_la_fin or (lambda transaction_id, reussi, message: None)
        self.can = can
        self.etat = INACTIF
        self.transaction_id = None
        self.place = None
        self.niveau = None
        self.position = None
        self.derniere_erreur = ""
        self.message = ""
        self.depot_confirme = False
        self._etape = 0
        self._commande = None
        self._echeance_ir = None
        self._attentes = {}  # conservation de l'ancienne reprise des transactions CREEE

    def demarrer(self, transaction_id: int, niveau: int, position: int) -> bool:
        """Démarre un dépôt pour un niveau 1/2 et une position angulaire 1..7."""
        if niveau not in (1, 2) or position not in range(1, 8):
            return self._refuser("NIVEAU_OU_POSITION_INVALIDE")
        place = f"E{niveau}.{position}"
        return self.effectuer_depot(transaction_id, place)

    def effectuer_depot(self, transaction_id: int, place: str) -> bool:
        """Point d'entrée utilisé par T03 après l'impression du billet."""
        self.derniere_erreur = ""
        if self.etat not in (INACTIF, TERMINE):
            return self._refuser("Une opération mécanique est déjà en cours")
        if place not in config.PLACES:
            return self._refuser("Place invalide")
        transaction = self.transactions.obtenir_transaction(transaction_id)
        if transaction is None or transaction.get("place") != place:
            return self._refuser("Transaction inexistante ou associée à une autre place")
        if transaction.get("etat") != etats_transaction.CREEE:
            return self._refuser("La transaction n'est pas à l'état CREEE")
        if self.stationnement.etat_service == etats.ARRET_VERROUILLE:
            return self._refuser("Borne en arrêt verrouillé")
        if self.stationnement.mecanique_occupee:
            return self._refuser("Mécanique déjà occupée")
        if self.stationnement.etats_places.get(place) != etats.PLACE_RESERVEE:
            return self._refuser("La place n'est pas réservée")
        if self.stationnement.presence_places.get(place) is True:
            return self._refuser("Un véhicule est déjà détecté sur la place")
        if self.can is None and config.MOTEURS_BRANCHES:
            return self._refuser("Gestionnaire CAN indisponible")

        self.transaction_id = transaction_id
        self.place = place
        self.niveau = config.PLACES[place]["niveau"]
        self.position = config.PLACES[place]["angle"]
        self.etat = MOUVEMENT
        self.stationnement.mecanique_occupee = True
        self.depot_confirme = False
        self.message = "Prise du véhicule en cours"
        self._etape = 0
        self._lancer_etape()
        return self.etat != DEFAUT

    def en_attente(self, transaction_id: int) -> bool:
        return (self.transaction_id == transaction_id and
                self.etat in (MOUVEMENT, ATTENTE_IR, RETOUR))

    def obtenir_etat(self) -> str:
        return self.etat

    def traiter_presence_ir(self, place: str, present: bool) -> None:
        """T06 transmet l'état logique validé du détecteur de la place."""