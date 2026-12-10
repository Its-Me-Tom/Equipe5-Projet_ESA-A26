"""Lance la fenêtre T01 pour test / future intégration.

    python3 main.py                 fenêtre 1024x600
    python3 main.py --plein-ecran   plein écran (Raspberry Pi)
    python3 main.py --veille 10     délai de veille en secondes
"""
import argparse
import logging
import sys

from PyQt6.QtWidgets import QApplication

from controllers.controleur_ecran import ControleurEcran
from views.main_interface import InterfacePrincipale
from views.page_parking import PageParking
from views.pages_annexes import PageMoteur, PageRetrait, creer_page_test
from controllers.service_can import ServiceCan
from controllers.controleur_ecran import ControleurEcran


def main():
    parseur = argparse.ArgumentParser()
    parseur.add_argument("--plein-ecran", action="store_true")
    parseur.add_argument("--veille", type=float, default=30)
    args = parseur.parse_args()

    logging.basicConfig(level=logging.INFO)
    app = QApplication(sys.argv)

    interface = InterfacePrincipale(delai_veille_s=args.veille)

    page_parking = PageParking()
    page_retrait = PageRetrait()
    page_moteur = PageMoteur()
    page_moteur.navigation_demandee.connect(interface.afficher_page)
    page_parking.navigation_demandee.connect(interface.afficher_page)
    page_retrait.navigation_demandee.connect(interface.afficher_page)

    interface.enregistrer_page("reservation", page_parking)  # cible du bouton « Commencer »
    interface.enregistrer_page("retrait", page_retrait)
    interface.enregistrer_page("moteur", page_moteur)    
    interface.enregistrer_page("test", creer_page_test(interface, page_parking))

    # CAN actif du démarrage à la fermeture de l'application
    service_can = ServiceCan()
    service_can.etat_change.connect(interface.page_accueil.definir_can_disponible)
    service_can.trame_recue.connect(interface.traiter_trame_can)  # luminosité
    app.aboutToQuit.connect(service_can.arreter)
    service_can.demarrer()

    # Service de Tom (T02, T04, T07, T12, T13) branché sur l'écran
    controleur = ControleurEcran(interface, page_parking, page_retrait)
    app.aboutToQuit.connect(controleur.shutdown)

    # Points d'intégration futurs :
    #   page_parking.definir_etats({1: OCCUPE, 2: RESERVE, ...})   (voir page_parking.py)
    #   interface.enregistrer_page("paiement", PageT04(...))
    #   interface.definir_transaction_active(True / False)
    #   interface.definir_luminosite_auto(True)
    #   interface.signaler_lumiere_ambiante(capteur.lire_lux())
    #   service_can.trame_recue.connect(fonction)      # fonction(can_id, data)
    #   service_can.envoyer(can_id, [octets])

    if args.plein_ecran:
        interface.showFullScreen()
    else:
        interface.resize(1024, 600)
        interface.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()