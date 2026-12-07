"""T12 — Pages du retrait pour l'écran officiel (InterfacePrincipale de T01).

    PageNumeroTransaction : clavier du numéro de transaction (PageSaisieBillet
                            de T04) avec un bouton pour revenir à l'accueil
    PageSuiviRetrait      : déroulement du retrait, refus ou fin

Ce sont des QWidget autonomes. Ils ne décident rien : le texte vient de
GestionRetrait par controllers/controleur_ecran.py.
"""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from views.tom.t04_pages_paiement_completes import (
    STYLE_BOUTON_ANNULER,
    STYLE_BOUTON_PRINCIPAL,
    STYLE_TEXTE,
    STYLE_TITRE,
    PageSaisieBillet,
    _etiquette_centree,
)


class PageNumeroTransaction(QWidget):
    """Saisie du numéro de transaction à six chiffres."""

    numero_saisi = pyqtSignal(int)
    annuler_clique = pyqtSignal()

    def __init__(self):
        super().__init__()

        disposition = QVBoxLayout(self)

        self.clavier = PageSaisieBillet()
        self.clavier.numero_saisi.connect(self.numero_saisi.emit)
        disposition.addWidget(self.clavier, stretch=1)

        self.bouton_annuler = QPushButton("Annuler")
        self.bouton_annuler.setStyleSheet(STYLE_BOUTON_ANNULER)
        self.bouton_annuler.clicked.connect(self.annuler_clique.emit)
        disposition.addWidget(self.bouton_annuler)


class PageSuiviRetrait(QWidget):
    """Message du retrait en cours, d'un refus ou de la fin du retrait."""

    accueil_clique = pyqtSignal()
    reessayer_clique = pyqtSignal()

    def __init__(self):
        super().__init__()

        disposition = QVBoxLayout(self)
        disposition.addStretch(1)

        self.etiquette_titre = _etiquette_centree("Retrait du véhicule", STYLE_TITRE)
        disposition.addWidget(self.etiquette_titre)

        self.etiquette_message = _etiquette_centree("", STYLE_TEXTE)
        disposition.addWidget(self.etiquette_message)

        disposition.addStretch(1)

        boutons = QHBoxLayout()
        self.bouton_reessayer = QPushButton("Entrer un autre numéro")
        self.bouton_reessayer.setStyleSheet(STYLE_BOUTON_PRINCIPAL)
        self.bouton_accueil = QPushButton("Accueil")
        self.bouton_accueil.setStyleSheet(STYLE_BOUTON_ANNULER)
        boutons.addWidget(self.bouton_reessayer)
        boutons.addWidget(self.bouton_accueil)
        disposition.addLayout(boutons)

        self.bouton_reessayer.clicked.connect(self.reessayer_clique.emit)
        self.bouton_accueil.clicked.connect(self.accueil_clique.emit)

        self.afficher("Retrait du véhicule", "")

    def afficher(self, titre: str, message: str, accueil: bool = False, reessayer: bool = False):
        """Met à jour le texte et les boutons visibles."""
        self.etiquette_titre.setText(titre)
        self.etiquette_message.setText(message)
        self.bouton_accueil.setVisible(accueil)
        self.bouton_reessayer.setVisible(reessayer)
