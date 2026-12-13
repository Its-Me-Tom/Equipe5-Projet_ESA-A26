"""3e page de test : dialogue CAN avec le STM32 BORNE (et heartbeats des autres).

Sections (boutons en haut à gauche) :
  Liaison      heartbeat RPi, ARRÊT, réarmement, synchro
  DEL          choix de la carte (Borne / Bas / Haut), puis ses places
               (couleur + clignotant, une
               par une ou plusieurs ensemble) + l'éclairage du dessous
  Lumière      valeur ADC brute du capteur, courbe, min / max
  Billet       pavé numérique -> impression d'un billet
  Trame libre  ID + données en hexadécimal

La page ouvre SA PROPRE connexion sur can0, seulement pendant qu'elle est
affichée. Avec SocketCAN, chaque connexion reçoit sa copie des trames : la
page ne vole donc rien au service principal, et elle fonctionne même si
SIMULER_CAN = True dans config.py.
"""
import time
from collections import deque
from datetime import datetime

import can
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QGridLayout, QHBoxLayout,
                             QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                             QScrollArea, QSlider, QStackedWidget, QVBoxLayout,
                             QWidget)

CAN_INTERFACE = "socketcan"
CAN_CANAL = "can0"

# Identifiants (mêmes valeurs que protocole_can.h)
ARRET_RPI = 0x004
HEARTBEAT_RPI = 0x040
REARMEMENT_CMD = 0x050
SYNCHRO_CMD = 0x080
ECLAIRAGE_CMD = 0x130
IMPRESSION_ETAT = 0x230
LUMINOSITE_ETAT = 0x320
DEL_PLACE_CMD = 0x340
IMPRESSION_CMD = 0x360
IMPRESSION_DATE = 0x361

HEARTBEATS_STM = {0x041: "HAUT", 0x042: "BAS", 0x043: "BORNE"}
ETATS_STM = {0: "INITIALISATION", 1: "PRÊT", 2: "OCCUPÉ",
             3: "VERROUILLÉ", 4: "DÉFAUT"}
REPONSES_REARMEMENT = {0x051, 0x052, 0x053}
ACCUSES_DEL = {0x341, 0x342}
ACCUSES_ECLAIRAGE = {0x350, 0x351, 0x352}
ACCUSE_IMPRESSION = {IMPRESSION_ETAT}

NOMS = {
    0x001: "ARRET_HAUT", 0x002: "ARRET_BAS", 0x003: "ARRET_BORNE",
    0x004: "ARRET_RPI",
    0x010: "DEFAUT_HAUT", 0x011: "DEFAUT_BAS", 0x012: "DEFAUT_BORNE",
    0x040: "HEARTBEAT_RPI", 0x041: "HEARTBEAT_HAUT",
    0x042: "HEARTBEAT_BAS", 0x043: "HEARTBEAT_BORNE",
    0x050: "REARMEMENT_CMD", 0x051: "REARMEMENT_HAUT",
    0x052: "REARMEMENT_BAS", 0x053: "REARMEMENT_BORNE",
    0x080: "SYNCHRO_CMD", 0x130: "ECLAIRAGE_CMD", 0x230: "IMPRESSION_ETAT",
    0x300: "IR_BAS_CHANGEMENT", 0x301: "IR_BAS_COMPLET",
    0x310: "IR_ENTREE_CHANGEMENT", 0x311: "IR_ENTREE_COMPLET",
    0x320: "LUMINOSITE_ETAT", 0x330: "ETAGE_DETECTE", 0x331: "ETAGE_ETAT",
    0x340: "DEL_PLACE_CMD", 0x341: "DEL_ETAGE1_ETAT",
    0x342: "DEL_ETAGE2_ETAT", 0x350: "ECLAIRAGE_NIV0_ETAT",
    0x351: "ECLAIRAGE_NIV1_ETAT", 0x352: "ECLAIRAGE_NIV2_ETAT",
    0x360: "IMPRESSION_CMD", 0x361: "IMPRESSION_DATE",
}

# --- Répartition des DEL par carte (carte_config.h) -------------------------
# Barre de 15 DEL par carte : paires (2, 4 ... 14) = places (dessus de la
# plaque); impaires (1, 3 ... 15) = éclairage blanc d'un niveau (dessous).
# Les trames ne désignent pas la carte : c'est le numéro de place ou de
# niveau qui décide quel STM32 répond.
CARTES = {
    "BORNE": {"places": range(1, 8), "niveau": 0,
              "accuse_del": {0x341}, "accuse_eclairage": {0x350}},
    "BAS":   {"places": range(8, 15), "niveau": 1,
              "accuse_del": {0x342}, "accuse_eclairage": {0x351}},
    # Le Haut n'a aucune place; ses DEL paires font une décoration arc-en-ciel
    # qui n'est pas commandable par CAN.
    "HAUT":  {"places": range(0), "niveau": 2,
              "accuse_del": set(), "accuse_eclairage": {0x352}},
}
CARTE_INITIALE = "BORNE"

# --- Capteur de luminosité (T01) ---------------------------------------------
ADC_MAX = 4095                   # ADC 12 bits (T01_SEUIL_VARIATION « sur 4096 »)
ADC_VREF = 3.0                   # tension de référence de l'ADC
CAPTEUR_VMAX = 5.0               # tension maximale du capteur (alimenté en 5 V)
DIVISEUR = 2.0                   # diviseur de tension (environ ÷ 2) avant l'ADC
# Tension maximale vue par l'ADC : 5 V / 2 = 2,5 V, donc pas 3 V.
ADC_V_ENTREE_MAX = CAPTEUR_VMAX / DIVISEUR
# Valeur ADC théorique à pleine échelle du capteur (≈ 3413 sur 4095) :
# c'est le 100 % de la barre, de la courbe et du pourcentage affichés.
ADC_ECHELLE = round(ADC_V_ENTREE_MAX / ADC_VREF * ADC_MAX)
# Ordre des octets de LUMINOSITE_ETAT (confirmé) : le premier octet est le
# poids faible, le second le poids fort.
ORDRE_OCTETS_LUMINOSITE = "little"

