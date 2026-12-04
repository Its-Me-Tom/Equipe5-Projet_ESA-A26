"""Application du Raspberry Pi.

    python3 main.py                  écran officiel (T01) + service du RPi
    python3 main.py --plein-ecran    même chose en plein écran (Raspberry Pi)
    python3 main.py --veille 10      délai de veille en secondes
    python3 main.py --banc           ancienne fenêtre de test (tableaux,
                                     journal, simulation, éclairage T07,
                                     remise en service)
"""

import argparse
import logging
import sys

from PyQt6.QtWidgets import QApplication


def lancer_banc(app):
    """Ancienne fenêtre de test du service."""
    from controllers.main_controller import MainController
    from views.main_window import MainWindow

    window = MainWindow()
    controller = MainController(window)
    app.aboutToQuit.connect(controller.shutdown)
    window.show()
    return window, controller


def lancer_ecran(app, args):
    """Écran officiel, construit comme dans main_ecran.py, plus le service."""
    from controllers.controleur_ecran import ControleurEcran
    from views.main_interface import InterfacePrincipale
    from views.page_parking import PageParking
    from views.pages_annexes import PageMoteur, PageRetrait, creer_page_test

    interface = InterfacePrincipale(delai_veille_s=args.veille)

    page_parking = PageParking()
    page_retrait = PageRetrait()
    page_moteur = PageMoteur()
    page_moteur.navigation_demandee.connect(interface.afficher_page)
    page_parking.navigation_demandee.connect(interface.afficher_page)
    page_retrait.navigation_demandee.connect(interface.afficher_page)

    interface.enregistrer_page("reservation", page_parking)
    interface.enregistrer_page("retrait", page_retrait)
    interface.enregistrer_page("moteur", page_moteur)
    interface.enregistrer_page("test", creer_page_test(interface, page_parking))

    # Pages et données de T02, T04, T07, T12 et T13
    controleur = ControleurEcran(interface, page_parking, page_retrait)
    app.aboutToQuit.connect(controleur.shutdown)

    if args.plein_ecran:
        interface.showFullScreen()
    else:
        interface.resize(1024, 600)
        interface.show()
    return interface, controleur


def main():
    parseur = argparse.ArgumentParser()
    parseur.add_argument("--plein-ecran", action="store_true")
    parseur.add_argument("--veille", type=float, default=30)
    parseur.add_argument("--banc", action="store_true")
    args = parseur.parse_args()

    logging.basicConfig(level=logging.INFO)
    app = QApplication(sys.argv)

    # Garder les références : sinon Python détruit la fenêtre
    fenetres = lancer_banc(app) if args.banc else lancer_ecran(app, args)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
