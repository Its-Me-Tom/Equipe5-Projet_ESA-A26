"""PC-06 — Synchronisation des données avec le Raspberry Pi.

Essai (côté PC) :
    - Anomalies : le RPi republie toute la liste; le journal de l'app
      montre chaque anomalie une seule fois.
    - Soldes : l'onglet Comptes suit les statistiques publiées par le RPi
      (paiement ou crédit fait à la borne), sans cliquer « Consulter ».
    - Messages mal formés : ignorés, le modèle reste intact, l'app ne
      se ferme jamais.
    - RPi silencieux : annoncé en ligne mais plus aucune donnée pendant
      DELAI_SILENCE_RPI_S -> bande orange; les données reviennent -> verte.
    - RPi hors ligne : la bande donne l'heure des données affichées.
    - Graphiques : redessinés seulement quand les chiffres changent.
    - Identifiant MQTT : unique à chaque lancement de l'app.

Ce que le terminal montre : chaque message simulé du RPi, le journal de
l'app et ce que l'app affiche.

Matériel minimal
    MATERIEL_REEL = False : aucun (messages simulés, sans réseau).
    MATERIEL_REEL = True  : broker à config.BROKER_IP et le Raspberry Pi qui
                            roule (main.py). Le test mesure l'intervalle des
                            publications « etat » et compare les soldes.

Exécution : python test_pc_06_synchronisation.py
"""


import json
import os
import re
import sys
import time

from PyQt6.QtCore import pyqtSignal, QObject, QTimer
from PyQt6.QtWidgets import QApplication

import src.controllers.main_controller as module_controleur
import src.network.mqtt_client as module_mqtt
from src import config
from src.mqtt_topics import MqttTopics
from src.views.main_window import MainWindow


# ----------------------------------------------------------------------
# RÉGLAGES DU TEST (modifiez ici)
# ----------------------------------------------------------------------
MATERIEL_REEL = False      # True = vrai broker + vrai Raspberry Pi
MONTRER_FENETRE = False    # True = ouvre aussi la fenêtre pendant le test


# ======================================================================
# OUTILS DU TEST — recopiés dans chaque test pour qu'il soit autonome :
# ce fichier n'a besoin d'aucun autre fichier de test, seulement de src/.
# Rien n'est écrit sur le disque : tout s'affiche dans le terminal.
# ======================================================================
# ---------- Affichage et vérifications : tout est écrit dans le terminal ----------
_VERIFICATIONS = []                     # (description, réussie)
_DEBUT = time.monotonic()
_EN_ATTENTE = []                        # lignes venues d'un autre thread (ex. MQTT), affichées dans l'ordre


def afficher_en_attente():
    """Affiche les lignes produites par les autres threads (réseau MQTT)."""
    while _EN_ATTENTE:
        print(_EN_ATTENTE.pop(0), flush=True)


def titre(nom: str, mode: str):
    """En-tête du test."""
    print("\n" + "=" * 78)
    print(nom)
    print(f"Mode : {mode}")
    print("=" * 78)


def etape(texte: str):
    """Début d'une étape de l'essai."""
    afficher_en_attente()
    print(f"\n--- {texte} " + "-" * max(3, 72 - len(texte)))


def info(texte: str = ""):
    """Donnée ou explication affichée pendant l'essai."""
    afficher_en_attente()
    print(f"    {texte}", flush=True)


def verifier(description: str, obtenu, attendu) -> bool:
    """Compare la valeur obtenue à la valeur attendue et affiche le verdict."""
    reussie = obtenu == attendu
    _VERIFICATIONS.append((description, reussie))
    afficher_en_attente()

    if reussie:
        valeur = repr(obtenu)
        separateur = "\n            " if len(valeur) + len(description) > 90 else " "
        print(f"  [OK]    {description} :{separateur}{valeur}")
    else:
        print(f"  [ÉCHEC] {description}")
        print(f"            attendu : {attendu!r}")
        print(f"            obtenu  : {obtenu!r}")

    return reussie


def consigne(texte: str):
    """Action à faire par l'opérateur (mode réel)."""
    afficher_en_attente()
    print(f"\n>>> {texte}", flush=True)


def confirmer(question: str) -> bool:
    """Demande à l'opérateur ce qu'il voit (mode réel)."""
    reponse = input(f"\n>>> {question} (o/n) : ").strip().lower()
    return verifier(f"Observation : {question}", reponse, "o")


