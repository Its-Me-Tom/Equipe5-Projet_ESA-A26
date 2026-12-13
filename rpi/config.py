"""Configuration générale du Raspberry Pi (tâches T02, T04, T07, T12 et T13).

Tout ce qui peut changer d'un banc à l'autre est ici. Les autres fichiers
ne contiennent aucune valeur « magique » : ils lisent ce fichier.

Les tests (test_*.py) ne lisent PAS les SIMULER_... ci-dessous :
chacun a son propre interrupteur MATERIEL_REEL en haut du fichier.
"""

from pathlib import Path


# ----------------------------------------------------------------------
# Application (main.py) : True = faux matériel, False = vrai matériel
# ----------------------------------------------------------------------
# Chaque interface se règle séparément. Exemple pour essayer seulement le
# vrai lecteur RFID : SIMULER_RFID = False et les deux autres à True.
SIMULER_RFID = False     # False = vrai lecteur ID-12LA sur l'UART
SIMULER_CAN = False     # False = vrai bus can0 (HAT MCP2515)
SIMULER_MQTT = False    # False = vrai broker Mosquitto (BROKER_IP)
SIMULER_BARRIERE = False  # False = vrai servomoteur (PCA9685 du HAT, I2C 0x40).
                          # Le servomoteur est aussi simulé quand le CAN est simulé.


# ----------------------------------------------------------------------
# Barrière (servomoteur sur P5 du HAT Pi-CAN_PWM, PCB-10) — models/barriere.py
# ----------------------------------------------------------------------
# Ouverte pendant que T11 attend le véhicule sur sa place (entrée), et quand
# T12 attend que le client reprenne son véhicule sur la rampe (sortie).
# Pilote : hardware/ServoMot.py (David), à sa fréquence (ServoMot.FREQUENCE_HZ).
# Positions en % de rapport cyclique, comme le curseur de la page « Test moteur
# (P5) » : y trouver le % fermé et le % ouvert, puis les recopier ici.
BARRIERE_ACTIVE = True           # False = la barrière n'est jamais commandée
BARRIERE_CANAL = 4               # P5 = PWM5 = canal 4 du PCA9685 (ServoMot.CANAL_P5)
BARRIERE_FERMEE_PCT = 90         # % pour la barrière fermée (aussi au démarrage et à l'arrêt de l'app)
BARRIERE_OUVERTE_PCT = 30        # % pour la barrière ouverte (validé sur le banc)
BARRIERE_SORTIE = False          # True = elle s'ouvre aussi à la sortie (retrait, véhicule sur la rampe);
                                 # False = seulement pour le dépôt, fermée pendant tout le retrait
BARRIERE_REESSAI_S = 10.0        # servomoteur introuvable : nouvel essai après ce délai


# ----------------------------------------------------------------------
# Solutions temporaires du banc (STM32 Haut absent)
# ----------------------------------------------------------------------
# Remettre à True quand le matériel est branché et validé.
IR_RAMPE_PRESENT = True          # IR de la rampe branché (sur le STM32 Bas, voir CARTE_RAMPE).
                                 # False = pas d'IR de rampe : T12 suppose la sortie libre et
                                 #         laisse DELAI_DEPART_SANS_RAMPE_S pour retirer le véhicule
CARTE_RAMPE = "BAS"              # carte qui lit l'IR de la rampe : "BAS" sur le banc (PMOD P11/P9),
                                 # "HAUT" dans le protocole v1.6
MOTEURS_BRANCHES = False         # False = pas de moteurs : T12 n'envoie aucune commande moteur,
                                 #         chaque étape mécanique dure DUREE_MOUVEMENT_SIMULE_S
SELECTION_VERIFIE_IR = False     # False = T03 accepte une place libre même si son IR voit un véhicule
                                 #         (True quand les IR des places sont validés, test T06-01)
DELAI_DEPART_SANS_RAMPE_S = 5.0          # sans IR de rampe : attente avant de clore le retrait
DELAI_PLACE_LIBRE_SANS_MOTEURS_S = 30.0  # sans moteurs : temps pour enlever le véhicule de la place à la main
DELAI_RAMPE_SANS_MOTEURS_S = 30.0        # sans moteurs, avec l'IR de rampe : temps pour poser le
                                         # véhicule sur la rampe, puis pour l'enlever


