"""Service du Raspberry Pi : construit les modules et fait tourner la boucle.

    ServiceRPi.demarrer()        ouvre le CAN, le lecteur RFID et MQTT
    ServiceRPi.executer_tour()   UN tour de boucle, non bloquant
    ServiceRPi.arreter()         ferme tout

executer_tour() est appelée en boucle par le thread ServiceWorker
(interface) ou directement par les tests. Toute la logique roule dans ce
seul thread : pas de verrou à gérer entre les modules.

INTÉGRATION AVEC L'ÉQUIPE : les endroits où brancher les modules des
coéquipiers sont marqués « POINT DE BRANCHEMENT ».
"""

import queue

import config
from format_carte import carte_vers_texte, decrire_carte, texte_vers_carte
from hardware import protocole_can as proto
from hardware.can_manager import CanManager
from hardware.t02_lecteur_rfid import LecteurRFID
from horloge import Horloge
from models import t03_selection_emplacement as etats_selection
from models import t12_gestion_retrait as etats_retrait
from models.barriere import Barriere
from models.erreurs import ErreurFichier
from models.heartbeat_rpi import HeartbeatRPi
from models.stationnement import Stationnement
from models.t02_fichier_comptes import FichierComptes
from models.t02_gestion_comptes import GestionComptes
from models.t03_selection_emplacement import GestionSelection
from models.t04_gestion_transactions import GestionTransactions
from models.t05_impression import GestionImpression
from models.t06_detection_ir import EtatsIR
from models.t07_gestion_eclairage import GestionEclairage
from models.t11_gestion_depot import GestionDepot
from models.t12_gestion_retrait import GestionRetrait
from models.t13_supervision_mqtt import SupervisionMQTT
from network.mqtt_client import MqttClient
from simulation.doublures import DepotSimule

try:
    from simulation.faux_stm32 import FauxStm32
except ImportError:        # fichier absent : seulement utile en simulation CAN
    FauxStm32 = None