def erreur_de(fonction, *arguments, **options) -> str:
    """Nom de l'exception levée par l'appel (affichée), ou "aucune"."""
    try:
        fonction(*arguments, **options)
    except Exception as erreur:
        info(f"exception levée : {type(erreur).__name__} — {erreur}")
        return type(erreur).__name__

    return "aucune"


def tableau(entetes: list, lignes: list):
    """Affiche un petit tableau aligné."""
    lignes = [[("" if valeur is None else str(valeur)) for valeur in ligne] for ligne in lignes]
    largeurs = [max(len(str(texte)) for texte in colonne) for colonne in zip(entetes, *lignes)]
    print("    " + "  ".join(str(texte).ljust(largeur) for texte, largeur in zip(entetes, largeurs)))
    print("    " + "  ".join("-" * largeur for largeur in largeurs))

    for ligne in lignes:
        print("    " + "  ".join(texte.ljust(largeur) for texte, largeur in zip(ligne, largeurs)))

    if not lignes:
        print("    (aucune ligne)")


def arreter_test(message: str):
    """Arrête le test quand le matériel demandé ne répond pas."""
    print(f"\nTEST IMPOSSIBLE : {message}")
    print("RÉSULTAT : NON EXÉCUTÉ (matériel absent ou mal configuré)")
    sys.exit(2)


def terminer():
    """Affiche le bilan et termine (code 0 = réussi, 1 = échoué)."""
    echecs = [description for description, reussie in _VERIFICATIONS if not reussie]
    afficher_en_attente()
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


# ---------- La VRAIE app PC (fenêtre + contrôleur), avec un MQTT simulé ou réel ----------
if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")       # Linux sans écran (ex. SSH)


class MqttFactice(QObject):
    """Remplace le client MQTT du PC en simulation : garde ce que l'app publie,
    et permet d'injecter des messages comme s'ils venaient du Raspberry Pi."""

    connected = pyqtSignal()
    disconnected = pyqtSignal()
    message_received = pyqtSignal(str, str)
    connection_failed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.topics = []
        self.is_connected = False
        self.publies = []           # (topic, dict) publiés par l'app

    def connect_to_broker(self):
        QTimer.singleShot(0, self._connecter)

    def _connecter(self):
        self.is_connected = True
        self.connected.emit()

    def disconnect_from_broker(self):
        self.is_connected = False
        self.disconnected.emit()

    def subscribe(self, topic: str):
        self.topics.append(topic)

    def publish(self, topic: str, payload: str) -> bool:
        if not self.is_connected:
            return False
        self.publies.append((topic, json.loads(payload)))
        print(f"      APP PC -> MQTT  {topic.split('/', 2)[-1]} : {payload}", flush=True)
        return True

    def injecter(self, topic: str, contenu):
        """Simule un message publié par le RPi (contenu : dict ou texte brut)."""
        payload = contenu if isinstance(contenu, str) else json.dumps(contenu, ensure_ascii=False)
        print(f"      RPi simulé -> APP PC  {topic.split('/', 2)[-1]} : {payload[:300]}", flush=True)
        if topic in self.topics:
            self.message_received.emit(topic, payload)
        else:
            print("         (topic non écouté par l'app : message ignoré)")


_APPLICATION = QApplication.instance() or QApplication(sys.argv)


def creer_app_pc(mqtt_reel: bool = False, montrer: bool = False):
    """Crée la fenêtre et le contrôleur de l'app PC.

    mqtt_reel = False : MqttFactice (aucun réseau).
    mqtt_reel = True  : vrai broker config.BROKER_IP, avec un identifiant de
                        client différent de l'app (on peut garder l'app ouverte).
    Le journal de l'app est recopié dans le terminal.
    """
    if mqtt_reel:
        module_mqtt.ID_CLIENT_MQTT = f"esa-pc-test-{config.NUMERO_EQUIPE}-{time.time_ns() % 100000}"
    else:
        module_controleur.MqttClient = MqttFactice

    fenetre = MainWindow()
    ajouter = fenetre.add_log

    def ajouter_et_afficher(texte: str):
        ajouter(texte)
        print(f"      [journal de l'app] {texte}", flush=True)

    fenetre.add_log = ajouter_et_afficher
    controleur = module_controleur.MainController(fenetre)
    if montrer:
        fenetre.show()
    info(f"App PC créée ({'broker réel ' + config.BROKER_IP if mqtt_reel else 'MQTT simulé'})")
    return fenetre, controleur