# --- Délais ------------------------------------------------------------------
DELAI_REPONSE_MS = 500
DELAI_IMPRESSION_MS = 1500
PAUSE_LOT_MS = 40                # entre deux trames d'une même commande groupée
DELAI_PERTE_S = 1.5

STYLE_PAGE = """
#can { background: #0f1b2d; }
QLabel, QCheckBox { color: #e8eef7; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
"""


# =============================================================================
# Trames de l'imprimante (T05)
# =============================================================================
# Formats confirmés par t05_impression.c. La séquence (octet 0) est ajoutée
# automatiquement, avec la même valeur sur les deux trames pour que la Borne
# puisse les apparier.
T05_TYPE_BILLET = 0x01


def suite_impression_cmd(numero: int, place: int) -> list:
    """IMPRESSION_CMD, DLC 8 : séq | type 0x01 | numéro (4 octets, octet faible
    d'abord) | place 1-14 | réservé."""
    return [T05_TYPE_BILLET, *numero.to_bytes(4, "little"), place, 0]


def suite_impression_date(date: datetime) -> list:
    """IMPRESSION_DATE, DLC 7 : séq | année - 2000 | mois | jour | h | min | s."""
    return [date.year - 2000, date.month, date.day,
            date.hour, date.minute, date.second]


# =============================================================================
# Utilitaires
# =============================================================================
def _bouton(texte: str, action, fond: str = "#34495e") -> QPushButton:
    b = QPushButton(texte)
    b.setMinimumHeight(52)
    b.setStyleSheet(
        f"QPushButton {{ background: {fond}; color: white; font-size: 18px;"
        f" font-weight: bold; border-radius: 12px; padding: 4px 10px; }}"
        f"QPushButton:pressed {{ background: #22313f; }}")
    b.clicked.connect(lambda _=False: action())
    return b


def _titre_section(texte: str) -> QLabel:
    label = QLabel(texte)
    label.setWordWrap(True)
    label.setStyleSheet("font-size: 18px; font-weight: bold; color: #8fa6c4;")
    return label


def _note(texte: str) -> QLabel:
    label = QLabel(texte)
    label.setWordWrap(True)
    label.setStyleSheet("font-size: 14px; color: #8fa6c4;")
    return label


def _defilable(widget: QWidget) -> QScrollArea:
    zone = QScrollArea()
    zone.setWidgetResizable(True)
    zone.setWidget(widget)
    return zone


def lire_adc(d: bytes) -> int:
    """Valeur ADC (0 à 4095) d'une trame LUMINOSITE_ETAT."""
    return int.from_bytes(d, ORDRE_OCTETS_LUMINOSITE)


def volts_entree_adc(valeur: int) -> float:
    """Tension sur la broche de l'ADC (après le diviseur)."""
    return valeur / ADC_MAX * ADC_VREF


def volts_capteur(valeur: int) -> float:
    """Tension de sortie du capteur, avant le diviseur (échelle 0 à 5 V)."""
    return volts_entree_adc(valeur) * DIVISEUR


def decoder(can_id: int, d: bytes) -> str:
    """Traduit une trame reçue. Chaîne vide si le format n'est pas connu."""
    if can_id in HEARTBEATS_STM or can_id == HEARTBEAT_RPI:
        if len(d) == 2:
            return f"compteur {d[0]}, {ETATS_STM.get(d[1], '?')}"
    elif can_id in REPONSES_REARMEMENT and len(d) == 3:
        resultat = "accepté" if d[1] == 1 else f"refusé (motif {d[2]})"
        return f"séq {d[0]}, {resultat}"
    elif can_id in ACCUSES_DEL | ACCUSES_ECLAIRAGE and len(d) == 3:
        cible = "place" if can_id in ACCUSES_DEL else "niveau"
        resultat = "appliqué" if d[2] == 1 else "refusé"
        return f"séq {d[0]}, {cible} {d[1]}, {resultat}"
    elif can_id == IMPRESSION_ETAT and d:
        if len(d) == 3:       # séq, résultat, code d'erreur (valeurs : .h de T05)
            return f"séq {d[0]}, résultat {d[1]}, erreur {d[2]}"
        return f"séq {d[0]}, octets {d[1:].hex(' ').upper() or '-'}"
    elif can_id == LUMINOSITE_ETAT and len(d) == 2:
        valeur = lire_adc(d)
        return f"ADC {valeur} ≈ {volts_capteur(valeur):.2f} V capteur"
    return ""