# ----------------------------------------------------------------------
# MQTT (T13)
# ----------------------------------------------------------------------
NUMERO_EQUIPE = 5
BROKER_IP = "10.50.86.13"
BROKER_PORT = 1883
RACINE_MQTT = f"esa/Equipe_{NUMERO_EQUIPE}"          # préfixe imposé
ID_CLIENT_MQTT = f"esa-rpi-equipe-{NUMERO_EQUIPE}"

PERIODE_PUBLICATION_ETAT_S = 5.0     # « etat » est republié même sans changement
PERIODE_PUBLICATION_DONNEES_S = 1.0  # vérification des transactions/statistiques


# ----------------------------------------------------------------------
# Lecteur RFID ID-12LA (T02)
# ----------------------------------------------------------------------
# UART du PMOD type 3 du PCB-10 : GPIO14 (TX) / GPIO15 (RX) du Pi.
# Sortie D0 du PCB-07 branchée sur RX (broche 3 du PMOD).
PORT_RFID = "/dev/ttyAMA0"
VITESSE_RFID = 9600
DELAI_REPETITION_RFID_S = 3.0    # la même carte est ignorée pendant ce délai

# Numéro de carte utilisé partout (comptes.csv, MQTT, affichage) :
#   "DECIMAL" : numéro imprimé sur la puce, 10 chiffres     ex. "0008580808"
#               (= les 4 derniers octets de l'ID brut, en décimal)
#   "BRUT"    : ID brut envoyé par le lecteur, 10 hexa     ex. "110082EEC8"
# ATTENTION : data/comptes.csv doit être écrit dans le MÊME format.
# Les deux écritures d'une puce s'affichent avec : python3 rfid_simple.py
FORMAT_CARTE = "DECIMAL"

# Carte inconnue lue au lecteur : True = un compte est créé tout de suite,
# avec le numéro de la carte comme nom et ce solde de départ.
AJOUTER_CARTES_INCONNUES = False
SOLDE_NOUVELLE_CARTE_CENTS = 1000    # X $ de départ, en cents (1000 = 10,00 $)


# ----------------------------------------------------------------------
# Fichiers de données (T02 et T04)
# ----------------------------------------------------------------------
DOSSIER_DONNEES = Path(__file__).resolve().parent / "data"
FICHIER_COMPTES = DOSSIER_DONNEES / "comptes.csv"            # propriétaire : T02
FICHIER_OPERATIONS = DOSSIER_DONNEES / "operations.csv"      # propriétaire : T02
FICHIER_TRANSACTIONS = DOSSIER_DONNEES / "transactions.csv"  # propriétaire : T04


# ----------------------------------------------------------------------
# Transactions et facturation (T04)
# ----------------------------------------------------------------------
TARIF_CENTS_PAR_MINUTE = 25      # tarif, en cents par minute commencée
DELAI_PAIEMENT_S = 60.0          # fenêtre de paiement
NUMERO_TRANSACTION_MAX = 999999  # numéro à six chiffres

# ----------------------------------------------------------------------
# Billet de stationnement (T03 / T05)
# ----------------------------------------------------------------------
DELAI_IMPRESSION_S = 3.0         # attente des accusés de l'imprimante
ESSAIS_IMPRESSION = 2            # 1 envoi + 1 renvoi, puis le billet est refusé

# Dépôt (T11) : après le billet, la place reste RÉSERVÉE jusqu'à ce que l'IR
# de la place voie le véhicule; elle passe alors à OCCUPÉ.
DEPOT_ATTEND_IR = True           # False = dépôt confirmé dès le billet imprimé (sans IR)
DELAI_DEPOT_IR_S = 120.0         # IR « absent » : dépôt annulé (place LIBRE); IR inconnu : dépôt confirmé + anomalie


# ----------------------------------------------------------------------
# Bus CAN
# ----------------------------------------------------------------------
CAN_INTERFACE = "socketcan"
CAN_CANAL = "can0"               # 500 kbit/s, réglé avec « ip link »
CAN_CANAL_SIMULE = "esa_sim"     # nom du bus virtuel en simulation