def traiter_evenements(secondes: float, jusqua=None) -> bool:
    """Laisse tourner l'interface Qt (signaux, minuteries) pendant « secondes »."""
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        _APPLICATION.processEvents()
        if jusqua is not None and jusqua():
            return True
        time.sleep(0.02)
    _APPLICATION.processEvents()
    return False


def couleur_de(widget) -> str:
    """Couleur de fond (#rrggbb) d'un widget, lue dans sa feuille de style."""
    trouve = re.search(r"background-color:\s*(#[0-9a-fA-F]{6})", widget.styleSheet())
    return trouve.group(1).lower() if trouve else ""


def lignes_tableau(tableau) -> list:
    """Contenu d'un QTableWidget : une liste de lignes (textes)."""
    return [[(tableau.item(ligne, colonne).text() if tableau.item(ligne, colonne) else "")
             for colonne in range(tableau.columnCount())] for ligne in range(tableau.rowCount())]


def lire_affichage(fenetre) -> dict:
    """Tout ce que l'app affiche, lu dans les widgets."""
    stationnement = fenetre.page_stationnement
    return {
        "bande_pc": fenetre.etiquette_connexion.text(),
        "bande_rpi": fenetre.etiquette_connexion_rpi.text(),
        "couleur_bande_rpi": couleur_de(fenetre.etiquette_connexion_rpi),
        "etat": fenetre.page_commandes.etiquette_etat.text(),
        "couleur_etat": couleur_de(fenetre.page_commandes.etiquette_etat),
        "detail": fenetre.page_commandes.etiquette_detail.text(),
        "places": {nom: texte.text().replace("\n", " / ") for nom, (temoin, texte) in stationnement._temoins.items()},
        "couleurs_places": {nom: couleur_de(temoin) for nom, (temoin, texte) in stationnement._temoins.items()},
        "rampe": stationnement.etiquette_rampe.text(),
        "anomalies": lignes_tableau(fenetre.page_commandes.tableau_anomalies),
        "reponse_commandes": fenetre.page_commandes.etiquette_reponse.text(),
        "comptes": lignes_tableau(fenetre.page_comptes.tableau),
        "reponse_comptes": fenetre.page_comptes.etiquette_reponse.text(),
        "statistiques": lignes_tableau(fenetre.page_statistiques.tableau_comptes),
        "transactions": lignes_tableau(fenetre.page_statistiques.tableau_transactions),
    }


def afficher_affichage(fenetre, parties=("bandes", "etat", "places", "anomalies", "comptes", "statistiques")):
    """Affiche dans le terminal ce que l'app montre à l'écran."""
    a = lire_affichage(fenetre)
    if "bandes" in parties:
        info(f"Bande PC  : {a['bande_pc']}")
        info(f"Bande RPi : {a['bande_rpi']} ({a['couleur_bande_rpi']})")
    if "etat" in parties:
        info(f"Onglet Commandes : état « {a['etat']} » ({a['couleur_etat']}) {a['detail']}")
    if "places" in parties:
        info("Onglet Stationnement :")
        tableau(["place", "texte affiché", "couleur"],
                [[nom, texte, a["couleurs_places"][nom]] for nom, texte in sorted(a["places"].items())])
        info(a["rampe"])
    if "anomalies" in parties:
        info("Tableau des anomalies :")
        tableau(["heure", "tâche", "code", "message", "place", "critique"], a["anomalies"])
    if "comptes" in parties:
        info("Onglet Comptes RFID :")
        tableau(["carte", "solde"], a["comptes"])
        info(a["reponse_comptes"])
    if "statistiques" in parties:
        info("Onglet Statistiques :")
        tableau(["carte", "solde", "crédits", "total crédité", "paiements", "total payé"], a["statistiques"])
        tableau(["numéro", "place", "état", "carte paiement", "montant", "clôture"], a["transactions"])


