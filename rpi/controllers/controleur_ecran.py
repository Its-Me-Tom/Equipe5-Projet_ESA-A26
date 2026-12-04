"""Branche le service du Raspberry Pi (T02, T04, T07, T12, T13) sur l'écran
officiel (InterfacePrincipale, PageParking et PageRetrait de T01/T03).

Ce fichier ne modifie pas l'écran : il utilise seulement ses méthodes
publiques et ses signaux. Il ajoute les pages de mes tâches :

    "t12_numero"        numéro de transaction (après « Récupérer ma voiture »)
    "t04_tarification"  coût affiché avant la confirmation
    "t04_paiement"      montant figé, délai et résultat du paiement RFID
    "t12_suivi"         retrait en cours, refus ou fin

Et il donne à l'écran les données qu'il attend :
    - états des 14 places          -> page_parking.definir_etats()
    - bus CAN ouvert ou non         -> page_accueil.definir_can_disponible()
    - transaction en cours ou non   -> interface.definir_transaction_active()
"""

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QMessageBox

import config
from controllers.service_rpi import ServiceRPi
from controllers.service_worker import ServiceWorker
from models import stationnement
from models import t12_gestion_retrait as etats
from views.page_parking import LIBRE, MAINTENANCE, OCCUPE, RESERVE
from views.t04_pages_paiement_completes import PagePaiement, PageTarification
from views.t12_pages_retrait import PageNumeroTransaction, PageSuiviRetrait

# État logique d'une place -> état de PageParking. L'écran n'a pas d'état
# « défaut » : la place est montrée en maintenance (non disponible).
ETATS_ECRAN = {
    stationnement.PLACE_LIBRE: LIBRE,
    stationnement.PLACE_RESERVEE: RESERVE,
    stationnement.PLACE_OCCUPEE: OCCUPE,
    stationnement.PLACE_MAINTENANCE: MAINTENANCE,
    stationnement.PLACE_DEFAUT: MAINTENANCE,
}

# États de T12 affichés sur la page de suivi
RETRAIT_EN_COURS = {
    etats.AUTORISE,
    etats.MOUVEMENT,
    etats.ATTENTE_PLACE_LIBRE,
    etats.ATTENTE_ARRIVEE_SORTIE,
    etats.ATTENTE_DEPART,
}

RETOUR_ACCUEIL_MS = 10000    # la page de fin revient seule à l'accueil


