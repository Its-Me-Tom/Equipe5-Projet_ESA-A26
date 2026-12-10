"""Pages annexes : retrait de voiture et page de test."""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel,
                             QPushButton, QSlider, QStackedWidget,
                             QVBoxLayout, QWidget)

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


CODE_LONGUEUR = 6       # code de retrait : 6 chiffres
PAGE_SECRETE = "test"   # page de test (1re) ouverte si le texte dépasse 6 symboles

# Claviers à l'écran (QWERTY). Rangées de 10, 10, 9 et 7 touches.
CLAVIER_LETTRES = ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
CLAVIER_SYMBOLES = ["1234567890", "!@#$%&*()?", "-_=+[]{};", "'\",./\\|"]


def _style_touche(fond: str = "#34495e") -> str:
    return (f"QPushButton {{ background: {fond}; color: white; font-size: 26px;"
            f" font-weight: bold; border-radius: 10px; }}"
            f"QPushButton:pressed {{ background: #22313f; }}")


class _ClavierEcran(QWidget):
    """Clavier à l'écran fait maison : chiffres, lettres (⇧), symboles (?123).

    Les touches ne prennent jamais le focus : le clavier physique continue
    donc d'écrire dans la page.
    """
    caractere = pyqtSignal(str)
    effacer = pyqtSignal()
    vider = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._maj = False
        self._symboles = False
        self._touches = []          # une liste de boutons par rangée

        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(6)

        for i, rangee in enumerate(CLAVIER_LETTRES):
            ligne = QHBoxLayout()
            ligne.setSpacing(6)
            if i == 2:
                ligne.addStretch(1)
            if i == 3:
                self._b_maj = self._nouveau("⇧", "#4a545f")
                self._b_maj.clicked.connect(self._basculer_maj)
                ligne.addWidget(self._b_maj, 3)

            boutons = []
            for caractere in rangee:
                b = self._nouveau(caractere)
                b.clicked.connect(lambda _=False, b=b: self._frappe(b.text()))
                boutons.append(b)
                ligne.addWidget(b, 2)
            self._touches.append(boutons)

            if i == 2:
                ligne.addStretch(1)
            if i == 3:
                b_effacer = self._nouveau("⌫", "#4a545f")
                b_effacer.setAutoRepeat(True)       # maintenir = effacer en continu
                b_effacer.setAutoRepeatDelay(400)
                b_effacer.setAutoRepeatInterval(80)
                b_effacer.clicked.connect(lambda _=False: self.effacer.emit())
                ligne.addWidget(b_effacer, 3)
            racine.addLayout(ligne)

        bas = QHBoxLayout()
        bas.setSpacing(6)
        self._b_sym = self._nouveau("?123", "#4a545f")
        self._b_sym.clicked.connect(self._basculer_symboles)
        b_espace = self._nouveau("espace")
        b_espace.clicked.connect(lambda _=False: self.caractere.emit(" "))
        b_vider = self._nouveau("Vider", "#c0392b")
        b_vider.clicked.connect(lambda _=False: self.vider.emit())
        bas.addWidget(self._b_sym, 4)
        bas.addWidget(b_espace, 12)
        bas.addWidget(b_vider, 4)
        racine.addLayout(bas)
        self._rafraichir()

    @staticmethod
    def _nouveau(texte: str, fond: str = "#34495e") -> QPushButton:
        b = QPushButton(texte)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setMinimumHeight(54)
        b.setStyleSheet(_style_touche(fond))
        return b

    def reinitialiser(self) -> None:
        self._maj = False
        self._symboles = False
        self._rafraichir()

    def _frappe(self, caractere: str) -> None:
        self.caractere.emit(caractere)
        if self._maj:                       # majuscule pour une seule lettre
            self._maj = False
            self._rafraichir()

    def _basculer_maj(self) -> None:
        if not self._symboles:
            self._maj = not self._maj
            self._rafraichir()

    def _basculer_symboles(self) -> None:
        self._symboles = not self._symboles
        self._maj = False
        self._rafraichir()

    def _rafraichir(self) -> None:
        disposition = CLAVIER_SYMBOLES if self._symboles else CLAVIER_LETTRES
        for boutons, caracteres in zip(self._touches, disposition):
            for b, c in zip(boutons, caracteres):
                b.setText(c.upper() if self._maj else c)
        self._b_sym.setText("ABC" if self._symboles else "?123")
        self._b_maj.setStyleSheet(
            _style_touche("#2f80ed" if self._maj else "#4a545f"))


def _style_affichage(couleur: str) -> str:
    return (f"background: #08111f; color: {couleur}; font-size: 40px;"
            " font-weight: bold; border: 4px solid #2f80ed;"
            " border-radius: 16px; padding: 6px 14px;")


