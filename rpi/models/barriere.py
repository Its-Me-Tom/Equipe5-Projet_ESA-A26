"""Barrière de la rampe : servomoteur sur P5 du HAT Pi-CAN_PWM (PCB-10).

Qui décide (fiche T06 : « T03/T12 décident quand ouvrir la barrière ») :
    entrée : ouverte pendant que T11 attend le véhicule sur sa place,
             après le billet (GestionDepot.attente_en_cours());
    sortie : ouverte pendant que T12 attend que le client reprenne son
             véhicule sur la rampe (état ATTENTE_DEPART).
    Fermée le reste du temps, au démarrage et à l'arrêt du service.

Le servomoteur est piloté par hardware/ServoMot.py (David), sans le modifier :
même canal et même fréquence que la page « Test moteur (P5) », positions en %
(config.BARRIERE_FERMEE_PCT / BARRIERE_OUVERTE_PCT).

Sûreté : ne bloque jamais et ne lève jamais d'exception. Si le PCA9685 ne
répond pas (HAT absent, I2C désactivé, smbus2 manquant), la barrière passe
« INDISPONIBLE », une seule ligne va au journal, le reste du programme
continue, et un nouvel essai est fait toutes les BARRIERE_REESSAI_S secondes.
Une commande est envoyée seulement quand la position voulue change.
"""

import threading

import config

try:
    from hardware import ServoMot
except Exception:       # smbus2/smbus absent (PC de développement) : barrière indisponible
    ServoMot = None


FERMEE = "FERMEE"
OUVERTE = "OUVERTE"
INDISPONIBLE = "INDISPONIBLE"     # servomoteur introuvable, nouvel essai plus tard
DESACTIVEE = "DESACTIVEE"         # config.BARRIERE_ACTIVE = False
INCONNUE = "INCONNUE"             # aucune commande envoyée pour l'instant


class Barriere:
    """Ouvre et ferme la barrière selon la position voulue, sans jamais bloquer."""

    def __init__(self, horloge, journal=print, simuler: bool = False, pilote=None):
        self.horloge = horloge
        self.journal = journal
        self.simuler = simuler
        self._pilote = ServoMot if pilote is None else pilote

        self.voulue = FERMEE        # position demandée
        self.position = None        # dernière position envoyée avec succès (None = inconnue)
        self.disponible = None      # None = pas encore essayé
        self.derniere_erreur = ""
        self._prochain_essai = 0.0
        self._verrou = threading.Lock()

    # ------------------------------------------------------------------
    # Interface
    # ------------------------------------------------------------------

    def etat(self) -> str:
        """FERMEE, OUVERTE, INDISPONIBLE, DESACTIVEE ou INCONNUE (pour l'affichage)."""
        if not config.BARRIERE_ACTIVE:
            return DESACTIVEE
        if self.disponible is False:
            return INDISPONIBLE
        return self.position or INCONNUE

    def demarrer(self) -> None:
        """Ferme la barrière : sa position est connue dès le départ."""
        if config.BARRIERE_ACTIVE:
            self.voulue = FERMEE
            self._appliquer(forcer=True)

    def mettre_a_jour(self, ouverte: bool) -> None:
        """À chaque tour de boucle : position voulue par T11 (entrée) et T12 (sortie)."""
        if not config.BARRIERE_ACTIVE:
            return

        voulue = OUVERTE if ouverte else FERMEE

        if voulue != self.voulue:
            self.voulue = voulue
            self.journal(f"Barrière : {'ouverture' if ouverte else 'fermeture'}")
            self._appliquer(forcer=True)
        elif self.position != self.voulue:
            self._appliquer()       # commande ratée plus tôt : nouvel essai après le délai

    def renvoyer(self) -> None:
        """Renvoie la position voulue au servomoteur, même si elle n'a pas changé.

        Ex. au retour de la page « Test moteur (P5) » de l'écran, qui a bougé
        le servomoteur puis l'a mis à 0 % en la quittant.
        """
        if config.BARRIERE_ACTIVE:
            self._appliquer(forcer=True)

    def arreter(self) -> None:
        """Arrêt du service : barrière fermée (au mieux)."""
        if config.BARRIERE_ACTIVE and self.position != FERMEE:
            self.voulue = FERMEE
            self._appliquer(forcer=True)

    # ------------------------------------------------------------------
    # Interne
    # ------------------------------------------------------------------

    def _appliquer(self, forcer: bool = False) -> None:
        maintenant = self.horloge.monotone()

        if not forcer and maintenant < self._prochain_essai:
            return

        if self.simuler:
            self.position = self.voulue
            self.disponible = True
            return

        try:
            with self._verrou:
                self._envoyer(self.voulue)
        except Exception as erreur:     # matériel absent ou bus I2C en erreur : jamais propagé
            self._prochain_essai = maintenant + config.BARRIERE_REESSAI_S
            self._invalider()
            texte = str(erreur) or type(erreur).__name__

            if self.disponible is not False or texte != self.derniere_erreur:
                self.journal(f"Barrière : servomoteur indisponible — {texte} "
                             f"(nouvel essai toutes les {config.BARRIERE_REESSAI_S:.0f} s)")

            self.disponible = False
            self.derniere_erreur = texte
            return

        if self.disponible is False:
            self.journal("Barrière : servomoteur de nouveau disponible")

        self.disponible = True
        self.derniere_erreur = ""
        self.position = self.voulue

    def _envoyer(self, position: str) -> None:
        if self._pilote is None:
            raise RuntimeError("hardware/ServoMot.py non chargé (smbus2 installé ?)")

        pourcentage = config.BARRIERE_OUVERTE_PCT if position == OUVERTE else config.BARRIERE_FERMEE_PCT
        self._pilote.ouvrir()       # sans effet si le bus est déjà ouvert (page de test de David)
        self._pilote.definir_rapport(config.BARRIERE_CANAL, pourcentage)

    def _invalider(self) -> None:
        """Ferme le bus après une erreur, pour réessayer proprement ensuite."""
        try:
            if self._pilote is not None:
                self._pilote.invalider()
        except Exception:
            pass
