"""3e page de test : dialogue CAN avec les STM32 (réception et envoi).

La page ouvre SA PROPRE connexion sur can0, seulement pendant qu'elle est
affichée. Avec SocketCAN, chaque connexion reçoit sa copie des trames : la
page ne vole donc rien au service principal, et elle fonctionne même si
SIMULER_CAN = True dans config.py.
"""
import time

import can
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QPlainTextEdit, QPushButton,
                             QScrollArea, QSpinBox, QStackedWidget,
                             QVBoxLayout, QWidget)

CAN_INTERFACE = "socketcan"
CAN_CANAL = "can0"

# Identifiants (mêmes valeurs que protocole_can.h)
ARRET_RPI = 0x004
HEARTBEAT_RPI = 0x040
REARMEMENT_CMD = 0x050
SYNCHRO_CMD = 0x080
ECLAIRAGE_CMD = 0x130
LUMINOSITE_ETAT = 0x320
DEL_PLACE_CMD = 0x340

HEARTBEATS_STM = {0x041: "HAUT", 0x042: "BAS", 0x043: "BORNE"}
ETATS_STM = {0: "INITIALISATION", 1: "PRÊT", 2: "OCCUPÉ",
             3: "VERROUILLÉ", 4: "DÉFAUT"}
REPONSES_REARMEMENT = {0x051, 0x052, 0x053}
ACCUSES_DEL = {0x341, 0x342}
ACCUSES_ECLAIRAGE = {0x350, 0x351, 0x352}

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

DELAI_REPONSE_MS = 500
DELAI_PERTE_S = 1.5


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
    label.setStyleSheet("font-size: 20px; font-weight: bold; color: #8fa6c4;")
    return label

class _Selecteur(QWidget):
    """Choix d'un nombre avec les boutons − et + (remplace QSpinBox)."""

    def __init__(self, prefixe: str, mini: int, maxi: int):
        super().__init__()
        self._prefixe, self._mini, self._maxi = prefixe, mini, maxi
        self._valeur = mini

        moins = _bouton("−", lambda: self._changer(-1))
        plus = _bouton("+", lambda: self._changer(1))
        moins.setFixedWidth(90)
        plus.setFixedWidth(90)
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet("font-size: 22px; font-weight: bold;")

        ligne = QHBoxLayout(self)
        ligne.setContentsMargins(0, 0, 0, 0)
        ligne.addWidget(moins)
        ligne.addWidget(self._label, 1)
        ligne.addWidget(plus)
        self._afficher()

    def value(self) -> int:
        return self._valeur

    def _changer(self, delta: int) -> None:
        self._valeur = max(self._mini, min(self._maxi, self._valeur + delta))
        self._afficher()

    def _afficher(self) -> None:
        self._label.setText(f"{self._prefixe}{self._valeur}")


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
    elif can_id == LUMINOSITE_ETAT and len(d) == 2:
        # Ordre des octets non confirmé : on montre les deux lectures
        return (f"MSB d'abord {int.from_bytes(d, 'big')} / "
                f"LSB d'abord {int.from_bytes(d, 'little')}")
    return ""


