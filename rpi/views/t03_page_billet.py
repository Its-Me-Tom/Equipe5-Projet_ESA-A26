"""T03 — Page du billet : impression en cours, billet imprimé ou refus.

QWidget autonome, sans logique : le texte vient de GestionSelection par
controllers/controleur_ecran.py.
"""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from views.t04_pages_paiement_completes import (
    STYLE_BOUTON_PRINCIPAL,
    STYLE_TEXTE,
    STYLE_TITRE,
    _etiquette_centree,
)


class PageBillet(QWidget):
    bouton_clique = pyqtSignal()

    def __init__(self):
        super().__init__()

        disposition = QVBoxLayout(self)
        disposition.addStretch(1)

        self.etiquette_titre = _etiquette_centree("Billet", STYLE_TITRE)
        disposition.addWidget(self.etiquette_titre)

        self.etiquette_message = _etiquette_centree("", STYLE_TEXTE)
        disposition.addWidget(self.etiquette_message)

        disposition.addStretch(1)

        self.bouton = QPushButton("Continuer")
        self.bouton.setStyleSheet(STYLE_BOUTON_PRINCIPAL)
        self.bouton.clicked.connect(self.bouton_clique.emit)
        disposition.addWidget(self.bouton)

        self.afficher("Billet", "")

    def afficher(self, titre: str, message: str, texte_bouton: str = ""):
        """Met à jour le texte. Sans `texte_bouton`, le bouton est caché."""
        self.etiquette_titre.setText(titre)
        self.etiquette_message.setText(message)
        self.bouton.setText(texte_bouton)
        self.bouton.setVisible(bool(texte_bouton))