# =============================================================================
# Widgets
# =============================================================================
class _ClavierHex(QWidget):
    """Saisie hexadécimale tactile : champs ID et données + pavé 0-F."""

    def __init__(self, envoyer):
        super().__init__()
        self.saisie = {"id": "", "data": ""}
        self._limites = {"id": 3, "data": 16}
        self._actif = "id"
        self._champs = {}

        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)

        champs = QHBoxLayout()
        for cle, titre, poids in (("id", "ID", 1), ("data", "Données", 3)):
            b = QPushButton()
            b.setMinimumHeight(52)
            b.clicked.connect(lambda _=False, c=cle: self._activer(c))
            self._champs[cle] = (b, titre)
            champs.addWidget(b, poids)
        racine.addLayout(champs)

        grille = QGridLayout()
        for i, touche in enumerate("0123456789ABCDEF"):
            grille.addWidget(
                _bouton(touche, lambda t=touche: self._ajouter(t)),
                i // 8, i % 8)
        racine.addLayout(grille)

        ligne = QHBoxLayout()
        ligne.addWidget(_bouton("⌫", self._effacer))
        ligne.addWidget(_bouton("Vider", self._vider))
        ligne.addWidget(_bouton("Envoyer", envoyer, "#239b56"))
        racine.addLayout(ligne)
        self._afficher()

    def _activer(self, cle: str) -> None:
        self._actif = cle
        self._afficher()

    def _ajouter(self, touche: str) -> None:
        if len(self.saisie[self._actif]) < self._limites[self._actif]:
            self.saisie[self._actif] += touche
            self._afficher()

    def _effacer(self) -> None:
        self.saisie[self._actif] = self.saisie[self._actif][:-1]
        self._afficher()

    def _vider(self) -> None:
        self.saisie[self._actif] = ""
        self._afficher()

    def _afficher(self) -> None:
        for cle, (bouton, titre) in self._champs.items():
            bouton.setText(f"{titre} : {self.saisie[cle] or '…'}")
            fond = "#2f80ed" if cle == self._actif else "#34495e"
            bouton.setStyleSheet(
                f"QPushButton {{ background: {fond}; color: white;"
                " font-size: 18px; font-weight: bold; border-radius: 12px; }")


class _SelecteurCouleur(QWidget):
    """Aperçu + couleurs prédéfinies + trois curseurs R / V / B (0 à 255).

    Un toucher sur une couleur prédéfinie la choisit ET émet preset_choisi
    (la page l'applique tout de suite). Les curseurs, eux, attendent le
    bouton « Appliquer ».
    """
    preset_choisi = pyqtSignal()

    def __init__(self, presets, rvb=(0, 255, 0)):
        super().__init__()
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)

        haut = QHBoxLayout()
        self._apercu = QLabel()
        self._apercu.setFixedSize(84, 84)
        haut.addWidget(self._apercu)
        grille = QGridLayout()
        for i, (nom, valeur, fond) in enumerate(presets):
            grille.addWidget(
                _bouton(nom, lambda v=valeur: self._choisir(v), fond),
                i // 4, i % 4)
        haut.addLayout(grille, 1)
        racine.addLayout(haut)

        self._curseurs = []
        self._valeurs = []
        for nom, couleur in (("R", "#e74c3c"), ("V", "#2ecc71"),
                             ("B", "#3498db")):
            ligne = QHBoxLayout()
            etiquette = QLabel(nom)
            etiquette.setFixedWidth(22)
            etiquette.setStyleSheet("font-size: 20px; font-weight: bold;")
            curseur = QSlider(Qt.Orientation.Horizontal)
            curseur.setRange(0, 255)
            curseur.setMinimumHeight(44)
            curseur.setStyleSheet(
                "QSlider::groove:horizontal { height: 16px;"
                " background: #8fa6c4; border-radius: 8px; }"
                f"QSlider::handle:horizontal {{ background: {couleur};"
                " width: 50px; margin: -12px 0; border-radius: 16px; }")
            valeur = QLabel("0")
            valeur.setFixedWidth(44)
            valeur.setAlignment(Qt.AlignmentFlag.AlignRight
                                | Qt.AlignmentFlag.AlignVCenter)
            valeur.setStyleSheet("font-size: 18px; font-weight: bold;")
            curseur.valueChanged.connect(self._maj)
            ligne.addWidget(etiquette)
            ligne.addWidget(curseur, 1)
            ligne.addWidget(valeur)
            racine.addLayout(ligne)
            self._curseurs.append(curseur)
            self._valeurs.append(valeur)

        self.definir(*rvb)

    def rvb(self) -> tuple:
        return tuple(c.value() for c in self._curseurs)

    def definir(self, r: int, v: int, b: int) -> None:
        for curseur, valeur in zip(self._curseurs, (r, v, b)):
            curseur.setValue(valeur)
        self._maj()

    def _choisir(self, valeur) -> None:
        self.definir(*valeur)
        self.preset_choisi.emit()

    def _maj(self, _=None) -> None:
        r, v, b = self.rvb()
        for etiquette, valeur in zip(self._valeurs, (r, v, b)):
            etiquette.setText(str(valeur))
        self._apercu.setStyleSheet(
            f"background: rgb({r},{v},{b}); border: 3px solid #8fa6c4;"
            " border-radius: 12px;")


class _PaveNumerique(QWidget):
    """Pavé 0-9 avec ⌫ et Vider. Au plus `chiffres_max` chiffres."""
    modifie = pyqtSignal()

    def __init__(self, chiffres_max: int = 6):
        super().__init__()
        self._max = chiffres_max
        self._texte = ""
        grille = QGridLayout(self)
        grille.setContentsMargins(0, 0, 0, 0)
        touches = ["1", "2", "3", "4", "5", "6", "7", "8", "9",
                   "⌫", "0", "Vider"]
        for i, touche in enumerate(touches):
            if touche == "⌫":
                b = _bouton(touche, self._effacer)
            elif touche == "Vider":
                b = _bouton(touche, self._vider)
            else:
                b = _bouton(touche, lambda t=touche: self._ajouter(t))
            b.setMinimumHeight(58)
            b.setMinimumWidth(90)
            grille.addWidget(b, i // 3, i % 3)

    def texte(self) -> str:
        return self._texte

    def valeur(self):
        return int(self._texte) if self._texte else None

    def _ajouter(self, chiffre: str) -> None:
        if len(self._texte) < self._max:
            self._texte += chiffre
            self.modifie.emit()

    def _effacer(self) -> None:
        self._texte = self._texte[:-1]
        self.modifie.emit()

    def _vider(self) -> None:
        self._texte = ""
        self.modifie.emit()


class _Courbe(QWidget):
    """Petite courbe des dernières valeurs ADC (échelle fixe 0 à 4095)."""

    def __init__(self, taille: int = 120):
        super().__init__()
        self._points = deque(maxlen=taille)
        self.setMinimumHeight(110)

    def ajouter(self, valeur: int) -> None:
        self._points.append(valeur)
        self.update()

    def vider(self) -> None:
        self._points.clear()
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#08111f"))
        p.setPen(QPen(QColor("#22313f"), 1))
        for quart in (1, 2, 3):
            y = self.height() * quart // 4
            p.drawLine(0, y, self.width(), y)
        if len(self._points) < 2:
            return
        p.setPen(QPen(QColor("#f1c40f"), 2))
        pas = self.width() / (self._points.maxlen - 1)
        x0 = self.width() - pas * (len(self._points) - 1)
        precedent = None
        for i, valeur in enumerate(self._points):
            x = x0 + i * pas
            y = (self.height() - 3) * (1 - min(valeur, ADC_ECHELLE) / ADC_ECHELLE) + 1
            if precedent is not None:
                p.drawLine(int(precedent[0]), int(precedent[1]), int(x), int(y))
            precedent = (x, y)


# Couleurs prédéfinies : (nom, (R, V, B), fond du bouton)
PRESETS_PLACES = [
    ("Vert", (0, 255, 0), "#239b56"), ("Bleu", (0, 0, 255), "#2f80ed"),
    ("Rouge", (255, 0, 0), "#c0392b"), ("Orange", (255, 165, 0), "#d68910"),
    ("Jaune", (255, 255, 0), "#9a7d0a"), ("Blanc", (255, 255, 255), "#7f8c8d"),
    ("Violet", (160, 32, 240), "#8e44ad"), ("Éteint", (0, 0, 0), "#34495e"),
]
PRESETS_ECLAIRAGE = [
    ("Éteint", (0, 0, 0), "#34495e"), ("25 %", (64, 64, 64), "#7f8c8d"),
    ("50 %", (128, 128, 128), "#95a5a6"), ("100 %", (255, 255, 255), "#bdc3c7"),
    ("Rouge", (255, 0, 0), "#c0392b"), ("Vert", (0, 255, 0), "#239b56"),
    ("Bleu", (0, 0, 255), "#2f80ed"), ("Orange", (255, 165, 0), "#d68910"),
]


def _style_place(rvb: tuple, coche: bool) -> str:
    r, v, b = rvb
    fond = f"rgb({r},{v},{b})" if any(rvb) else "#1c2128"
    texte = "#000000" if 0.299 * r + 0.587 * v + 0.114 * b > 140 else "#ffffff"
    bord = "#ffffff" if coche else "#4a545f"
    epaisseur = 6 if coche else 2
    return (f"QPushButton {{ background: {fond}; color: {texte};"
            f" border: {epaisseur}px solid {bord}; border-radius: 12px;"
            " font-size: 20px; font-weight: bold; }")


# =============================================================================
# Page
# =============================================================================
class PageCan(QWidget):
    retour_demande = pyqtSignal()

    def __init__(self, interface: str = CAN_INTERFACE, canal: str = CAN_CANAL):
        super().__init__()
        self._interface = interface
        self._canal = canal
        self._bus = None
        self._sequence = 0
        self._compteur_hb = 0
        self._attentes = {}      # séquence -> {"lot": ..., "attendus": {...}}
        self._vus = {}           # ID heartbeat -> (instant, compteur, état)
        self._hb_autre = float("-inf")   # dernier 0x040 d'un autre programme
        self._ouverture = 0.0
        self._couleurs_places = {n: (0, 0, 0) for n in range(1, 15)}
        self._carte = CARTE_INITIALE
        self._adc = {"derniere": None, "instant": None, "min": None,
                     "max": None, "nb": 0}

        self.setObjectName("can")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE_PAGE)

        self._timer_rx = QTimer(self)
        self._timer_rx.timeout.connect(self._recevoir)
        self._timer_hb = QTimer(self)
        self._timer_hb.timeout.connect(self._envoyer_heartbeat)

        racine = QVBoxLayout(self)

        # --- Haut : retour, état du bus, cartes STM32 ---
        haut = QHBoxLayout()
        haut.addWidget(_bouton("← Retour", self.retour_demande.emit, "#2f80ed"))
        self._etat_bus = QLabel("")
        haut.addWidget(self._etat_bus, 1)
        racine.addLayout(haut)

        cartes = QHBoxLayout()
        self._labels_stm = {}
        for can_id in HEARTBEATS_STM:
            label = QLabel()
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._labels_stm[can_id] = label
            cartes.addWidget(label, 1)
        racine.addLayout(cartes)

        # --- Gauche : sections ---
        self._pile = QStackedWidget()
        sections = [("Liaison", self._construire_liaison()),
                    ("DEL", self._construire_del()),
                    ("Lumière", self._construire_lumiere()),
                    ("Billet", self._construire_billet()),
                    ("Trame libre", self._construire_trame_libre())]

        navigation = QHBoxLayout()
        self._groupe_nav = QButtonGroup(self)
        self._groupe_nav.setExclusive(True)
        for i, (nom, contenu) in enumerate(sections):
            b = QPushButton(nom)
            b.setCheckable(True)
            b.setMinimumHeight(48)
            b.setStyleSheet(
                "QPushButton { background: #34495e; color: white;"
                " font-size: 17px; font-weight: bold; border-radius: 12px; }"
                "QPushButton:checked { background: #2f80ed; }")
            self._groupe_nav.addButton(b, i)
            navigation.addWidget(b)
            self._pile.addWidget(_defilable(contenu))
        self._groupe_nav.idClicked.connect(self._pile.setCurrentIndex)
        self._groupe_nav.button(1).setChecked(True)     # ouvre sur « DEL »
        self._pile.setCurrentIndex(1)

        self._reponse = QLabel("Dernière commande : -")
        self._reponse.setWordWrap(True)
        self._reponse.setMinimumHeight(60)
        self._reponse.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._reponse.setStyleSheet(
            "background: #0a1322; border-radius: 10px; padding: 6px;"
            " font-size: 15px;")

        gauche = QVBoxLayout()
        gauche.addLayout(navigation)
        gauche.addWidget(self._pile, 1)
        gauche.addWidget(self._reponse)

        # --- Droite : journal ---
        self._journal = QPlainTextEdit()
        self._journal.setReadOnly(True)
        self._journal.setMaximumBlockCount(300)
        self._journal.setStyleSheet(
            "background: #08111f; color: #e8eef7; font-family: monospace;"
            " font-size: 13px;")
        self._masquer = QCheckBox("Masquer heartbeats et luminosité")
        self._masquer.setChecked(True)

        droite = QVBoxLayout()
        droite.addWidget(self._masquer)
        droite.addWidget(self._journal, 1)
        droite.addWidget(_bouton("Effacer le journal", self._journal.clear))

        corps = QHBoxLayout()
        corps.addLayout(gauche, 3)
        corps.addLayout(droite, 2)
        racine.addLayout(corps, 1)

        self._rafraichir_cartes()
        self._maj_pave()

    # =========================================================================
    # Construction des sections
    # =========================================================================
    def _construire_liaison(self) -> QWidget:
        page = QWidget()
        c = QVBoxLayout(page)
        c.addWidget(_titre_section("Liaison"))
        self._case_hb = QCheckBox("Heartbeat RPi automatique (500 ms)")
        self._case_hb.toggled.connect(self._basculer_heartbeat)
        c.addWidget(self._case_hb)
        ligne = QHBoxLayout()
        ligne.addWidget(_bouton("ARRÊT", self._arret, "#c0392b"))
        ligne.addWidget(_bouton("Réarmer", self._rearmer, "#239b56"))
        ligne.addWidget(_bouton("Synchro", self._synchro))
        c.addLayout(ligne)
        c.addStretch(1)
        return page

    def _construire_del(self) -> QWidget:
        page = QWidget()
        c = QVBoxLayout(page)

        # --- Choix de la carte ---
        c.addWidget(_titre_section("Carte à tester"))
        choix = QHBoxLayout()
        self._groupe_carte = QButtonGroup(self)
        self._groupe_carte.setExclusive(True)
        self._boutons_carte = {}
        for nom in CARTES:
            b = QPushButton(nom)
            b.setCheckable(True)
            b.setMinimumHeight(52)
            b.setStyleSheet(
                "QPushButton { background: #34495e; color: white;"
                " font-size: 20px; font-weight: bold; border-radius: 12px; }"
                "QPushButton:checked { background: #8e44ad; }")
            self._groupe_carte.addButton(b)
            self._boutons_carte[nom] = b
            b.clicked.connect(lambda _=False, n=nom: self._choisir_carte(n))
            choix.addWidget(b)
        c.addLayout(choix)

        # --- Places (DEL paires) : cachées pour le Haut ---
        self._groupe_places = QWidget()
        g = QVBoxLayout(self._groupe_places)
        g.setContentsMargins(0, 0, 0, 0)
        self._titre_places = _titre_section("")
        g.addWidget(self._titre_places)

        rangee = QHBoxLayout()
        self._boutons_place = {}
        for n in range(1, 15):
            b = QPushButton(f"P{n}")
            b.setCheckable(True)
            b.setMinimumHeight(56)
            b.toggled.connect(lambda _=False, n=n: self._styler_place(n))
            self._boutons_place[n] = b
            rangee.addWidget(b)
            self._styler_place(n)
        g.addLayout(rangee)

        selection = QHBoxLayout()
        selection.addWidget(_bouton("Toutes", lambda: self._cocher_places(True)))
        selection.addWidget(_bouton("Aucune", lambda: self._cocher_places(False)))
        self._case_clignote = QCheckBox("Clignotant 1 Hz")
        self._case_clignote.setStyleSheet("font-size: 18px; font-weight: bold;")
        selection.addWidget(self._case_clignote)
        g.addLayout(selection)

        self._couleur_place = _SelecteurCouleur(PRESETS_PLACES)
        self._couleur_place.preset_choisi.connect(self._appliquer_places)
        g.addWidget(self._couleur_place)
        g.addWidget(_bouton("Appliquer aux places cochées",
                            self._appliquer_places, "#239b56"))
        g.addWidget(_note("Le fond d'un bouton Pn = dernière couleur envoyée "
                          "à cette place."))
        c.addWidget(self._groupe_places)

        # --- Éclairage (DEL impaires) ---
        c.addSpacing(10)
        self._titre_eclairage = _titre_section("")
        c.addWidget(self._titre_eclairage)
        self._couleur_eclairage = _SelecteurCouleur(PRESETS_ECLAIRAGE,
                                                    (255, 255, 255))
        self._couleur_eclairage.preset_choisi.connect(self._appliquer_eclairage)
        c.addWidget(self._couleur_eclairage)
        c.addWidget(_bouton("Appliquer à l'éclairage",
                            self._appliquer_eclairage, "#239b56"))
        self._note_carte = _note("")
        c.addWidget(self._note_carte)

        c.addSpacing(10)
        self._bouton_eteindre = _bouton("", self._tout_eteindre, "#c0392b")
        c.addWidget(self._bouton_eteindre)
        c.addStretch(1)

        self._choisir_carte(CARTE_INITIALE)
        return page

    def _construire_lumiere(self) -> QWidget:
        page = QWidget()
        c = QVBoxLayout(page)
        c.addWidget(_titre_section("Capteur de luminosité (T01) — ADC brut"))

        self._adc_valeur = QLabel("-")
        self._adc_valeur.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._adc_valeur.setStyleSheet("font-size: 64px; font-weight: bold;")
        c.addWidget(self._adc_valeur)

        self._adc_barre = QProgressBar()
        self._adc_barre.setRange(0, ADC_ECHELLE)
        self._adc_barre.setTextVisible(False)
        self._adc_barre.setFixedHeight(26)
        self._adc_barre.setStyleSheet(
            "QProgressBar { background: #08111f; border-radius: 8px; }"
            "QProgressBar::chunk { background: #f1c40f; border-radius: 8px; }")
        c.addWidget(self._adc_barre)

        self._adc_detail = QLabel("En attente d'une trame LUMINOSITE_ETAT "
                                  "(0x320)…")
        self._adc_detail.setWordWrap(True)
        self._adc_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._adc_detail.setStyleSheet("font-size: 16px;")
        c.addWidget(self._adc_detail)

        self._adc_courbe = _Courbe()
        c.addWidget(self._adc_courbe)

        ligne = QHBoxLayout()
        ligne.addWidget(_bouton("Demander une mesure (synchro)", self._synchro))
        ligne.addWidget(_bouton("Remettre min/max à zéro", self._adc_reset))
        c.addLayout(ligne)
        c.addStretch(1)
        return page

    def _construire_billet(self) -> QWidget:
        page = QWidget()
        c = QVBoxLayout(page)
        c.addWidget(_titre_section("Impression d'un billet (T05)"))

        corps = QHBoxLayout()
        self._pave = _PaveNumerique(6)
        self._pave.modifie.connect(self._maj_pave)
        corps.addWidget(self._pave)

        droite = QVBoxLayout()
        self._affiche_numero = QLabel()
        self._affiche_numero.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._affiche_numero.setStyleSheet(
            "font-size: 46px; font-weight: bold; background: #08111f;"
            " border-radius: 12px; padding: 8px;")
        droite.addWidget(self._affiche_numero)
        rangee_place = QHBoxLayout()
        rangee_place.addWidget(_bouton("−", lambda: self._changer_place(-1)))
        self._affiche_place = QLabel()
        self._affiche_place.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._affiche_place.setStyleSheet("font-size: 24px; font-weight: bold;")
        rangee_place.addWidget(self._affiche_place, 1)
        rangee_place.addWidget(_bouton("+", lambda: self._changer_place(1)))
        droite.addLayout(rangee_place)
        self._place_billet = 1
        self._changer_place(0)
        droite.addWidget(_note(
            "Numéro de transaction (6 chiffres max) et place (1 à 14, validée "
            "par la Borne mais non imprimée). Le code-barres est fait par la "
            "Borne à partir du numéro; la date est celle du Raspberry Pi."))
        self._bouton_imprimer = _bouton("Imprimer le billet", self._imprimer,
                                        "#239b56")
        self._bouton_imprimer.setMinimumHeight(70)
        droite.addWidget(self._bouton_imprimer)
        droite.addStretch(1)
        corps.addLayout(droite, 1)
        c.addLayout(corps)
        c.addStretch(1)
        return page

    def _construire_trame_libre(self) -> QWidget:
        page = QWidget()
        c = QVBoxLayout(page)
        c.addWidget(_titre_section("Trame libre (hexadécimal)"))
        self._clavier = _ClavierHex(self._trame_libre)
        c.addWidget(self._clavier)
        c.addStretch(1)
        return page

    # =========================================================================
    # Ouverture / fermeture avec la page
    # =========================================================================
    def showEvent(self, event):
        super().showEvent(event)
        if self._bus is None:
            self._vus.clear()
            try:
                self._bus = can.Bus(interface=self._interface,
                                    channel=self._canal)
                self._etat_bus.setText(f"Bus {self._canal} ouvert")
            except Exception as e:
                self._etat_bus.setText(f"Erreur d'ouverture {self._canal} : {e}")
        self._timer_rx.start(50)
        self._ouverture = time.monotonic()
        self._hb_autre = float("-inf")
        self._case_hb.setChecked(True)      # démarre le heartbeat tout seul

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer_rx.stop()
        self._case_hb.setChecked(False)
        if self._bus is not None:
            self._bus.shutdown()
            self._bus = None

    # =========================================================================
    # Réception
    # =========================================================================
    def _recevoir(self):
        if self._bus is not None:
            try:
                for _ in range(100):      # borné : l'interface reste réactive
                    message = self._bus.recv(timeout=0)
                    if message is None:
                        break
                    self._traiter(message)
            except (can.CanError, OSError) as e:
                self._etat_bus.setText(f"Erreur de réception : {e}")
        self._rafraichir_cartes()
        self._rafraichir_age_adc()

    def _traiter(self, message):
        if (message.is_extended_id or message.is_error_frame
                or message.is_remote_frame):
            return
        can_id, d = message.arbitration_id, bytes(message.data)

        if can_id == HEARTBEAT_RPI:       # nos propres trames ne reviennent pas
            self._hb_autre = time.monotonic()

        if can_id in HEARTBEATS_STM and len(d) == 2:
            self._vus[can_id] = (time.monotonic(), d[0], d[1])
        elif can_id == LUMINOSITE_ETAT and len(d) == 2:
            self._maj_adc(d)

        attente = self._attentes.get(d[0]) if d else None
        if attente is not None and can_id in attente["attendus"]:
            lot = attente["lot"]
            lot["recues"] += 1
            lot["lignes"].append(
                f"{NOMS.get(can_id, hex(can_id))} : {decoder(can_id, d)}")
            self._reponse.setText(self._texte_lot(lot, final=False))

        bavarde = (can_id in HEARTBEATS_STM or can_id == HEARTBEAT_RPI
                   or can_id == LUMINOSITE_ETAT)
        if not (bavarde and self._masquer.isChecked()):
            self._noter("RX", can_id, d)

    def _rafraichir_cartes(self):
        maintenant = time.monotonic()
        for can_id, nom in HEARTBEATS_STM.items():
            vu = self._vus.get(can_id)
            if vu and maintenant - vu[0] <= DELAI_PERTE_S:
                texte = f"{nom} : {ETATS_STM.get(vu[2], '?')} ({vu[1]})"
                fond = "#239b56" if vu[2] in (1, 2) else "#d68910"
            else:
                texte, fond = f"{nom} : absent", "#34495e"
            label = self._labels_stm[can_id]
            if label.text() != texte:
                label.setText(texte)
                label.setStyleSheet(
                    f"background: {fond}; border-radius: 10px; padding: 8px;"
                    " font-weight: bold;")

    # =========================================================================
    # Luminosité
    # =========================================================================
    def _maj_adc(self, d: bytes) -> None:
        valeur = lire_adc(d)
        a = self._adc
        a["derniere"], a["instant"] = valeur, time.monotonic()
        a["min"] = valeur if a["min"] is None else min(a["min"], valeur)
        a["max"] = valeur if a["max"] is None else max(a["max"], valeur)
        a["nb"] += 1

        self._adc_valeur.setText(f"{valeur}")
        self._adc_barre.setValue(min(valeur, ADC_ECHELLE))
        self._adc_courbe.ajouter(valeur)

        texte = (f"Capteur ≈ {volts_capteur(valeur):.2f} V sur "
                 f"{CAPTEUR_VMAX:.0f} V "
                 f"({valeur / ADC_ECHELLE * 100:.1f} % de l'échelle)\n"
                 f"Broche ADC : {volts_entree_adc(valeur):.2f} V "
                 f"(max {ADC_V_ENTREE_MAX:.1f} V ≈ ADC {ADC_ECHELLE}, "
                 f"réf. {ADC_VREF:.1f} V)\n"
                 f"min {a['min']}   max {a['max']}   trames : {a['nb']}   "
                 f"octets : {d.hex(' ').upper()}")
        if valeur > ADC_ECHELLE:
            texte += "\nAu-dessus de l'échelle théorique : diviseur ou réf. à vérifier"
        self._adc_detail.setText(texte)

    def _rafraichir_age_adc(self) -> None:
        instant = self._adc["instant"]
        if instant is None:
            return
        age = time.monotonic() - instant
        if age > 2.0:
            self._adc_valeur.setStyleSheet(
                "font-size: 64px; font-weight: bold; color: #7f8c8d;")
        else:
            self._adc_valeur.setStyleSheet("font-size: 64px; font-weight: bold;")

    def _adc_reset(self) -> None:
        self._adc.update(min=self._adc["derniere"], max=self._adc["derniere"],
                         nb=0)
        self._adc_courbe.vider()

    # =========================================================================
    # Envoi
    # =========================================================================
    def _noter(self, sens: str, can_id: int, d: bytes):
        self._journal.appendPlainText(
            f"{time.strftime('%H:%M:%S')} {sens} {can_id:03X} "
            f"[{len(d)}] {d.hex(' ').upper()}  "
            f"{NOMS.get(can_id, '?')}  {decoder(can_id, d)}")

    def _envoyer(self, can_id: int, data, noter: bool = True) -> bool:
        if self._bus is None:
            self._etat_bus.setText("Bus non ouvert : rien n'a été envoyé")
            return False
        try:
            self._bus.send(can.Message(arbitration_id=can_id, data=data,
                                       is_extended_id=False))
        except (can.CanError, OSError) as e:
            self._etat_bus.setText(f"Erreur d'envoi : {e}")
            return False
        if noter:
            self._noter("TX", can_id, bytes(data))
        return True

    # --- Commandes avec séquence et accusé (une seule ou en groupe) ---------
    def _lancer(self, nom: str, elements: list,
                delai: int = DELAI_REPONSE_MS) -> None:
        """Envoie chaque élément avec sa propre séquence et compte les accusés.

        element = {"id": ID, "suite": [octets après la séquence],
                   "attendus": {ID des accusés},
                   "accuses": nombre d'accusés attendus (1 par défaut),
                   "plus": [(ID, suite), ...]   # trames supplémentaires de
                                                # même séquence (optionnel)}
        """
        if not elements:
            return
        lot = {"nom": nom,
               "total": sum(e.get("accuses", 1) for e in elements),
               "recues": 0,
               "lignes": [], "seqs": [], "echecs": 0}
        for i, element in enumerate(elements):
            QTimer.singleShot(i * PAUSE_LOT_MS,
                              lambda e=element: self._envoyer_element(lot, e))
        pause = (len(elements) - 1) * PAUSE_LOT_MS
        QTimer.singleShot(pause + delai, lambda: self._bilan(lot, delai))
        self._reponse.setText(self._texte_lot(lot, final=False))

    def _envoyer_element(self, lot: dict, element: dict) -> None:
        self._sequence = (self._sequence + 1) % 255     # 0xFF est réservé
        sequence = self._sequence
        self._attentes[sequence] = {"lot": lot, "attendus": element["attendus"]}
        lot["seqs"].append(sequence)
        ok = self._envoyer(element["id"], [sequence] + element["suite"])
        for can_id, suite in element.get("plus", ()):
            ok = self._envoyer(can_id, [sequence] + suite) and ok
        if not ok:
            lot["echecs"] += 1

    def _bilan(self, lot: dict, delai: int) -> None:
        self._reponse.setText(self._texte_lot(lot, final=True, delai=delai))
        for sequence in lot["seqs"]:
            if self._attentes.get(sequence, {}).get("lot") is lot:
                del self._attentes[sequence]

    @staticmethod
    def _texte_lot(lot: dict, final: bool, delai: int = 0) -> str:
        texte = f"{lot['nom']} : {lot['recues']}/{lot['total']} accusé(s)"
        if final and lot["recues"] == 0:
            texte += f" — AUCUNE RÉPONSE après {delai} ms"
        elif final and lot["recues"] < lot["total"]:
            texte += f" — {lot['total'] - lot['recues']} MANQUANT(S)"
        elif not final and lot["recues"] < lot["total"]:
            texte += " (en attente…)"
        if lot["echecs"]:
            texte += f" — {lot['echecs']} envoi(s) échoué(s)"
        if lot["lignes"]:
            texte += "\n" + "\n".join(lot["lignes"][-4:])
        return texte

    # --- Liaison -------------------------------------------------------------
    def _basculer_heartbeat(self, actif: bool):
        if actif:
            self._timer_hb.start(500)
        else:
            self._timer_hb.stop()

    def _envoyer_heartbeat(self):
        maintenant = time.monotonic()
        if maintenant - self._ouverture < 0.9:
            return          # on écoute d'abord si quelqu'un l'envoie déjà
        if maintenant - self._hb_autre <= DELAI_PERTE_S:
            self._case_hb.setText("Heartbeat RPi : envoyé par un autre programme")
            return
        self._case_hb.setText("Heartbeat RPi automatique (500 ms)")
        self._envoyer(HEARTBEAT_RPI, [self._compteur_hb, 1],
                      noter=not self._masquer.isChecked())
        self._compteur_hb = (self._compteur_hb + 1) % 256

    def _arret(self):
        self._envoyer(ARRET_RPI, [0x01, 6, 0])

    def _rearmer(self):
        self._lancer("Réarmement",
                     [{"id": REARMEMENT_CMD, "suite": [0x01],
                       "attendus": REPONSES_REARMEMENT}])

    def _synchro(self):
        self._envoyer(SYNCHRO_CMD, [0x01])      # 0x01 = capteurs

    # --- DEL -----------------------------------------------------------------
    def _choisir_carte(self, nom: str) -> None:
        """Adapte l'onglet DEL à la carte : places, niveau, accusés, textes."""
        self._carte = nom
        carte = CARTES[nom]
        places = carte["places"]
        self._boutons_carte[nom].setChecked(True)

        for n, b in self._boutons_place.items():
            b.setVisible(n in places)
            b.setChecked(False)
        if len(places):
            self._boutons_place[places[0]].setChecked(True)
            self._titre_places.setText(
                f"Places {places[0]} à {places[-1]} (DEL paires 2 à 14, "
                f"dessus de la plaque)")
        self._groupe_places.setVisible(len(places) > 0)

        self._titre_eclairage.setText(
            f"Éclairage (DEL impaires 1 à 15, dessous de la plaque, "
            f"niveau {carte['niveau']})")
        if len(places):
            self._note_carte.setText(
                "Les 8 DEL impaires forment un seul groupe : le protocole "
                "(ECLAIRAGE_CMD) donne une seule couleur par niveau.")
            self._bouton_eteindre.setText("Tout éteindre (15 DEL)")
        else:
            self._note_carte.setText(
                "Le Haut n'a aucune place. Seul son éclairage (niveau 2) est "
                "commandable; les DEL paires font un arc-en-ciel de "
                "décoration qui ne se commande pas par CAN.")
            self._bouton_eteindre.setText("Éteindre l'éclairage")

    def _styler_place(self, n: int) -> None:
        b = self._boutons_place[n]
        b.setStyleSheet(_style_place(self._couleurs_places[n], b.isChecked()))

    def _cocher_places(self, coche: bool) -> None:
        for n in CARTES[self._carte]["places"]:
            self._boutons_place[n].setChecked(coche)

    def _elements_place(self, n: int, rvb: tuple, mode: int) -> dict:
        return {"id": DEL_PLACE_CMD, "suite": [n, *rvb, mode],
                "attendus": CARTES[self._carte]["accuse_del"]}

    def _elements_eclairage(self, rvb: tuple) -> dict:
        carte = CARTES[self._carte]
        return {"id": ECLAIRAGE_CMD, "suite": [carte["niveau"], *rvb],
                "attendus": carte["accuse_eclairage"]}

    def _appliquer_places(self) -> None:
        cochees = [n for n in CARTES[self._carte]["places"]
                   if self._boutons_place[n].isChecked()]
        if not cochees:
            self._reponse.setText("Coche au moins une place.")
            return
        rvb = self._couleur_place.rvb()
        mode = 1 if self._case_clignote.isChecked() else 0
        for n in cochees:
            self._couleurs_places[n] = rvb
            self._styler_place(n)
        noms = ", ".join(f"P{n}" for n in cochees)
        self._lancer(f"DEL {self._carte} {noms}",
                     [self._elements_place(n, rvb, mode) for n in cochees])

    def _appliquer_eclairage(self) -> None:
        rvb = self._couleur_eclairage.rvb()
        niveau = CARTES[self._carte]["niveau"]
        self._lancer(f"Éclairage {self._carte} (niveau {niveau})",
                     [self._elements_eclairage(rvb)])

    def _tout_eteindre(self) -> None:
        eteint = (0, 0, 0)
        elements = []
        for n in CARTES[self._carte]["places"]:
            self._couleurs_places[n] = eteint
            self._styler_place(n)
            elements.append(self._elements_place(n, eteint, 0))
        elements.append(self._elements_eclairage(eteint))
        self._lancer(f"Tout éteindre {self._carte}", elements)

    # --- Billet --------------------------------------------------------------
    def _maj_pave(self) -> None:
        texte = self._pave.texte()
        self._affiche_numero.setText(texte.rjust(6, "0") if texte else "- - - - - -")

    def _changer_place(self, delta: int) -> None:
        self._place_billet = max(1, min(14, self._place_billet + delta))
        self._affiche_place.setText(f"Place {self._place_billet}")

    def _imprimer(self) -> None:
        numero = self._pave.valeur()
        if numero is None:
            self._reponse.setText("Entre un numéro avec le pavé avant d'imprimer.")
            return
        maintenant = datetime.now()
        self._lancer(
            f"Billet n° {numero:06d}",
            [{"id": IMPRESSION_CMD,
              "suite": suite_impression_cmd(numero, self._place_billet),
              "plus": [(IMPRESSION_DATE, suite_impression_date(maintenant))],
              "attendus": ACCUSE_IMPRESSION,
              "accuses": 2}],      # « validée » puis « envoyée sur UART »
            delai=DELAI_IMPRESSION_MS)

    # --- Trame libre ---------------------------------------------------------
    def _trame_libre(self):
        try:
            can_id = int(self._clavier.saisie["id"], 16)
            data = bytes.fromhex(self._clavier.saisie["data"])
            if not 0 <= can_id <= 0x7FF or len(data) > 8:
                raise ValueError
        except ValueError:
            self._etat_bus.setText("Trame invalide : ID 000-7FF, 0 à 8 octets")
            return
        self._envoyer(can_id, data)


def creer_bouton_page_can(interface) -> QPushButton:
    """Bouton qui enregistre la page CAN dans l'interface et l'affiche."""
    page_can = None

    def ouvrir():
        nonlocal page_can
        if page_can is None:
            page_can = PageCan()
            page_can.retour_demande.connect(
                lambda: interface.afficher_page("test"))
            interface.enregistrer_page("can", page_can)
        interface.afficher_page("can")

    bouton = QPushButton("Test CAN (STM32)")
    bouton.setStyleSheet("""
        QPushButton { background: #8e44ad; color: white; font-size: 22px;
                      font-weight: bold; border-radius: 16px; padding: 14px; }
        QPushButton:pressed { background: #6c3483; }""")
    bouton.clicked.connect(ouvrir)
    return bouton