DELAI_ACCEPTATION_S = 0.5        # réponse acceptée/refusée (protocole v1.6)
DELAI_MOUVEMENT_S = 30.0         # fin d'un mouvement
DELAI_PLACE_LIBRE_S = 5.0        # l'IR de la place doit devenir absent
DELAI_RAMPE_S = 15.0             # arrivée du véhicule devant la barrière

# Heartbeat du RPi (0x040). Mettre False si un coéquipier l'émet déjà.
HEARTBEAT_ACTIF = True
PERIODE_HEARTBEAT_S = 0.5

# Heartbeat émis aussi par ServiceRPi (T02-T13). False : dans main.py, le
# ServiceCan de David l'émet déjà, une seule source pour 0x040.
HEARTBEAT_SERVICE_RPI = False

# Nouvel essai d'ouverture du bus CAN par ServiceRPi s'il est fermé
DELAI_RECONNEXION_CAN_S = 2.0

# Contenu de la trame ARRET_RPI (0x004)
ARRET_MOTIF = 0x01               # DB0 : 0x01 = arrêt logiciel
ARRET_SOURCE = 6                 # DB1 : 6 = RPi
ARRET_DETAIL = 0                 # DB2 : détail

# Réarmement (REINITIALISER) : STM32 qui doivent accepter, et délai.
# Un STM32 de la liste sans heartbeat (ex. Haut pas branché) est ignoré,
# sauf le Haut quand MOTEURS_BRANCHES = True.
REARMEMENT_CARTES_REQUISES = ["HAUT", "BAS", "BORNE"]
DELAI_REARMEMENT_S = 2.0


# ----------------------------------------------------------------------
# Places de stationnement
# ----------------------------------------------------------------------
# numero    : numéro global 1 à 14 des trames CAN (DEL, impression)
# niveau    : niveau de l'ascenseur (1 ou 2)
# angle     : position angulaire (1 à 7)
# indice_ir : indice du détecteur IR (0 à 13) des trames 0x300 / 0x301
#
# Le protocole dit de ne pas inventer la correspondance des IR : celle-ci
# est une hypothèse (indice = numéro - 1). Pour corriger une place après
# le câblage : PLACES["E1.3"]["indice_ir"] = 5
PLACES = {}

for _niveau in (1, 2):
    for _angle in range(1, 8):
        _numero = (_niveau - 1) * 7 + _angle

        PLACES[f"E{_niveau}.{_angle}"] = {
            "numero": _numero,
            "niveau": _niveau,
            "angle": _angle,
            "indice_ir": _numero - 1,
        }

# Position initiale de l'ascenseur : rez-de-chaussée (niveau 0), orientation 0.
# Énoncé ESA v1.3, étapes 11 et 18 : l'ascenseur y retourne après chaque opération.
NIVEAU_DEPART = 0      # position initiale de l'ascenseur
NIVEAU_SORTIE = 1      # niveau de la rampe de sortie
ANGLE_SORTIE = 0       # orientation de la rampe de sortie


# ----------------------------------------------------------------------
# Séquence mécanique du retrait (T12)
# ----------------------------------------------------------------------
# Les étapes sont exécutées dans l'ordre de la liste. L'ordre du transport
# vers la sortie n'est pas encore validé sur la maquette : pour le changer,
# il suffit de déplacer les lignes.
SEQUENCE_RETRAIT = [
    # Accès à la place
    "ELEVATION_VERS_PLACE",
    "ROTATION_VERS_PLACE",
    # Prise du véhicule
    "DEPLOYER_BRAS",
    "SOULEVER",
    "RETRACTER_BRAS",
    "ATTENDRE_PLACE_LIBRE",       # l'IR de la place doit devenir absent
    # Transport vers la sortie (ordre à valider)
    "ROTATION_VERS_SORTIE",
    "ELEVATION_VERS_SORTIE",
    # Restitution sur la rampe
    "DEPLOYER_BRAS",
    "ABAISSER",
    "RETRACTER_BRAS",
    "ATTENDRE_ARRIVEE_SORTIE",    # IR devant la barrière : présent
    "ATTENDRE_DEPART",            # IR devant la barrière : absent (retrait manuel)
    "CLORE_TRANSACTION",          # T04 clôture, la place redevient libre
    # Retour à la position initiale (énoncé, étape 18)
    "ELEVATION_VERS_DEPART",
]