# ======================================================================
# ======================================================================
# ESSAI
# ======================================================================
VERT, ROUGE, GRIS, ORANGE = "#2e7d32", "#c62828", "#757575", config.COULEUR_RPI_SILENCIEUX.lower()
titre("PC-06 — Synchronisation des données avec le Raspberry Pi",
      f"MATÉRIEL RÉEL : broker {config.BROKER_IP} + Raspberry Pi" if MATERIEL_REEL else "SIMULATION : aucun réseau")

JOURNAL = []        # lignes ajoutées au journal de l'app


def statistique(rfid, nom, solde, nb_debits=0, total_debits=0):
    return {"rfid": rfid, "nom": nom, "solde": solde, "nb_credits": 1, "total_credits": 2500,
            "nb_debits": nb_debits, "total_debits": total_debits}


def transaction(numero, place, etat, montant=None, payeur="", fin=None):
    return {"id": numero, "place": place, "rfid_initial": "0008580808", "etat": etat,
            "debut_facturation": 1_800_000_000.0, "montant_fige": montant,
            "rfid_paiement": payeur, "fin": fin, "erreur": ""}


def message_transactions(transactions, statistiques, horodatage=1_800_000_100.0):
    return {"tarif_cents_par_minute": 25, "transactions": transactions,
            "statistiques": {"comptes": statistiques}, "horodatage": horodatage}


def anomalie(numero, code, message, horodatage):
    return {"id": numero, "tache": "T12", "code": code, "message": message,
            "place": "E1.3", "critique": False, "horodatage": horodatage}


def journal_contient(texte: str) -> int:
    return sum(1 for ligne in JOURNAL if texte in ligne)


fenetre, controleur = creer_app_pc(MATERIEL_REEL, MONTRER_FENETRE)
modele = controleur.modele
ajouter_journal = fenetre.add_log


def noter_journal(texte: str):
    JOURNAL.append(texte)
    ajouter_journal(texte)


fenetre.add_log = noter_journal

etape("0. Identifiant MQTT de l'app")
info(f"ID_CLIENT_MQTT = {config.ID_CLIENT_MQTT}")
verifier("Identifiant unique à chaque lancement (suffixe aléatoire)",
         bool(re.fullmatch(rf"esa-pc-equipe-{config.NUMERO_EQUIPE}-[0-9a-f]{{6}}", config.ID_CLIENT_MQTT)), True)

