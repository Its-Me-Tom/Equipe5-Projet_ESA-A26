"""Branche le service du Raspberry Pi (T02, T04, T07, T12, T13) sur l'écran
officiel de David (InterfacePrincipale, PageParking et PageRetrait de
T01/T03).

Créé dans main.py, après les pages de David :

    controleur = ControleurEcran(interface, page_parking, page_retrait)
    app.aboutToQuit.connect(controleur.shutdown)

Il ne modifie pas le code de David : il utilise seulement les fonctions
que son écran offre (enregistrer_page, afficher_page, definir_etats,
definir_transaction_active, signal retrait_demande).

Pages de mes tâches ajoutées à son écran :

    "t04_tarification"  coût affiché avant la confirmation
    "t04_paiement"      montant figé, délai et résultat du paiement RFID
    "t12_suivi"         retrait en cours, refus ou fin
    "t03_billet"        impression du billet (CAN), dépôt effectué ou refus

Données données à l'écran :
    - états des 14 places          -> page_parking.definir_etats()
    - transaction en cours ou non   -> interface.definir_transaction_active()

Le voyant CAN de l'accueil reste géré par le ServiceCan de David.
"""

import signal

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox, QStackedWidget

import config
from controllers.service_rpi import ServiceRPi
from controllers.service_worker import ServiceWorker
from models import stationnement
from models import t03_selection_emplacement as selection_etats
from models import t12_gestion_retrait as etats
# Code de David : seulement lu (constantes des états de PageParking)
from views.page_can_test import PageCan
from views.pages_annexes import PageMoteur
from views.page_parking import LIBRE, MAINTENANCE, OCCUPE, RESERVE
from views.t03_page_billet import PageBillet
from views.t04_pages_paiement_completes import PagePaiement, PageTarification
from views.t12_pages_retrait import PageSuiviRetrait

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
    """Relie l'écran officiel au service, sans modifier le code de l'écran."""

    def __init__(self, interface, page_parking, page_retrait):
        self.interface = interface
        self.page_parking = page_parking
        self.service = None
        self.worker = None
        self.page_affichee = "accueil"    # page que l'écran devrait montrer

        self._etat_precedent = etats.INACTIF
        self._selection_precedente = selection_etats.INACTIF
        self._numero_envoye = False      # attend la réponse à un numéro saisi
        self._places_affichees = None

        self._ajouter_pages()

        # Toucher un emplacement : réservation + billet (CAN) + dépôt, sans paiement
        page_parking.emplacement_choisi.connect(self.selectionner_emplacement)

        self._minuterie_accueil = QTimer()
        self._minuterie_accueil.setSingleShot(True)
        self._minuterie_accueil.timeout.connect(self._retour_accueil)

        # PageRetrait de David émet le code à 6 chiffres saisi (texte)
        page_retrait.retrait_demande.connect(lambda code: self.demander_retrait(int(code)))

        self._surveiller_page_test()
        self._fermer_sur_ctrl_c()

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
        self.page_tarification = PageTarification()
        self.page_paiement = PagePaiement()
        self.page_suivi = PageSuiviRetrait()
        self.page_billet = PageBillet()

        self.interface.enregistrer_page("t04_tarification", self.page_tarification)
        self.interface.enregistrer_page("t04_paiement", self.page_paiement)
        self.interface.enregistrer_page("t12_suivi", self.page_suivi)
        self.interface.enregistrer_page("t03_billet", self.page_billet)

        self.page_tarification.confirmer_clique.connect(self.confirmer_retrait)
        self.page_tarification.annuler_clique.connect(self.annuler_retrait)
        self.page_paiement.annuler_clique.connect(self.annuler_retrait)
        self.page_suivi.accueil_clique.connect(self._retour_accueil)
        self.page_suivi.reessayer_clique.connect(self._ouvrir_saisie)
        self.page_billet.bouton_clique.connect(self._fin_billet)

    def _fermer_sur_ctrl_c(self):
        """Ctrl+C dans le terminal ferme l'application proprement.

        Sans ça, Qt garde la main et Python lève KeyboardInterrupt au milieu
        d'un événement (« Aborted »), sans arrêter le thread du service.
        quit() déclenche aboutToQuit : shutdown() et l'arrêt du ServiceCan.
        La minuterie rend la main à Python 5 fois par seconde pour qu'il
        voie le signal.
        """
        try:
            signal.signal(signal.SIGINT, lambda *_: QApplication.quit())
        except ValueError:          # pas dans le thread principal (tests)
            return

        self._minuterie_signaux = QTimer()
        self._minuterie_signaux.timeout.connect(lambda: None)
        self._minuterie_signaux.start(200)

    def shutdown(self):
        """Arrête le thread du service avant de fermer l'application."""
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(3000)

    def _surveiller_page_test(self):
        """Suit les changements de page de l'écran de David.

        Quand on quitte une de ses pages de test (← Retour, accueil ou veille) :
          - page de test CAN : elle a pu changer les DEL et l'éclairage,
            T07 renvoie toutes ses consignes;
          - page « Test moteur (P5) » : elle a bougé le servomoteur puis l'a
            mis à 0 %, la barrière renvoie sa position (fermée ou ouverte).
        """
        self._pile = self.interface.centralWidget()
        if not isinstance(self._pile, QStackedWidget):
            return

        self._page_precedente = self._pile.currentWidget()
        self._pile.currentChanged.connect(self._page_changee)

    def _page_changee(self, index: int):
        page = self._pile.widget(index)
        precedente = self._page_precedente
        self._page_precedente = page

        if self.service is None:
            return

        if isinstance(precedente, PageCan) and not isinstance(page, PageCan):
            self.service.demander(self.service.restaurer_eclairage)

        if isinstance(precedente, PageMoteur) and not isinstance(page, PageMoteur):
            self.service.demander(self.service.restaurer_barriere)

    # ------------------------------------------------------------------
    # Actions de l'utilisateur : déposées dans le thread du service
    # ------------------------------------------------------------------

    def _afficher(self, nom_page: str):
        """Change la page de l'écran de David."""
        self.page_affichee = nom_page
        self.interface.afficher_page(nom_page)

    def _ouvrir_saisie(self):
        self._minuterie_accueil.stop()
        self._afficher("retrait")        # saisie du code de David

    def _retour_accueil(self):
        self._minuterie_accueil.stop()
        self._afficher("accueil")

    def selectionner_emplacement(self, numero: int):
        if self.service is not None:
            self.service.demander(self.service.selectionner_emplacement, numero)

    def _fin_billet(self):
        """Bouton de la page du billet : retour au repos, puis à l'accueil ou au choix."""
        refus = self._selection_precedente == selection_etats.ECHEC
        if self.service is not None:
            self.service.demander(self.service.terminer_selection)
        self._afficher("reservation" if refus else "accueil")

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
        # Journal du service dans le terminal (IR, billet, dépôt, retrait, défauts)
        for ligne in instantane["journal"]:
            print(ligne, flush=True)

        self._donner_donnees_ecran(instantane)
        self._verifier_reponse_numero(instantane)
        self._suivre_retrait(instantane)
        self._suivre_selection(instantane)

    def _donner_donnees_ecran(self, instantane: dict):
        """Données attendues par les pages de l'écran (seulement si elles changent).

        La page de test de David change l'état des boutons à l'écran seulement
        (ni DEL, ni service) : quand la page des places est affichée et ne
        montre pas les vrais états, ils sont remis.
        """
        presences = instantane.get("presences", {})
        places = {}

        for nom, etat in instantane["places"].items():
            if config.ECRAN_SUIT_IR:          # état matériel prioritaire, comme la DEL
                etat = stationnement.etat_selon_ir(etat, presences.get(nom))
            places[config.PLACES[nom]["numero"]] = ETATS_ECRAN.get(etat, MAINTENANCE)

        ecran_different = self.page_parking.isVisible() and any(
            self.page_parking.etat(numero) != etat for numero, etat in places.items()
        )
        if places != self._places_affichees or ecran_different:
            self._places_affichees = places
            self.page_parking.definir_etats(places)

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
            self._afficher("t12_suivi")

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
            active = etat not in (etats.INACTIF, etats.DEFAUT)
            active = active or self._selection_precedente in (selection_etats.IMPRESSION, selection_etats.DEPOT)
            self.interface.definir_transaction_active(active)

            if etat == etats.DEMANDE:
                self._afficher("t04_tarification")
            elif etat == etats.PAIEMENT:
                self._afficher("t04_paiement")
            elif etat in RETRAIT_EN_COURS or etat == etats.DEFAUT:
                self._afficher("t12_suivi")
            elif etat == etats.INACTIF:
                # Le message de T12 dit déjà ce qui s'est passé (terminé,
                # annulé, délai expiré)
                remerciement = "Merci et bonne route" if precedent in RETRAIT_EN_COURS else ""
                self.page_suivi.afficher(message, remerciement, accueil=True)
                self._afficher("t12_suivi")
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

    def _suivre_selection(self, instantane: dict):
        """Affiche la page du billet selon l'état de T03 (une seule fois par état)."""
        etat = instantane["etat_selection"]
        message = instantane["message_selection"]

        if etat != self._selection_precedente:
            self._selection_precedente = etat
            retrait_actif = self._etat_precedent not in (etats.INACTIF, etats.DEFAUT)
            self.interface.definir_transaction_active(
                retrait_actif or etat in (selection_etats.IMPRESSION, selection_etats.DEPOT)
            )

            if etat != selection_etats.INACTIF:
                self._afficher("t03_billet")

        if etat == selection_etats.IMPRESSION:
            self.page_billet.afficher("Impression du billet", message)
        elif etat == selection_etats.DEPOT:
            self.page_billet.afficher("Billet imprimé", message, "Terminer")
        elif etat == selection_etats.ECHEC:
            self.page_billet.afficher("Réservation impossible", message, "Choisir une autre place")

    def afficher_erreur_service(self, erreur: str):
        QMessageBox.critical(self.interface, "Erreur du service", erreur)