class PageRetrait(QWidget):
    navigation_demandee = pyqtSignal(str)
    retrait_demande = pyqtSignal(str)        # code à 6 chiffres saisi

    def __init__(self):
        super().__init__()
        self._texte = ""
        # La page reçoit le clavier physique (USB) : elle garde le focus.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        racine = QHBoxLayout(self)
        racine.setContentsMargins(20, 20, 20, 20)

        # --- Colonne gauche : bouton arrière ---
        retour = QPushButton("←\nRetour")
        retour.setFixedSize(140, 140)
        retour.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        retour.setStyleSheet(STYLE_RETOUR)
        retour.clicked.connect(lambda: self.navigation_demandee.emit("reservation"))
        gauche = QVBoxLayout()
        gauche.addWidget(retour)
        gauche.addStretch(1)
        racine.addLayout(gauche)

        # --- Centre : la boite de texte est TOUT EN HAUT, le clavier en bas ---
        self._affichage = QLabel()
        self._affichage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._affichage.setMinimumHeight(80)

        titre = QLabel("Retrait de la voiture")
        titre.setStyleSheet("font-size: 32px; font-weight: bold;")
        titre.setAlignment(Qt.AlignmentFlag.AlignCenter)

        aide = QLabel(f"Entrez le code à {CODE_LONGUEUR} chiffres de votre billet")
        aide.setStyleSheet("font-size: 20px; color: #8fa6c4;")
        aide.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._message = QLabel("")
        self._message.setMinimumHeight(34)
        self._message.setStyleSheet("font-size: 24px; font-weight: bold;")
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._autre = QPushButton("Saisir un autre code")
        self._autre.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._autre.setStyleSheet("""
            QPushButton { background: #34495e; color: white; font-size: 24px;
                          font-weight: bold; border-radius: 18px;
                          padding: 16px 50px; }
            QPushButton:pressed { background: #22313f; }""")
        self._autre.clicked.connect(self._rouvrir)

        self._clavier = _ClavierEcran()
        self._clavier.caractere.connect(self._ajouter)
        self._clavier.effacer.connect(self._effacer)
        self._clavier.vider.connect(self._vider)

        # La boite de texte garde sa place même cachée : rien ne remonte.
        politique = self._affichage.sizePolicy()
        politique.setRetainSizeWhenHidden(True)
        self._affichage.setSizePolicy(politique)

        # Le clavier et le bouton « Saisir un autre code » partagent la même
        # zone, de taille fixe : passer de l'un à l'autre ne décale rien.
        page_autre = QWidget()
        boite = QVBoxLayout(page_autre)
        boite.setContentsMargins(0, 0, 0, 0)
        boite.addWidget(self._autre, 0, Qt.AlignmentFlag.AlignHCenter)
        boite.addStretch(1)
        self._zone = QStackedWidget()
        self._zone.addWidget(self._clavier)
        self._zone.addWidget(page_autre)

        centre = QVBoxLayout()
        centre.addWidget(self._affichage)
        centre.addSpacing(8)
        centre.addWidget(titre)
        centre.addWidget(aide)
        centre.addWidget(self._message)
        centre.addStretch(1)
        centre.addWidget(self._zone)
        racine.addLayout(centre, 1)

        self._afficher()

    # --- Saisie (clavier à l'écran ET clavier physique) ---
    def _afficher(self) -> None:
        if self._texte:
            self._affichage.setText(self._texte)
            self._affichage.setStyleSheet(_style_affichage("#e8eef7"))
        else:
            self._affichage.setText("Entrez votre code de retrait")
            self._affichage.setStyleSheet(_style_affichage("#5d7391"))

    def _ajouter(self, caractere: str) -> None:
        self._texte += caractere
        self._afficher()
        self._verifier()

    def _effacer(self) -> None:
        self._texte = self._texte[:-1]
        self._message.setText("")
        self._afficher()

    def _vider(self) -> None:
        self._texte = ""
        self._message.setText("")
        self._afficher()

    def keyPressEvent(self, event):
        """Clavier physique : caractères, ⌫ / Suppr, Échap pour vider."""
        if not self._affichage.isVisible():
            super().keyPressEvent(event)
            return
        cle = event.key()
        if cle in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self._effacer()
        elif cle == Qt.Key.Key_Escape:
            self._vider()
        else:
            for caractere in event.text():
                if caractere.isprintable():
                    self._ajouter(caractere)
                    if not self._affichage.isVisible():
                        break           # code accepté : on arrête là
        event.accept()

    def _verifier(self) -> None:
        self._message.setText("")
        texte = self._texte

        if len(texte) > CODE_LONGUEUR:
            # Plus de 6 symboles (lettres, chiffres, caractères spéciaux)
            self._vider()
            self.navigation_demandee.emit(PAGE_SECRETE)
        elif len(texte) == CODE_LONGUEUR:
            if texte.isascii() and texte.isdigit():
                self._code_saisi(texte)
            else:
                self._message.setText(f"Le code doit contenir {CODE_LONGUEUR} chiffres")

    def _code_saisi(self, code: str) -> None:
        """Code à 6 chiffres complet : ferme la boite de texte et le clavier."""
        self._texte = ""
        self._afficher()
        self._affichage.hide()
        self._message.setText(f"Code reçu : {code}")
        self._zone.setCurrentIndex(1)       # bouton « Saisir un autre code »
        self.retrait_demande.emit(code)
        self._executer_retrait(code)

    def _executer_retrait(self, code: str) -> None:
        """Appelée une fois, avec le code à 6 chiffres entré."""
        # >>> ICI : mettre la commande de retrait de la voiture

        
        pass

    def _rouvrir(self) -> None:
        """Remet la boite de texte et le clavier, vides, prêts à la frappe."""
        self._texte = ""
        self._afficher()
        self._affichage.show()
        self._clavier.reinitialiser()
        self._zone.setCurrentWidget(self._clavier)
        self._message.setText("")
        self.setFocus()                  # pour le clavier physique

    def showEvent(self, event):
        super().showEvent(event)
        self._rouvrir()         # on arrive toujours sur une boite vide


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