class PageCan(QWidget):
    retour_demande = pyqtSignal()

    def __init__(self, interface: str = CAN_INTERFACE, canal: str = CAN_CANAL):
        super().__init__()
        self._interface = interface
        self._canal = canal
        self._bus = None
        self._sequence = 0
        self._compteur_hb = 0
        self._attentes = {}      # séquence -> [nom, IDs attendus, réponses]
        self._vus = {}           # ID heartbeat -> (instant, compteur, état)
        self._hb_autre = float("-inf")   # dernier 0x040 d'un autre programme
        self._ouverture = 0.0

        self.setObjectName("can")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._timer_rx = QTimer(self)
        self._timer_rx.timeout.connect(self._recevoir)
        self._timer_hb = QTimer(self)
        self._timer_hb.timeout.connect(self._envoyer_heartbeat)

        racine = QVBoxLayout(self)

        # --- Haut : retour et état ---
        haut = QHBoxLayout()
        haut.addWidget(_bouton("← Retour", self.retour_demande.emit, "#2f80ed"))
        self._etat_bus = QLabel("")
        haut.addWidget(self._etat_bus, 1)
        racine.addLayout(haut)

        cartes = QHBoxLayout()
        self._labels_stm = {}
        for can_id, nom in HEARTBEATS_STM.items():
            label = QLabel()
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._labels_stm[can_id] = label
            cartes.addWidget(label, 1)
        racine.addLayout(cartes)

        self._luminosite = QLabel("Luminosité : -")
        self._reponse = QLabel("Dernière commande : -")
        racine.addWidget(self._luminosite)
        racine.addWidget(self._reponse)

        # --- Gauche : commandes (défilables) ---
        commandes = QWidget()
        commandes.setObjectName("commandes")
        c = QVBoxLayout(commandes)

        c.addWidget(_titre_section("Liaison"))
        self._case_hb = QCheckBox("Heartbeat RPi automatique (500 ms)")
        self._case_hb.toggled.connect(self._basculer_heartbeat)
        c.addWidget(self._case_hb)
        ligne = QHBoxLayout()
        ligne.addWidget(_bouton("ARRÊT", self._arret, "#c0392b"))
        ligne.addWidget(_bouton("Réarmer", self._rearmer, "#239b56"))
        ligne.addWidget(_bouton("Synchro", self._synchro))
        c.addLayout(ligne)

        c.addWidget(_titre_section("DEL d'une place"))
        self._place = _Selecteur("Place ", 1, 14)
        c.addWidget(self._place)
        couleurs = [("Vert", (0, 255, 0, 0), "#239b56"),
                    ("Bleu", (0, 0, 255, 0), "#2f80ed"),
                    ("Rouge", (255, 0, 0, 0), "#c0392b"),
                    ("Orange", (255, 165, 0, 0), "#d68910"),
                    ("Jaune clign.", (255, 255, 0, 1), "#9a7d0a"),
                    ("Éteint", (0, 0, 0, 0), "#34495e")]
        grille = QGridLayout()
        for i, (nom, rvbm, fond) in enumerate(couleurs):
            grille.addWidget(
                _bouton(nom, lambda v=rvbm: self._del_place(v), fond),
                i // 3, i % 3)
        c.addLayout(grille)

        c.addWidget(_titre_section("Éclairage blanc"))
        self._niveau = _Selecteur("Niveau ", 0, 2)
        c.addWidget(self._niveau)
        c.addWidget(self._niveau)
        ligne = QHBoxLayout()
        for nom, v in (("0", 0), ("25 %", 64), ("50 %", 128), ("100 %", 255)):
            ligne.addWidget(_bouton(nom, lambda v=v: self._eclairage(v)))
        c.addLayout(ligne)

        c.addWidget(_titre_section("Trame libre (hexadécimal)"))
        self._clavier = _ClavierHex(self._trame_libre)
        c.addWidget(self._clavier)
        ligne.addWidget(_bouton("Envoyer", self._trame_libre))
        c.addLayout(ligne)
        c.addStretch(1)

        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setWidget(commandes)

        # --- Droite : journal ---
        self._journal = QPlainTextEdit()
        self._journal.setReadOnly(True)
        self._journal.setMaximumBlockCount(300)
        self._journal.setStyleSheet(
            "background: #08111f; color: #e8eef7; font-family: monospace;"
            " font-size: 14px;")
        self._masquer = QCheckBox("Masquer heartbeats et luminosité")
        self._masquer.setChecked(True)

        droite = QVBoxLayout()
        droite.addWidget(self._masquer)
        droite.addWidget(self._journal, 1)
        droite.addWidget(_bouton("Effacer le journal", self._journal.clear))

        corps = QHBoxLayout()
        corps.addWidget(defilement, 1)
        corps.addLayout(droite, 1)
        racine.addLayout(corps, 1)

        self._rafraichir_cartes()

    # --- Ouverture / fermeture avec la page ---------------------------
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

    # --- Réception ----------------------------------------------------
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

    def _traiter(self, message):
        if (message.is_extended_id or message.is_error_frame
                or message.is_remote_frame):
            return
        can_id, d = message.arbitration_id, bytes(message.data)

        if can_id == HEARTBEAT_RPI:       # nos propres trames ne reviennent pas
            self._hb_autre = time.monotonic()

        if can_id in HEARTBEATS_STM and len(d) == 2:
            self._vus[can_id] = (time.monotonic(), d[0], d[1])
        elif can_id == LUMINOSITE_ETAT:
            self._luminosite.setText(f"Luminosité : {decoder(can_id, d)}")

        if d and d[0] in self._attentes:
            attente = self._attentes[d[0]]
            if can_id in attente[1]:
                attente[2].append(f"{NOMS[can_id]} : {decoder(can_id, d)}")
                self._reponse.setText(
                    f"{attente[0]} → " + "\n".join(attente[2]))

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

    # --- Envoi --------------------------------------------------------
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

    def _commande(self, nom: str, can_id: int, suite: list, attendus: set):
        """Envoie [séquence] + suite et vérifie qu'une réponse arrive."""
        self._sequence = (self._sequence + 1) % 255     # 0xFF est réservé
        sequence = self._sequence
        attente = [nom, attendus, []]
        self._attentes[sequence] = attente
        if not self._envoyer(can_id, [sequence] + suite):
            return
        self._reponse.setText(f"{nom} (séq {sequence}) : en attente…")
        QTimer.singleShot(DELAI_REPONSE_MS,
                          lambda: self._verifier(sequence, attente))

    def _verifier(self, sequence: int, attente: list):
        if not attente[2]:
            self._reponse.setText(
                f"{attente[0]} (séq {sequence}) : AUCUNE RÉPONSE "
                f"après {DELAI_REPONSE_MS} ms")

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
        self._commande("Réarmement", REARMEMENT_CMD, [0x01],
                       REPONSES_REARMEMENT)

    def _synchro(self):
        self._envoyer(SYNCHRO_CMD, [0x01])

    def _del_place(self, rvbm: tuple):
        place = self._place.value()
        self._commande(f"DEL place {place}", DEL_PLACE_CMD,
                       [place, *rvbm], ACCUSES_DEL)

    def _eclairage(self, v: int):
        niveau = self._niveau.value()
        self._commande(f"Éclairage niveau {niveau}", ECLAIRAGE_CMD,
                       [niveau, v, v, v], ACCUSES_ECLAIRAGE)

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