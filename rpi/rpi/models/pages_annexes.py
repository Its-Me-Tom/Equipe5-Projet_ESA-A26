"""Pages annexes : retrait de voiture et page de test."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QSlider, QVBoxLayout, QWidget)

from .main_interface import LUMINOSITE_MIN
from .page_can_test import creer_bouton_page_can
from .page_parking import (COULEURS, LIBELLES, LIBRE, MAINTENANCE, OCCUPE,
                           RESERVE, BoutonTexteAjuste)

from hardware import ServoMot
PWM_MIN = 30   # %, limite basse du moteur
PWM_MAX = 90   # %, limite haute du moteur


STYLE_RETOUR = """
    QPushButton { background: #2f80ed; color: white; font-size: 26px;
                  font-weight: bold; border-radius: 20px; }
    QPushButton:pressed { background: #1c5fc0; }
"""


class PageRetrait(QWidget):
    navigation_demandee = pyqtSignal(str)
    retrait_demande = pyqtSignal()           # le client veut récupérer sa voiture

    def __init__(self):
        super().__init__()
        racine = QHBoxLayout(self)
        racine.setContentsMargins(20, 20, 20, 20)

        # --- Colonne gauche : bouton arrière ---
        retour = QPushButton("←\nRetour")
        retour.setFixedSize(140, 140)
        retour.setStyleSheet(STYLE_RETOUR)
        retour.clicked.connect(lambda: self.navigation_demandee.emit("reservation"))
        gauche = QVBoxLayout()
        gauche.addWidget(retour)
        gauche.addStretch(1)
        racine.addLayout(gauche)

        # --- Centre ---
        titre = QLabel("Retrait de la voiture")
        titre.setStyleSheet("font-size: 40px; font-weight: bold;")
        titre.setAlignment(Qt.AlignmentFlag.AlignCenter)

        confirmer = QPushButton("Récupérer ma voiture")
        confirmer.setStyleSheet("""
            QPushButton { background: #2ecc71; color: white; font-size: 36px;
                          font-weight: bold; border-radius: 28px; padding: 30px 80px; }
            QPushButton:pressed { background: #239b56; }""")
        confirmer.clicked.connect(self._demander_retrait)

        centre = QVBoxLayout()
        centre.addStretch(1)
        centre.addWidget(titre)
        centre.addSpacing(30)
        centre.addWidget(confirmer, 0, Qt.AlignmentFlag.AlignHCenter)
        centre.addStretch(2)
        racine.addLayout(centre, 1)
        racine.addSpacing(140)  # équilibre visuel avec la colonne de gauche

    def _demander_retrait(self) -> None:
        self.retrait_demande.emit()
        # >>> ICI : mettre le protocole de retrait de la voiture


ORDRE_ETATS = [LIBRE, OCCUPE, RESERVE, MAINTENANCE]


def _style_bouton_etat(etat: str) -> str:
    fond, bord, texte = COULEURS[etat]
    return (f"QPushButton {{ background: {fond}; color: {texte};"
            f" border: 3px solid {bord}; border-radius: 12px;"
            f" font-weight: bold; }}"
            f"QPushButton:pressed {{ background: {bord}; }}")


class _PageTest(QWidget):
    """QWidget qui rafraîchit les boutons d'état chaque fois qu'il s'affiche."""

    def __init__(self):
        super().__init__()
        self.a_l_affichage = lambda: None

    def showEvent(self, event):
        super().showEvent(event)
        self.a_l_affichage()


def creer_page_test(interface, page_parking) -> QWidget:
    """Page de test : luminosité + contrôle de l'état des 14 emplacements."""
    page = _PageTest()
    racine = QHBoxLayout(page)
    racine.setContentsMargins(20, 20, 20, 20)

    # --- Colonne gauche : retour ---
    retour = QPushButton("←\nRetour")
    retour.setFixedSize(140, 140)
    retour.setStyleSheet(STYLE_RETOUR)
    retour.clicked.connect(lambda: interface.afficher_page("reservation"))
    gauche = QVBoxLayout()
    gauche.addWidget(retour)
    gauche.addStretch(1)
    racine.addLayout(gauche)

    # --- Centre : titre + 14 boutons d'état ---
    titre = QLabel("Page de test")
    titre.setStyleSheet("font-size: 40px; font-weight: bold;")
    titre.setAlignment(Qt.AlignmentFlag.AlignCenter)

    aide = QLabel("Touchez un emplacement pour changer son état")
    aide.setStyleSheet("font-size: 20px; color: #8fa6c4;")
    aide.setAlignment(Qt.AlignmentFlag.AlignCenter)

    boutons: dict[int, QPushButton] = {}
    grille = QGridLayout()
    grille.setSpacing(8)
    for c in range(7):
        grille.setColumnStretch(c, 1)
    for r in range(2):
        grille.setRowStretch(r, 1)

    def rafraichir():
        for n, b in boutons.items():
            etat = page_parking.etat(n)
            b.setText(f"P{n}\n{LIBELLES[etat]}")
            b.setStyleSheet(_style_bouton_etat(etat))

    def etat_suivant(n: int):
        etat = page_parking.etat(n)
        suivant = ORDRE_ETATS[(ORDRE_ETATS.index(etat) + 1) % len(ORDRE_ETATS)]
        page_parking.definir_etat(n, suivant)
        rafraichir()

    def tout_libre():
        for n in boutons:
            page_parking.definir_etat(n, LIBRE)
        rafraichir()

    for i in range(14):
        n = i + 1
        b = BoutonTexteAjuste(taille_max=20)
        b.setMinimumHeight(80)
        b.clicked.connect(lambda _=False, n=n: etat_suivant(n))
        boutons[n] = b
        grille.addWidget(b, i // 7, i % 7)      # sans cette ligne, les boutons s'empilent

    bouton_libre = QPushButton("Tout remettre libre")
    bouton_libre.setStyleSheet("""
        QPushButton { background: #34495e; color: white; font-size: 22px;
                      font-weight: bold; border-radius: 16px; padding: 14px; }
        QPushButton:pressed { background: #22313f; }""")
    bouton_libre.clicked.connect(tout_libre)

    centre = QVBoxLayout()
    centre.addWidget(titre)
    centre.addWidget(aide)
    centre.addSpacing(10)
    centre.addLayout(grille, 1)
    centre.addSpacing(10)
    bouton_moteur = QPushButton("Test moteur (P5)")
    bouton_moteur.setStyleSheet("""
        QPushButton { background: #2f80ed; color: white; font-size: 22px;
                      font-weight: bold; border-radius: 16px; padding: 14px; }
        QPushButton:pressed { background: #1c5fc0; }""")
    bouton_moteur.clicked.connect(lambda: interface.afficher_page("moteur"))

    rangee_bas = QHBoxLayout()
    rangee_bas.addWidget(bouton_libre, 1)
    rangee_bas.addWidget(bouton_moteur, 1)
    rangee_bas.addWidget(creer_bouton_page_can(interface), 1)
    centre.addLayout(rangee_bas)
    racine.addLayout(centre, 1)

    page.a_l_affichage = rafraichir
    rafraichir()

    # --- Luminosité : rangée mince en bas du centre (plus de colonne à droite,
    #     donc la grille garde toute la largeur et toute la hauteur) ---
    icone = QLabel("☀")
    icone.setStyleSheet("font-size: 30px;")
    icone.setFixedWidth(40)

    valeur = QLabel("100 %")
    valeur.setStyleSheet("font-size: 24px; font-weight: bold;")
    valeur.setFixedWidth(90)
    valeur.setAlignment(Qt.AlignmentFlag.AlignRight
                        | Qt.AlignmentFlag.AlignVCenter)

    curseur = QSlider(Qt.Orientation.Horizontal)
    curseur.setRange(LUMINOSITE_MIN, 100)
    curseur.setValue(interface.luminosite)
    curseur.setFixedHeight(44)
    curseur.setStyleSheet("""
        QSlider::groove:horizontal { height: 16px; background: #8fa6c4;
                                     border-radius: 8px; }
        QSlider::handle:horizontal { background: #2f80ed; width: 50px;
                                     margin: -14px 0; border-radius: 16px; }
        QSlider::handle:horizontal:pressed { background: #1c5fc0; }
    """)

    def changer_luminosite(v: int):
        valeur.setText(f"{v} %")
        interface.definir_luminosite_ecran(v)

    curseur.valueChanged.connect(changer_luminosite)
    changer_luminosite(curseur.value())

    rangee_lum = QHBoxLayout()
    rangee_lum.addWidget(icone)
    rangee_lum.addWidget(curseur, 1)
    rangee_lum.addWidget(valeur)
    centre.addLayout(rangee_lum)

    return page


class PageMoteur(QWidget):
    """Test du moteur branché sur P5 (PWM5 = canal 4 du PCA9685)."""
    navigation_demandee = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("moteur")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("#moteur { background: #0f1b2d; } QLabel { color: #e8eef7; }")

        racine = QHBoxLayout(self)
        racine.setContentsMargins(20, 20, 20, 20)

        # --- Colonne gauche : retour vers la page de test ---
        retour = QPushButton("←\nRetour")
        retour.setFixedSize(140, 140)
        retour.setStyleSheet(STYLE_RETOUR)
        retour.clicked.connect(lambda: self.navigation_demandee.emit("test"))
        gauche = QVBoxLayout()
        gauche.addWidget(retour)
        gauche.addStretch(1)
        racine.addLayout(gauche)

        # --- Centre ---
        titre = QLabel("Test moteur (P5)")
        titre.setStyleSheet("font-size: 40px; font-weight: bold;")
        titre.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._valeur = QLabel("0 %")
        self._valeur.setStyleSheet("font-size: 90px; font-weight: bold;")
        self._valeur.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._etat = QLabel("")
        self._etat.setStyleSheet("font-size: 20px; color: #8fa6c4;")
        self._etat.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._curseur = QSlider(Qt.Orientation.Horizontal)
        self._curseur.setRange(PWM_MIN, PWM_MAX)
        self._curseur.setMinimumHeight(80)
        self._curseur.setStyleSheet("""
            QSlider::groove:horizontal { height: 24px; background: #8fa6c4;
                                         border-radius: 12px; }
            QSlider::handle:horizontal { background: #2f80ed; width: 70px;
                                         margin: -23px 0; border-radius: 18px; }
            QSlider::handle:horizontal:pressed { background: #1c5fc0; }
        """)
        self._curseur.valueChanged.connect(self._appliquer)

        presets = QHBoxLayout()
        for p in (30, 45, 60, 75, 90):
            b = QPushButton(f"{p} %")
            b.setMinimumHeight(70)
            b.setStyleSheet("""
                QPushButton { background: #34495e; color: white; font-size: 26px;
                              font-weight: bold; border-radius: 16px; }
                QPushButton:pressed { background: #22313f; }""")
            b.clicked.connect(lambda _=False, p=p: self._curseur.setValue(p))
            presets.addWidget(b)

        arret = QPushButton("ARRÊT")
        arret.setMinimumHeight(90)
        arret.setStyleSheet("""
            QPushButton { background: #e72e1a; color: white; font-size: 36px;
                          font-weight: bold; border-radius: 24px; }
            QPushButton:pressed { background: #a81f10; }""")
        arret.clicked.connect(self._arreter)

        centre = QVBoxLayout()
        centre.addWidget(titre)
        centre.addWidget(self._valeur)
        centre.addWidget(self._etat)
        centre.addSpacing(10)
        centre.addWidget(self._curseur)
        centre.addSpacing(10)
        centre.addLayout(presets)
        centre.addStretch(1)
        centre.addWidget(arret)
        racine.addLayout(centre, 1)
        racine.addSpacing(140)  # équilibre avec la colonne de gauche

    def _appliquer(self, pct: int) -> None:
        self._valeur.setText(f"{pct} %")
        if ServoMot is None:
            self._etat.setText("Module hardware/pca9685 non chargé")
            return
        try:
            ServoMot.ouvrir()
            ServoMot.definir_rapport(ServoMot.CANAL_P5, pct)
            self._etat.setText(f"PWM5 : {pct} % à {ServoMot.FREQUENCE_HZ} Hz")
        except (RuntimeError, OSError) as e:
            ServoMot.invalider()
            self._etat.setText(f"Erreur PWM : {e}")

    def _arreter(self) -> None:
        self._curseur.blockSignals(True)
        self._curseur.setValue(0)
        self._curseur.blockSignals(False)
        self._appliquer(0)

    def showEvent(self, event):
        super().showEvent(event)
        self._arreter()          # on arrive toujours moteur arrêté

    def hideEvent(self, event):
        super().hideEvent(event)
        self._arreter()          # quitter la page ou veille = moteur arrêté