if not MATERIEL_REEL:
    mqtt = controleur.mqtt
    config.DELAI_SILENCE_RPI_S = 2.0          # pour ne pas attendre 15 s dans le test
    traiter_evenements(0.3)
    mqtt.injecter(MqttTopics.CONNEXION_RPI, {"en_ligne": True, "client": "esa-rpi-equipe-5"})
    mqtt.injecter(MqttTopics.ETAT, {"etat_service": "EN_SERVICE", "etat_retrait": "INACTIF",
                                    "message": "", "horodatage": 1_800_000_000.0})

    etape("1. Anomalies : la liste complète est republiée, le journal ne répète rien")
    a1 = anomalie(1, "DEPOT_NON_DETECTE", "Véhicule non détecté sur la place E1.3", 1_800_000_010.0)
    for _ in range(3):
        mqtt.injecter(MqttTopics.ANOMALIES, {"anomalies": [a1], "horodatage": 1_800_000_010.0})
    verifier("Anomalie 1 au journal une seule fois", journal_contient("DEPOT_NON_DETECTE"), 1)

    a2 = anomalie(2, "ECLAIRAGE_SANS_ACCUSE", "Niveau 2 sans accusé", 1_800_000_020.0)
    mqtt.injecter(MqttTopics.ANOMALIES, {"anomalies": [a1, a2], "horodatage": 1_800_000_020.0})
    verifier("Nouvelle anomalie 2 au journal", journal_contient("ECLAIRAGE_SANS_ACCUSE"), 1)
    verifier("Anomalie 1 toujours une seule fois", journal_contient("DEPOT_NON_DETECTE"), 1)
    verifier("Tableau des anomalies : 2 lignes", len(lire_affichage(fenetre)["anomalies"]), 2)

    a1_apres_redemarrage = anomalie(1, "DEPOT_NON_DETECTE", "Véhicule non détecté sur la place E1.3",
                                    1_800_000_500.0)
    mqtt.injecter(MqttTopics.ANOMALIES, {"anomalies": [a1_apres_redemarrage], "horodatage": 1_800_000_500.0})
    verifier("RPi redémarré (même id, autre heure) : la nouvelle anomalie est au journal",
             journal_contient("DEPOT_NON_DETECTE"), 2)

    etape("2. Soldes : l'onglet Comptes suit les statistiques du RPi")
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [transaction(1, "E1.3", "EN_STATIONNEMENT")],
        [statistique("0008580808", "Thomas", 2500), statistique("0012345678", "David", 1000)]))
    comptes = lire_affichage(fenetre)["comptes"]
    tableau(["carte", "nom", "solde"], comptes)
    verifier("Comptes affichés sans « Consulter les soldes »",
             [ligne[0] for ligne in comptes], ["0008580808", "0012345678"])
    verifier("Solde de Thomas", comptes[0][2], "25,00 $")

    fenetre.page_comptes.tableau.selectRow(1)
    info("David sélectionné dans l'onglet Comptes, puis Thomas paie 3,75 $ à la borne")
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [transaction(1, "E1.3", "PAYEE", montant=375, payeur="0008580808")],
        [statistique("0008580808", "Thomas", 2125, 1, 375), statistique("0012345678", "David", 1000)]))
    comptes = lire_affichage(fenetre)["comptes"]
    tableau(["carte", "nom", "solde"], comptes)
    verifier("Solde de Thomas mis à jour tout seul", comptes[0][2], "21,25 $")
    verifier("La sélection (David) est gardée", fenetre.page_comptes.tableau.currentRow(), 1)

    etape("3. Graphiques : redessinés seulement si les chiffres changent")
    dessins = []
    dessiner = fenetre.page_statistiques.canevas.draw_idle
    fenetre.page_statistiques.canevas.draw_idle = lambda: (dessins.append(1), dessiner())
    for _ in range(5):
        mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
            [transaction(1, "E1.3", "PAYEE", montant=375, payeur="0008580808")],
            [statistique("0008580808", "Thomas", 2125, 1, 375), statistique("0012345678", "David", 1000)]))
    verifier("Même statistiques 5 fois : aucun nouveau dessin", len(dessins), 0)
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [transaction(1, "E1.3", "TERMINEE", montant=375, payeur="0008580808", fin=1_800_000_300.0)],
        [statistique("0008580808", "Thomas", 2125, 1, 375), statistique("0012345678", "David", 1000)]))
    verifier("Transaction terminée, mêmes barres : toujours aucun dessin", len(dessins), 0)
    verifier("Le tableau des transactions, lui, est à jour",
             lire_affichage(fenetre)["transactions"][0][2], "TERMINEE")
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [transaction(2, "E2.1", "PAYEE", montant=500, payeur="0012345678")],
        [statistique("0008580808", "Thomas", 2125, 1, 375), statistique("0012345678", "David", 500, 1, 500)]))
    verifier("David paie : les graphiques sont redessinés une fois", len(dessins), 1)

    etape("4. Messages mal formés : ignorés, l'app ne se ferme pas")
    avant = (list(modele.transactions), dict(modele.comptes), list(modele.anomalies), list(modele.places))
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [{"id": 9, "place": "E1.1", "etat": "PAYEE"}], []))          # champs manquants
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [], [{"rfid": "0008580808", "solde": 1}]))                       # statistique incomplète
    mqtt.injecter(MqttTopics.ANOMALIES, {"anomalies": ["texte au lieu d'un objet"]})
    mqtt.injecter(MqttTopics.ANOMALIES, {"anomalies": [{"tache": "T07"}]})
    mqtt.injecter(MqttTopics.PLACES, {"places": "E1.1"})
    mqtt.injecter(MqttTopics.ETAT, {"etat_service": 3})
    apres = (list(modele.transactions), dict(modele.comptes), list(modele.anomalies), list(modele.places))
    verifier("Modèle inchangé après 6 messages mal formés", apres == avant, True)
    verifier("Chacun noté « Message invalide ignoré »", journal_contient("Message invalide ignoré"), 6)

    info("Transaction au bon format, mais montant en texte (plante l'affichage)")
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [transaction(3, "E1.2", "PAYEE", montant="beaucoup", payeur="0008580808")],
        [statistique("0008580808", "Thomas", 2125, 1, 375)]))
    verifier("Erreur d'affichage attrapée (l'app continue)", journal_contient("Message ignoré sur"), 1)
    mqtt.injecter(MqttTopics.TRANSACTIONS, message_transactions(
        [transaction(1, "E1.3", "TERMINEE", montant=375, payeur="0008580808", fin=1_800_000_300.0)],
        [statistique("0008580808", "Thomas", 2125, 1, 375), statistique("0012345678", "David", 500, 1, 500)]))
    verifier("Le message valide suivant s'affiche normalement",
             lire_affichage(fenetre)["transactions"][0][2], "TERMINEE")

    etape("5. RPi en ligne mais silencieux (programme bloqué)")
    mqtt.injecter(MqttTopics.ETAT, {"etat_service": "EN_SERVICE", "etat_retrait": "INACTIF",
                                    "message": "", "horodatage": 1_800_000_400.0})
    traiter_evenements(0.2)
    verifier("Juste après « etat » : bande verte", lire_affichage(fenetre)["couleur_bande_rpi"], VERT)
    traiter_evenements(config.DELAI_SILENCE_RPI_S + 1.5)
    affichage = lire_affichage(fenetre)
    info(f"bande RPi : {affichage['bande_rpi']}")
    verifier("Aucune donnée pendant le délai : bande orange", affichage["couleur_bande_rpi"], ORANGE)
    verifier("Une seule ligne au journal pour le silence", journal_contient("aucune donnée depuis"), 1)
    mqtt.injecter(MqttTopics.ETAT, {"etat_service": "EN_SERVICE", "etat_retrait": "INACTIF",
                                    "message": "", "horodatage": 1_800_000_420.0})
    traiter_evenements(1.2)
    verifier("Les données reviennent : bande verte", lire_affichage(fenetre)["couleur_bande_rpi"], VERT)
    verifier("Retour noté au journal", journal_contient("données reçues de nouveau"), 1)

    etape("6. RPi hors ligne : la bande donne l'heure des données affichées")
    mqtt.injecter(MqttTopics.CONNEXION_RPI, {"en_ligne": False, "client": "esa-rpi-equipe-5"})
    affichage = lire_affichage(fenetre)
    info(f"bande RPi : {affichage['bande_rpi']}")
    verifier("Bande rouge", affichage["couleur_bande_rpi"], ROUGE)
    verifier("Heure des dernières données du RPi affichée",
             "données affichées du " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1_800_000_420.0))
             in affichage["bande_rpi"], True)
    traiter_evenements(config.DELAI_SILENCE_RPI_S + 1.0)
    verifier("Hors ligne : jamais orange (le silence est normal)",
             lire_affichage(fenetre)["couleur_bande_rpi"], ROUGE)

    etape("7. Commande pendant que le RPi est hors ligne")
    fenetre.page_commandes.bouton_hors_service.click()
    verifier("Avertissement au journal", journal_contient("Raspberry Pi hors ligne, METTRE_HORS_SERVICE"), 1)

