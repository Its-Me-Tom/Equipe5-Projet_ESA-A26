"""
Exemple : comment reutiliser c4001_presence.py dans ton propre programme.

1. Mets c4001_presence.py dans le MEME dossier que ton programme.
2. Configure le capteur une seule fois : python3 c4001_presence.py --configurer
3. Lance cet exemple : python3 test_presence.py   (Ctrl+C pour quitter)
"""
import time

# Importer le fichier (sans le ".py") et prendre les 2 fonctions utiles
from hardware.c4001_presence2 import presence, fermer

precedent = "init"

try:
    while True:
        # presence() retourne True, False ou None. Pas besoin d'initialiser :
        # le bus I2C s'ouvre tout seul au premier appel.
        etat = presence()

        # On reagit seulement quand l'etat change
        if etat != precedent:
            # "is True / is False" : None ne doit pas etre pris pour "personne"
            if etat is True:
                print("Quelqu'un est la")      # ex. : allumer une DEL
            elif etat is False:
                print("Personne")              # ex. : eteindre la DEL
            else:
                print("Capteur introuvable")   # verifier le cablage
            precedent = etat

        # Ton autre code peut aller ici
        time.sleep(0.2)

except KeyboardInterrupt:
    print("\nFin du test")

finally:
    fermer()      # libere le bus I2C