class ControleurEcran:
    """Relie l'écran officiel au service, sans modifier l'écran."""

    def __init__(self, interface, page_parking, page_retrait):
        self.interface = interface
        self.page_parking = page_parking
        self.service = None
        self.worker = None

        self._etat_precedent = etats.INACTIF
        self._numero_envoye = False      # attend la réponse à un numéro saisi
        self._places_affichees = None
        self._can_affiche = None

        self._ajouter_pages()

        self._minuterie_accueil = QTimer()
        self._minuterie_accueil.setSingleShot(True)
        self._minuterie_accueil.timeout.connect(self._retour_accueil)

        # « Récupérer ma voiture » (PageRetrait) ouvre la saisie du numéro
        page_retrait.retrait_demande.connect(self._ouvrir_saisie)

        try:
            self.service = ServiceRPi()
        except Exception as erreur:
            # Ex. comptes.csv absent ou transactions.csv illisible
            QMessageBox.critical(interface, "Démarrage impossible", str(erreur))
            return

        self.worker = ServiceWorker(self.service)
        self.worker.instantane_pret.connect(self.afficher_instantane)
        self.worker.service_en_erreur.connect(self.afficher_erreur_service)
        self.worker.start()

    def _ajouter_pages(self):
        self.page_numero = PageNumeroTransaction()
        self.page_tarification = PageTarification()
        self.page_paiement = PagePaiement()
        self.page_suivi = PageSuiviRetrait()

        self.interface.enregistrer_page("t12_numero", self.page_numero)
        self.interface.enregistrer_page("t04_tarification", self.page_tarification)
        self.interface.enregistrer_page("t04_paiement", self.page_paiement)
        self.interface.enregistrer_page("t12_suivi", self.page_suivi)

        self.page_numero.numero_saisi.connect(self.demander_retrait)
        self.page_numero.annuler_clique.connect(self._retour_accueil)
        self.page_tarification.confirmer_clique.connect(self.confirmer_retrait)
        self.page_tarification.annuler_clique.connect(self.annuler_retrait)
        self.page_paiement.annuler_clique.connect(self.annuler_retrait)
        self.page_suivi.accueil_clique.connect(self._retour_accueil)
        self.page_suivi.reessayer_clique.connect(self._ouvrir_saisie)

    def shutdown(self):
        """Arrête le thread du service avant de fermer l'application."""
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(3000)

    # ------------------------------------------------------------------
    # Actions de l'utilisateur : déposées dans le thread du service
    # ------------------------------------------------------------------

    def _ouvrir_saisie(self):
        self._minuterie_accueil.stop()
        self.interface.afficher_page("t12_numero")

    def _retour_accueil(self):
        self._minuterie_accueil.stop()
        self.interface.afficher_accueil()

    def demander_retrait(self, numero: int):
        if self.service is None:
            return
        self._numero_envoye = True
        self.service.demander(self.service.demander_retrait, numero)

    def confirmer_retrait(self):
        if self.service is not None:
            self.service.demander(self.service.retrait.confirmer_retrait_et_figer_montant)

    def annuler_retrait(self):
        if self.service is not None:
            self.service.demander(self.service.retrait.annuler)

    # ------------------------------------------------------------------
    # États envoyés par le thread du service
    # ------------------------------------------------------------------

    def afficher_instantane(self, instantane: dict):
        self._donner_donnees_ecran(instantane)
        self._verifier_reponse_numero(instantane)
        self._suivre_retrait(instantane)

    def _donner_donnees_ecran(self, instantane: dict):
        """Données attendues par les pages de l'écran (seulement si elles changent)."""
        places = {
            config.PLACES[nom]["numero"]: ETATS_ECRAN.get(etat, MAINTENANCE)
            for nom, etat in instantane["places"].items()
        }
        if places != self._places_affichees:
            self._places_affichees = places
            self.page_parking.definir_etats(places)

        can = instantane["can_connecte"]
        if can != self._can_affiche:
            self._can_affiche = can
            self.interface.page_accueil.definir_can_disponible(can)

    def _verifier_reponse_numero(self, instantane: dict):
        """Numéro refusé : T12 reste INACTIF et écrit la raison au journal."""
        if not self._numero_envoye:
            return

        if instantane["etat_retrait"] != etats.INACTIF:
            self._numero_envoye = False     # accepté : _suivre_retrait s'en occupe
            return

        reponses = [ligne for ligne in instantane["journal"] if ligne.startswith("T12 : ")]
        if reponses:
            self._numero_envoye = False
            raison = reponses[-1][len("T12 : "):]
            self.page_suivi.afficher("Retrait impossible", raison, accueil=True, reessayer=True)
            self.interface.afficher_page("t12_suivi")

    def _suivre_retrait(self, instantane: dict):
        """Affiche la page qui correspond à l'état de T12."""
        etat = instantane["etat_retrait"]
        message = instantane["message_retrait"]
        transaction = instantane["transaction"]

        # Changement d'état : on change de page une seule fois
        if etat != self._etat_precedent:
            precedent = self._etat_precedent
            self._etat_precedent = etat

            # Pas de mise en veille pendant un retrait (sauf en défaut)
            self.interface.definir_transaction_active(etat not in (etats.INACTIF, etats.DEFAUT))

            if etat == etats.DEMANDE:
                self.interface.afficher_page("t04_tarification")
            elif etat == etats.PAIEMENT:
                self.interface.afficher_page("t04_paiement")
            elif etat in RETRAIT_EN_COURS or etat == etats.DEFAUT:
                self.interface.afficher_page("t12_suivi")
            elif etat == etats.INACTIF:
                # Le message de T12 dit déjà ce qui s'est passé (terminé,
                # annulé, délai expiré)
                remerciement = "Merci et bonne route" if precedent in RETRAIT_EN_COURS else ""
                self.page_suivi.afficher(message, remerciement, accueil=True)
                self.interface.afficher_page("t12_suivi")
                self._minuterie_accueil.start(RETOUR_ACCUEIL_MS)

        # Mise à jour du contenu de la page affichée
        if etat == etats.DEMANDE and instantane["cout"] is not None and transaction is not None:
            self.page_tarification.afficher_tarification(
                transaction["id"], transaction["place"], instantane["tarif"],
                instantane["cout"]["duree_min"], instantane["cout"]["montant_cents"],
            )

        elif etat == etats.PAIEMENT and transaction is not None:
            self.page_paiement.afficher_paiement(
                transaction["montant_fige"], instantane["secondes_restantes"],
                instantane["delai_paiement"],
            )
            self.page_paiement.afficher_resultat(message)

        elif etat in RETRAIT_EN_COURS:
            self.page_suivi.afficher("Retrait en cours", message)

        elif etat == etats.DEFAUT:
            self.page_suivi.afficher("Borne en défaut", message, accueil=True)

    def afficher_erreur_service(self, erreur: str):
        QMessageBox.critical(self.interface, "Erreur du service", erreur)