else:
    etape("1. Connexion et données conservées du RPi")
    recus = traiter_evenements(15, jusqua=lambda: modele.rpi_en_ligne is True and modele.places != [])
    verifier("RPi en ligne et places reçues", recus, True)

    etape("2. Publication périodique de « etat » (toutes les 5 s)")
    heures = []
    traiter = controleur.on_message

    def noter_etat(topic, payload):
        if topic == MqttTopics.ETAT:
            heures.append(time.monotonic())
        traiter(topic, payload)

    controleur.mqtt.message_received.disconnect()
    controleur.mqtt.message_received.connect(noter_etat)
    traiter_evenements(16)
    intervalles = [b - a for a, b in zip(heures, heures[1:])]
    info(f"« etat » reçu {len(heures)} fois, intervalles : {', '.join(f'{x:.1f} s' for x in intervalles)}")
    verifier("Au moins 3 « etat » en 16 s", len(heures) >= 3, True)
    verifier("Bande RPi verte (jamais orange)", lire_affichage(fenetre)["couleur_bande_rpi"], VERT)

    etape("3. Soldes de l'onglet Comptes = statistiques du RPi")
    traiter_evenements(5, jusqua=lambda: modele.statistiques != [])
    attendus = {compte["rfid"]: compte["solde"] for compte in modele.statistiques}
    verifier("Soldes reçus pour chaque compte", {c: modele.comptes.get(c) for c in attendus}, attendus)
    afficher_affichage(fenetre, ("bandes", "comptes"))

controleur.shutdown()
terminer()