# ----------------------------------------------------------------------
# DEL des places et éclairage (T07)
# ----------------------------------------------------------------------
# État logique -> (rouge, vert, bleu, mode). Mode 0 = fixe, 1 = clignotant 1 Hz
COULEURS_DEL = {
    "LIBRE": (0, 128, 0, 0),           # vert
    "RESERVE": (0, 0, 128, 0),         # bleu
    "OCCUPE": (128, 0, 0, 0),          # rouge
    "MAINTENANCE": (128, 83, 0, 0),   # orange
    "DEFAUT": (128, 128, 0, 1),        # jaune clignotant
}

# État matériel prioritaire (IR fiable du STM32 Bas). IR inconnu = rien ne change.
# DEL et écran : une place LIBRE ou OCCUPÉE suit l'IR (véhicule détecté =
# occupée/rouge, place vide = libre/vert). Réservée, maintenance et défaut
# ne changent pas. Le PC (T13) reçoit l'état logique ET la présence IR.
DEL_SUIT_IR = True

# Borne hors service (commande « Mettre hors service » de l'app PC) : les DEL
# des 14 places (les deux étages) clignotent en jaune jusqu'à « Remettre en
# service ». False = les DEL gardent la couleur de chaque place.
DEL_JAUNE_HORS_SERVICE = True
ECRAN_SUIT_IR = True

# Correction des IR faite par le RPi sur le vrai bus, sans reflasher le Bas.
# Vu sur banc : place vide lue « occupée » sur les deux étages (faisceau
# coupé par la voiture, alors que le Bas suppose T06_PRESENCE_NIVEAU_BAS = 1)
# et E1.1 lu comme E1.7. Si le Bas est reflashé avec T06_PRESENCE_NIVEAU_BAS
# à 0, mettre les deux PRESENCE_INVERSEE à False.
IR_ETAGE1_ORDRE_INVERSE = True        # E1.1 <-> E1.7, E1.2 <-> E1.6, ...
IR_ETAGE1_PRESENCE_INVERSEE = True    # étage 1 : présent <-> absent (pas d'obstacle = libre)
IR_ETAGE2_PRESENCE_INVERSEE = True    # étage 2 : présent <-> absent (pas d'obstacle = libre)
# Démarrage : à sa première lecture IR fiable, une place VIDE voit ses
# anciennes transactions fermées (payée -> TERMINEE, sinon ANNULEE) et
# repart libre. Une place où un véhicule est détecté garde sa transaction.
DEMARRAGE_SELON_IR = True

# Intensité du blanc envoyée au démarrage, par niveau (0 = éteint, 255 = max)
INTENSITE_ECLAIRAGE = {0: 128, 1: 128, 2: 128}

DELAI_ACCUSE_S = 0.5             # accusé de réception d'une commande T07
ESSAIS_ENVOI_T07 = 2             # 1 envoi + 1 retransmission, puis anomalie
DELAI_PERTE_HEARTBEAT_S = 1.5    # 3 heartbeats manqués = STM32 perdu


# ----------------------------------------------------------------------
# Service
# ----------------------------------------------------------------------
ETAT_SERVICE_INITIAL = "EN_SERVICE"    # état de la borne au démarrage
PERIODE_BOUCLE_S = 0.05                # période de la boucle du service
PERIODE_AFFICHAGE_S = 0.2              # rafraîchissement de l'interface

# Durée d'un mouvement du faux STM32 (simulation), et d'une étape mécanique
# de T12 quand MOTEURS_BRANCHES = False
DUREE_MOUVEMENT_SIMULE_S = 1.0


# ----------------------------------------------------------------------
# T11
# ----------------------------------------------------------------------
T11_DELAIS_MOUVEMENT_S = {
    "DEPLOYER_BRAS": 5.0,
    "SOULEVER": 8.0,
    "RETRACTER_BRAS": 5.0,
    "ELEVATION_VERS_PLACE": 15.0,
    "ROTATION_VERS_PLACE": 15.0,
    "ABAISSER": 8.0,
    "ROTATION_VERS_ZERO": 15.0,
    "ELEVATION_VERS_ZERO": 15.0,
}