class ServiceRPi:
    """Assemble T02, T04, T07, T12 et T13 et les fait fonctionner ensemble.

    Par défaut, chaque matériel suit config.py. Les tests peuvent choisir
    pièce par pièce :
        simuler_rfid, simuler_can, simuler_mqtt : True / False
        fonctions_reelles : fonctions fournies par de vrais STM32 sur le
            vrai bus (ex. {"ir_rampe"}); le faux STM32 simule les autres.
    """

    def __init__(self, horloge=None, dossier_donnees=None, simuler_rfid=None,
                 simuler_can=None, simuler_mqtt=None, fonctions_reelles=None):
        self.horloge = horloge or Horloge()
        self._prochain_essai_can = 0.0
        dossier = dossier_donnees or config.DOSSIER_DONNEES

        self.journal = []                # lignes affichées par l'interface
        self._actions = queue.Queue()    # actions demandées par l'interface

        # --- Matériel ---
        self.can = CanManager(simulate=simuler_can)
        self.lecteur = LecteurRFID(simuler=simuler_rfid, horloge=self.horloge)
        self.mqtt = MqttClient(simulate=simuler_mqtt)

        # Faux STM32 : tout simulé sur le bus virtuel, ou seulement les
        # fonctions manquantes sur le vrai bus.
        self._fonctions_reelles = fonctions_reelles
        self.faux_stm32 = None

        # --- Modèle partagé de l'équipe ---
        self.stationnement = Stationnement(self.horloge)

        # --- T02 : comptes ---
        self.comptes = GestionComptes(
            FichierComptes(dossier / "comptes.csv", dossier / "operations.csv")
        )

        # --- T04 : transactions ---
        self.transactions = GestionTransactions(
            self.comptes, dossier / "transactions.csv", self.horloge
        )

        # --- T05 : impression du billet (commande CAN vers la Borne) ---
        self.impression = GestionImpression(self.can, self.horloge, self.journaliser)

        # --- T11 : dépôt (transaction de dépôt, aucun paiement) ---
        self.gestion_depot = GestionDepot(
            self.stationnement, self.transactions, self.horloge, self.journaliser
        )

        # --- T03 : sélection d'une place -> réservation, billet, dépôt ---
        self.selection = GestionSelection(
            self.stationnement, self.transactions, self.impression,
            self.journaliser, depot=self.gestion_depot,
        )
        self.impression.a_la_fin = self.selection.billet_termine
        self.gestion_depot.a_la_fin = self.selection.depot_termine

        # --- T07 : DEL et éclairage ---
        self.eclairage = GestionEclairage(self.can, self.stationnement, self.horloge, self.journaliser)

        # --- T12 : retrait ---
        self.retrait = GestionRetrait(
            self.can, self.stationnement, self.transactions, self.horloge, self.journaliser
        )

        # --- T13 : supervision ---
        self.supervision = SupervisionMQTT(
            self.mqtt, self.stationnement, self.comptes, self.can,
            self.transactions, self.retrait, self.horloge, self.journaliser,
        )
        self.heartbeat = HeartbeatRPi(self.can, self.stationnement, self.retrait, self.horloge)

        # --- Barrière (servomoteur sur P5 du HAT) : ouverte par T11 (entrée) et T12 (sortie) ---
        self.barriere = Barriere(self.horloge, self.journaliser,
                                 simuler=config.SIMULER_BARRIERE or self.can.simulate)

        # --------------------------------------------------------------
        # POINT DE BRANCHEMENT : modules des coéquipiers
        # Remplacer chaque doublure par le vrai module quand il existe.
        # --------------------------------------------------------------
        # T06 (IR, partie RPi) : états physiques des 14 places et de la rampe
        self.etats_ir = EtatsIR(self.can, self.stationnement, self.horloge, self.journaliser,
                                signaler_presence=self.retrait.traiter_presence_ir)
        self._places_a_verifier = set()     # places pas encore vues par l'IR depuis le démarrage
        self.etats_ir.abonner(self._verifier_place_au_demarrage)

        # T03 + T11 (dépôt) — doublure
        self.depot = DepotSimule(self.stationnement, self.transactions, self.horloge)

        # --------------------------------------------------------------
        # POINT DE BRANCHEMENT : qui reçoit quoi
        # Un module de coéquipier s'ajoute avec UNE ligne dans la liste.
        # --------------------------------------------------------------
        # Fonctions appelées pour CHAQUE trame CAN reçue
        self.receveurs_can = [
            self.etats_ir.traiter_trame_can,         # T06
            self.retrait.traiter_reponse_can,        # T12
            self.impression.traiter_reponse_can,     # T05 (accusés du billet)
            self._transmettre_a_eclairage,           # T07
            self.supervision.traiter_trame_can,      # T13
        ]

        # Fonctions appelées pour chaque NOUVELLE carte RFID lue
        self.receveurs_carte = [
            self._afficher_carte,                    # solde (T02), compte créé si inconnue
            self._payer_si_paiement_en_cours,        # paiement d'un retrait (T12)
        ]

        # Fonctions appelées à CHAQUE tour de boucle
        self.taches_boucle = [
            self.etats_ir.mettre_a_jour,             # T06 (perte de heartbeat)
            self.retrait.mettre_a_jour,              # T12
            self.impression.mettre_a_jour,           # T05 (délai des accusés)
            self.gestion_depot.mettre_a_jour,        # T11 (attente de l'IR de la place)
            self.eclairage.mettre_a_jour,            # T07
            self.supervision.mettre_a_jour,          # T13
            self.heartbeat.mettre_a_jour,            # commun
            self._mettre_a_jour_barriere,            # barrière (T11 entrée, T12 sortie)
        ]

        # Dernière carte lue (affichage)
        self.derniere_carte = None
        self.dernier_nom = None
        self.dernier_solde = None

    # ------------------------------------------------------------------
    # Démarrage et arrêt
    # ------------------------------------------------------------------

    def demarrer(self):
        """Ouvre les interfaces et synchronise les états."""
        if (self.can.simulate or self._fonctions_reelles is not None) and FauxStm32 is None:
            self.journaliser("CAN : simulation/faux_stm32.py introuvable, faux STM32 désactivé")
        elif self.can.simulate or self._fonctions_reelles is not None:
            self.faux_stm32 = FauxStm32(
                self.horloge,
                bus_reel=not self.can.simulate,
                fonctions_reelles=self._fonctions_reelles or (),
            )
            self.depot.faux_stm32 = self.faux_stm32

        if self.can.connect():
            self.journaliser("CAN : bus ouvert" + (" (simulé)" if self.can.simulate else ""))
        else:
            self.journaliser(f"CAN : ERREUR — {self.can.last_error}")

        if self.lecteur.connecter():
            self.journaliser("RFID : lecteur prêt" + (" (simulé)" if self.lecteur.simuler else ""))
        else:
            self.journaliser(f"RFID : ERREUR — {self.lecteur.derniere_erreur}")

        # Contrôle des fichiers au démarrage (T02)
        try:
            for probleme in self.comptes.verifier_coherence():
                self.journaliser(f"T02 : incohérence — {probleme}")
        except ErreurFichier as erreur:
            self.journaliser(f"T02 : ERREUR DE FICHIER — {erreur}")

        # Reprise après redémarrage (T04)
        for note in self.transactions.notes_reprise:
            self.journaliser(f"T04 : reprise — {note}")

        self.stationnement.reconstruire_places(self.transactions.obtenir_transactions())
        self.gestion_depot.reprendre(self.transactions.obtenir_transactions())
        self._remettre_vehicules_simules()

        # État matériel prioritaire : chaque place est vérifiée à sa première
        # lecture IR fiable (voir _verifier_place_au_demarrage)
        self._places_a_verifier = set(config.PLACES) if config.DEMARRAGE_SELON_IR else set()

        # Éclairage blanc des trois niveaux (T07). Les DEL des places
        # suivent au premier tour de boucle (eclairage.mettre_a_jour).
        for niveau, intensite in config.INTENSITE_ECLAIRAGE.items():
            self.eclairage.definir_luminosite_niveau(niveau, intensite)

        self.supervision.demarrer()
        self.barriere.demarrer()

        # Demande aux STM32 tous leurs états courants (SYNCHRO_CMD)
        self.can.send(proto.SYNCHRO_CMD, [0x03])

    def arreter(self):
        self.barriere.arreter()
        self.mqtt.disconnect_from_broker()
        self.lecteur.deconnecter()
        self.can.disconnect()

        if self.faux_stm32 is not None:
            self.faux_stm32.fermer()
            self.faux_stm32 = None

    def _remettre_vehicules_simules(self):
        """Simulation : remet un véhicule dans chaque place déjà occupée."""
        if self.faux_stm32 is None:
            return

        for nom, etat in self.stationnement.etats_places.items():
            if etat in ("OCCUPE", "DEFAUT"):
                self.faux_stm32.ir_places[config.PLACES[nom]["indice_ir"]] = True

    def _verifier_place_au_demarrage(self, capteur: str, present):
        """Première lecture IR fiable d'une place depuis le démarrage.

        État matériel prioritaire (config.DEMARRAGE_SELON_IR) : si la place
        est VIDE, ses anciennes transactions (occupée, payée, en erreur...)
        sont fermées par T04 et la place repart libre, au lieu de rester
        occupée ou en défaut sans véhicule. Une place où l'IR voit un
        véhicule garde sa transaction. Une réservation (CREEE) et un retrait
        en cours ne sont pas touchés.
        """
        if capteur not in self._places_a_verifier or present is None:
            return

        self._places_a_verifier.discard(capteur)

        if present:
            return

        retrait_actif = self.retrait.transaction_id if self.retrait.etat != "INACTIF" else None
        fermees = []

        for transaction in self.transactions.obtenir_transactions():
            if transaction["place"] != capteur or transaction["id"] == retrait_actif:
                continue

            etat = self.transactions.fermer_sans_vehicule(
                transaction["id"], "Fermée au démarrage : aucun véhicule détecté"
            )
            if etat is not None:
                fermees.append(f"{transaction['id']:06d} -> {etat}")

        if not fermees:
            return

        if self.stationnement.etats_places.get(capteur) in ("OCCUPE", "DEFAUT"):
            self.stationnement.etats_places[capteur] = "LIBRE"

        self.journaliser(f"Démarrage : {capteur} vide, transaction(s) fermée(s) : {', '.join(fermees)}")

    # ------------------------------------------------------------------
    # Boucle
    # ------------------------------------------------------------------

    def executer_tour(self):
        """Un tour de boucle. Ne bloque jamais."""
        # 1) Actions demandées par l'interface (boutons)
        while not self._actions.empty():
            fonction, arguments = self._actions.get()
            fonction(*arguments)

        # 2) Faux STM32 (simulation)
        if self.faux_stm32 is not None:
            self.faux_stm32.mettre_a_jour()

        # 3) Trames CAN reçues : chaque module prend celles qui le concernent
        self._reconnecter_can()
        message = self.can.receive()

        while message is not None:
            for receveur in self.receveurs_can:
                receveur(message)

            message = self.can.receive()

        # 4) Carte RFID
        identifiant = self.lecteur.lire_identifiant()

        if identifiant is not None:
            for receveur in self.receveurs_carte:
                receveur(identifiant)

        # 5) Machines à états et publications
        for tache in self.taches_boucle:
            tache()

    def _mettre_a_jour_barriere(self):
        """Ouverte pour le dépôt affiché à l'écran (T03 + T11) ou pour la sortie (T12).

        Entrée : seulement pour la transaction du billet à l'écran, tant que T11
        attend son véhicule. Elle se ferme dès que le dépôt est confirmé ou
        annulé, ou dès que le client appuie sur « Terminer » (T11 continue
        d'attendre le véhicule, barrière fermée). Les dépôts repris au démarrage
        (anciennes transactions CREEE) ne l'ouvrent pas.
        Sortie : seulement si config.BARRIERE_SORTIE (sinon fermée pendant le retrait).
        """
        transaction_id = self.selection.transaction_id
        depot = (self.selection.etat == etats_selection.DEPOT
                 and transaction_id is not None
                 and self.gestion_depot.en_attente(transaction_id))
        sortie = config.BARRIERE_SORTIE and self.retrait.etat == etats_retrait.ATTENTE_DEPART
        self.barriere.mettre_a_jour(depot or sortie)

    def _transmettre_a_eclairage(self, message):
        """T07 reçoit l'identifiant et les données (signature du contrat)."""
        self.eclairage.traiter_retour_can(message.arbitration_id, message.data)

    def _afficher_carte(self, identifiant: int):
        """Une nouvelle carte vient d'être lue : noter son nom et son solde.

        Carte inconnue + config.AJOUTER_CARTES_INCONNUES : un compte est créé
        (nom = numéro de la carte, solde = config.SOLDE_NOUVELLE_CARTE_CENTS).
        """
        self.derniere_carte = carte_vers_texte(identifiant)
        self.dernier_nom = None

        if self.lecteur.dernier_brut:
            self.journaliser(f"RFID : {decrire_carte(self.lecteur.dernier_brut)}")

        try:
            self.dernier_solde = self.comptes.obtenir_solde(identifiant)

            if self.dernier_solde is None and config.AJOUTER_CARTES_INCONNUES:
                self.comptes.creer_compte(identifiant)
                self.dernier_solde = self.comptes.obtenir_solde(identifiant)
                self.journaliser(f"RFID : carte {self.derniere_carte} inconnue -> compte créé "
                                 f"({self.dernier_solde} ¢ de départ)")

            self.dernier_nom = self.comptes.obtenir_nom(identifiant)

        except ErreurFichier as erreur:
            self.dernier_solde = None
            self.journaliser(f"T02 : ERREUR DE FICHIER — {erreur}")
            return

        if self.dernier_solde is None:
            self.journaliser(f"RFID : carte {self.derniere_carte} inconnue")
        else:
            self.journaliser(f"RFID : carte {self.derniere_carte} ({self.dernier_nom}), "
                             f"solde {self.dernier_solde} ¢")

    def _payer_si_paiement_en_cours(self, identifiant: int):
        """Pendant la fenêtre de paiement, la carte sert à payer (T12)."""
        if self.retrait.etat == etats_retrait.PAIEMENT:
            self.retrait.presenter_carte(identifiant)
            self.journaliser(f"T12 : {self.retrait.message}")

    # ------------------------------------------------------------------
    # Liens avec l'interface graphique
    # ------------------------------------------------------------------

    def demander(self, fonction, *arguments):
        """Demande d'exécuter une fonction dans le thread du service.

        L'interface n'appelle jamais les modules directement : elle dépose
        sa demande ici et executer_tour() l'exécute au prochain tour.
        """
        self._actions.put((fonction, arguments))

    def _reconnecter_can(self):
        """Bus CAN fermé (can0 pas encore allumé, ou tombé) : réessaie
        toutes les DELAI_RECONNEXION_CAN_S secondes, puis resynchronise."""
        if self.can.is_connected() or self.can.simulate:
            return

        maintenant = self.horloge.monotone()
        if maintenant < self._prochain_essai_can:
            return
        self._prochain_essai_can = maintenant + config.DELAI_RECONNEXION_CAN_S

        if self.can.connect():
            self.journaliser("CAN : bus ouvert")
            self.can.send(proto.SYNCHRO_CMD, [0x03])

    def journaliser(self, texte: str):
        self.journal.append(texte)

    def selectionner_emplacement(self, numero: int):
        """L'utilisateur touche un emplacement : réservation, billet (CAN), dépôt."""
        self.selection.selectionner(numero)

    def terminer_selection(self):
        """L'écran a fini d'afficher le billet : retour au repos."""
        self.selection.terminer()

    def simuler_carte(self, texte_carte: str):
        """Simulation : présente une carte au lecteur."""
        self.lecteur.simuler_carte(texte_vers_carte(texte_carte))

    def simuler_depot(self, place: str, texte_carte: str):
        """Simulation : range un véhicule (doublure de T03 + T11)."""
        transaction_id = self.depot.deposer(place, texte_vers_carte(texte_carte))

        if transaction_id is None:
            self.journaliser(f"Dépôt refusé à la place {place}")
        else:
            self.journaliser(f"Dépôt simulé : transaction {transaction_id:06d}, place {place}")

    def simuler_retrait_vehicule(self):
        """Simulation : l'utilisateur retire le véhicule devant la barrière."""
        if self.faux_stm32 is not None and self.faux_stm32.ir_rampe:
            self.faux_stm32.definir_ir_rampe(False)
            self.journaliser("Véhicule retiré devant la barrière (simulé)")

    def remettre_en_service(self):
        """Remise en service locale (même règle que la commande MQTT)."""
        self.supervision.traiter_commande({"id_commande": "LOCAL", "commande": "REMETTRE_EN_SERVICE"})

    def demander_retrait(self, transaction_id: int):
        self.retrait.demander_retrait(transaction_id)
        self.journaliser(f"T12 : {self.retrait.message}")

    def regler_eclairage(self, niveau: int, intensite: int):
        """Réglage manuel du blanc d'un niveau (T07)."""
        self.eclairage.definir_luminosite_niveau(niveau, intensite)
        self.journaliser(f"T07 : éclairage du niveau {niveau} à {intensite}")

    def restaurer_eclairage(self):
        """Remet les DEL et l'éclairage dans leur état (T07), ex. au retour
        de la page de test CAN de l'écran."""
        self.eclairage.renvoyer_toutes_consignes()
        self.journaliser("T07 : DEL et éclairage remis dans leur état (retour de la page de test CAN)")

    def restaurer_barriere(self):
        """Remet la barrière à sa position, ex. au retour de la page
        « Test moteur (P5) » de l'écran."""
        if not config.BARRIERE_ACTIVE:
            return
        self.barriere.renvoyer()
        position = "ouverte" if self.barriere.voulue == "OUVERTE" else "fermée"
        self.journaliser(f"Barrière : remise {position} (retour de la page de test moteur)")

    def instantane(self) -> dict:
        """Copie de tout ce que l'interface doit afficher."""
        retrait = self.retrait
        cout = None

        if retrait.etat == etats_retrait.DEMANDE:
            cout = retrait.obtenir_cout_actuel()

        transaction = None

        if retrait.transaction_id is not None:
            transaction = self.transactions.obtenir_transaction(retrait.transaction_id)

        journal, self.journal = self.journal, []

        return {
            "etat_service": self.stationnement.etat_service,
            "mqtt_connecte": self.mqtt.is_connected(),
            "can_connecte": self.can.is_connected(),
            "rfid_disponible": self.lecteur.est_disponible(),
            "derniere_carte": self.derniere_carte,
            "dernier_nom": self.dernier_nom,
            "dernier_solde": self.dernier_solde,
            "etat_retrait": retrait.etat,
            "message_retrait": retrait.message,
            "transaction": transaction,
            "cout": cout,
            "secondes_restantes": retrait.secondes_restantes(),
            "tarif": config.TARIF_CENTS_PAR_MINUTE,
            "delai_paiement": config.DELAI_PAIEMENT_S,
            "etat_selection": self.selection.etat,
            "message_selection": self.selection.message,
            "transaction_selection": self.selection.transaction_id,
            "place_selection": self.selection.place,
            "places": dict(self.stationnement.etats_places),
            "presences": dict(self.stationnement.presence_places),
            "rampe": self.stationnement.presence_rampe,
            "barriere": self.barriere.etat(),
            "del_confirmees": dict(self.eclairage.confirmations),
            "intensites": dict(self.eclairage.intensites),
            "transactions": self.transactions.obtenir_transactions(),
            "anomalies": list(self.stationnement.anomalies),
            "journal": journal,
        }