"""T06 — Détection des véhicules par IR, partie RPi.

Lit les trames IR des STM32 et garde les états PHYSIQUES des capteurs :
    True  = véhicule présent
    False = absent
    None  = inconnu ou non fiable (jamais transformé en « place libre »)

Les états métier (libre, réservé, occupé) restent gérés par T03, T11 et T12.

Trames lues (protocole CAN v1.6) :
    0x300 IR_BAS_CHANGEMENT     [indice 0-13, présence, compteur]
    0x301 IR_BAS_COMPLET        [masque 0-7, masque 8-13, compteur, validité,
                                 validité par étage (DLC 5, ajout)]
                                 DB4 bit 0 = places E1.1-E1.7 fiables,
                                 DB4 bit 1 = places E2.1-E2.7 fiables.
                                 Sans DB4 (DLC 4), DB3 vaut pour les 14.
    0x310 IR_ENTREE_CHANGEMENT  [indice 0, présence, compteur]   (rampe)
    0x311 IR_ENTREE_COMPLET     [présence, compteur, validité]   (rampe)
    0x042 / 0x041 heartbeats du Bas et du Haut
La rampe est lue par la carte config.CARTE_RAMPE : le Haut dans le protocole,
le Bas sur le banc. Son compteur d'événements est séparé de celui des places.
Trame envoyée :
    0x302 IR_LECTURE_CMD        [cible : 1 Bas, 2 Haut, 0xFF les deux]

Interface (fiche T06 v1.1, section 5) :
    traiter_trame(can_id, donnees)
    obtenir_place(indice) -> bool | None
    obtenir_rampe() -> bool | None
    demander_synchronisation(cible=0xFF)
Ajouts pour l'intégration :
    traiter_trame_can(message)   receveur CAN du service (message python-can)
    mettre_a_jour()              à chaque tour de boucle (perte de heartbeat)
    abonner(fonction)            fonction(capteur, présent) appelée à chaque
                                 changement : capteur = "E1.3" ou "RAMPE"

Un capteur devient inconnu (None) :
    - au démarrage, tant que le STM32 n'a pas envoyé son état complet;
    - état complet avec validité = 0 (ClickBoard muette, par exemple);
      avec DB4, seules les places de l'étage non fiable deviennent inconnues;
    - heartbeat du STM32 perdu, ou STM32 qui redémarre.
Un événement perdu (trou dans le compteur) déclenche une demande d'état complet.
"""

import config
from hardware import protocole_can as proto
from models.erreurs import ParametreInvalide

NB_PLACES = 14
RAMPE = "RAMPE"

CIBLE_BAS = 0x01
CIBLE_HAUT = 0x02
CIBLE_TOUS = 0xFF

# Heartbeat -> carte, et carte -> cible de IR_LECTURE_CMD
HEARTBEATS = {proto.HEARTBEAT_BAS: "BAS", proto.HEARTBEAT_HAUT: "HAUT"}
CIBLES = {"BAS": CIBLE_BAS, "HAUT": CIBLE_HAUT}

# Longueur minimale de chaque trame IR
DLC_MINIMUM = {
    proto.IR_BAS_CHANGEMENT: 3,
    proto.IR_BAS_COMPLET: 4,
    proto.IR_ENTREE_CHANGEMENT: 3,
    proto.IR_ENTREE_COMPLET: 3,
}

DELAI_ENTRE_DEMANDES_S = 1.0    # au plus une demande 0x302 par seconde et par carte
NB_PLACES_PAR_ETAGE = 7         # indices 0-6 : étage 1, indices 7-13 : étage 2


class EtatsIR:
    """États physiques des 14 places (STM32 Bas) et de la rampe (config.CARTE_RAMPE)."""

    def __init__(self, can, stationnement, horloge, journal=print, signaler_presence=None):
        self.can = can
        self.stationnement = stationnement      # modèle partagé (presence_places, presence_rampe)
        self.horloge = horloge
        self.journal = journal

        self.places = [None] * NB_PLACES
        self.rampe = None

        # indice IR (0 à 13) -> nom de la place ("E1.1" ...), selon config.PLACES
        self._noms = {place["indice_ir"]: nom for nom, place in config.PLACES.items()}

        self._abonnes = []
        if signaler_presence is not None:
            self._abonnes.append(signaler_presence)

        # Carte qui lit la rampe (le Haut dans le protocole, le Bas sur le banc)
        self._carte_rampe = getattr(config, "CARTE_RAMPE", "HAUT")
        if self._carte_rampe not in CIBLES:
            raise ParametreInvalide(f"CARTE_RAMPE {self._carte_rampe!r} invalide (BAS ou HAUT)")

        # Par carte : heartbeat et dernière demande d'état complet
        self._suivi = {
            carte: {"vu": None, "etat": None, "demande": None}
            for carte in ("BAS", "HAUT")
        }
        # Dernier compteur d'événements : un par capteur, même sur une seule carte
        self._compteurs = {"PLACES": None, "RAMPE": None}
        self._etages_fiables = 0x03     # dernière validité par étage annoncée

    # ------------------------------------------------------------------
    # Interface du contrat
    # ------------------------------------------------------------------

    def traiter_trame(self, can_id: int, donnees: bytes) -> None:
        """Décode une trame CAN. Les trames qui ne concernent pas T06 sont ignorées."""
        if can_id in HEARTBEATS:
            if len(donnees) >= 2:
                self._traiter_heartbeat(HEARTBEATS[can_id], donnees[1])
            return

        if can_id not in DLC_MINIMUM:
            return

        if len(donnees) < DLC_MINIMUM[can_id]:
            self.journal(f"T06 : trame 0x{can_id:03X} trop courte ({len(donnees)} octets), ignorée")
            return

        if can_id == proto.IR_BAS_CHANGEMENT:
            indice, presence, compteur = donnees[0], donnees[1], donnees[2]

            if indice >= NB_PLACES or presence > 1:
                self.journal(f"T06 : 0x300 invalide (indice {indice}, présence {presence}), ignorée")
                return

            self._verifier_compteur("PLACES", compteur)
            self._changer_place(*self._corriger(indice, bool(presence)))

        elif can_id == proto.IR_BAS_COMPLET:
            masque = donnees[0] | ((donnees[1] & 0x3F) << 8)
            self._compteurs["PLACES"] = donnees[2]

            # Validité par étage (DB4) si présente, sinon DB3 pour les 14 places
            if len(donnees) >= 5:
                etages = donnees[4] & 0x03
            else:
                etages = 0x03 if donnees[3] == 1 else 0x00

            self._signaler_etages(etages)

            for indice in range(NB_PLACES):
                fiable = etages & (0x01 if indice < NB_PLACES_PAR_ETAGE else 0x02)
                if fiable:
                    self._changer_place(*self._corriger(indice, bool(masque & (1 << indice))))
                else:
                    self._changer_place(self._corriger(indice, False)[0], None)

        elif can_id == proto.IR_ENTREE_CHANGEMENT:
            indice, presence, compteur = donnees[0], donnees[1], donnees[2]

            if indice != 0 or presence > 1:
                self.journal(f"T06 : 0x310 invalide (indice {indice}, présence {presence}), ignorée")
                return

            self._verifier_compteur("RAMPE", compteur)
            self._changer_rampe(bool(presence))

        elif can_id == proto.IR_ENTREE_COMPLET:
            self._compteurs["RAMPE"] = donnees[1]

            if donnees[2] == 1:
                self._changer_rampe(bool(donnees[0]))
            else:
                if self.rampe is not None:
                    self.journal("T06 : rampe inconnue — état complet non fiable (validité 0)")
                self._changer_rampe(None)

    def obtenir_place(self, indice: int) -> bool | None:
        """Présence physique d'une place (indice IR 0 à 13). None = inconnu."""
        if type(indice) is not int or not 0 <= indice < NB_PLACES:
            raise ParametreInvalide(f"Indice IR {indice!r} invalide (0 à 13)")
        return self.places[indice]

    def obtenir_rampe(self) -> bool | None:
        """Présence physique sur la rampe d'entrée/sortie. None = inconnu."""
        return self.rampe

    def demander_synchronisation(self, cible: int = CIBLE_TOUS) -> None:
        """Demande l'état complet (IR_LECTURE_CMD) : 1 Bas, 2 Haut, 0xFF les deux."""
        if type(cible) is not int or cible not in (CIBLE_BAS, CIBLE_HAUT, CIBLE_TOUS):
            raise ParametreInvalide(f"Cible {cible!r} invalide (1, 2 ou 0xFF)")
        self.can.send(proto.IR_LECTURE_CMD, [cible])

    # ------------------------------------------------------------------
    # Intégration au service
    # ------------------------------------------------------------------

    def traiter_trame_can(self, message) -> None:
        """Receveur CAN du service : reçoit un message python-can."""
        self.traiter_trame(message.arbitration_id, bytes(message.data))

    def abonner(self, fonction) -> None:
        """fonction(capteur, présent) sera appelée à chaque changement d'état."""
        self._abonnes.append(fonction)

    def mettre_a_jour(self) -> None:
        """À chaque tour de boucle : un STM32 muet rend ses capteurs inconnus."""
        maintenant = self.horloge.monotone()

        for carte, suivi in self._suivi.items():
            if suivi["vu"] is not None and maintenant - suivi["vu"] > config.DELAI_PERTE_HEARTBEAT_S:
                suivi["vu"] = None
                self._rendre_inconnu(carte, "heartbeat perdu")

    # ------------------------------------------------------------------
    # Interne
    # ------------------------------------------------------------------

    def _traiter_heartbeat(self, carte: str, etat: int) -> None:
        suivi = self._suivi[carte]
        revenu = suivi["vu"] is None            # première fois, ou après une perte

        # Passage à « initialisation » = le STM32 redémarre : ses capteurs
        # sont inconnus jusqu'à son nouvel état complet.
        if etat == proto.HEARTBEAT_INITIALISATION and suivi["etat"] != proto.HEARTBEAT_INITIALISATION:
            self._rendre_inconnu(carte, "redémarrage du STM32")

        sortie_initialisation = suivi["etat"] == proto.HEARTBEAT_INITIALISATION
        suivi["vu"] = self.horloge.monotone()
        suivi["etat"] = etat

        # Carte vue pour la première fois, revenue, ou qui sort de son
        # initialisation : on redemande son état complet (sans attendre 60 s).
        if etat != proto.HEARTBEAT_INITIALISATION and (revenu or sortie_initialisation):
            self._demander(carte)

    def _verifier_compteur(self, capteurs: str, compteur: int) -> None:
        """Un trou dans le compteur = événement perdu : redemander l'état complet.

        capteurs = "PLACES" (STM32 Bas) ou "RAMPE" (config.CARTE_RAMPE).
        """
        precedent = self._compteurs[capteurs]
        self._compteurs[capteurs] = compteur
        carte = "BAS" if capteurs == "PLACES" else self._carte_rampe

        if precedent is not None and compteur not in (precedent, (precedent + 1) & 0xFF):
            self.journal(f"T06 : événement IR perdu ({capteurs.lower()}, STM32 {carte}, "
                         f"compteur {precedent} -> {compteur}), état complet demandé")
            self._demander(carte)

    def _demander(self, carte: str) -> None:
        """Demande l'état complet d'une carte, au plus une fois par seconde."""
        suivi = self._suivi[carte]
        maintenant = self.horloge.monotone()

        if suivi["demande"] is not None and maintenant - suivi["demande"] < DELAI_ENTRE_DEMANDES_S:
            return

        suivi["demande"] = maintenant
        self.demander_synchronisation(CIBLES[carte])

    def _corriger(self, indice: int, presence: bool) -> tuple:
        """Correction du banc sur le vrai bus (config.IR_ETAGE1_... et IR_ETAGE2_...).

        Le STM32 Bas lit la présence à l'envers sur les deux étages (place vide
        lue « présent ») et l'ordre de l'étage 1 à l'envers (E1.1 lu comme
        E1.7). La correction est faite ici pour ne pas reflasher le Bas.
        Jamais en simulation : le faux STM32 donne déjà les bonnes valeurs.
        """
        if getattr(self.can, "simulate", True):
            return indice, presence

        if indice < NB_PLACES_PAR_ETAGE:
            if config.IR_ETAGE1_ORDRE_INVERSE:
                indice = NB_PLACES_PAR_ETAGE - 1 - indice
            if config.IR_ETAGE1_PRESENCE_INVERSEE:
                presence = not presence
        elif config.IR_ETAGE2_PRESENCE_INVERSEE:
            presence = not presence
        return indice, presence

    def _signaler_etages(self, etages: int) -> None:
        """Écrit dans le journal quand la fiabilité d'un étage change."""
        if etages == self._etages_fiables:
            return

        for bit, nom in ((0x01, "E1.1-E1.7"), (0x02, "E2.1-E2.7")):
            if (etages ^ self._etages_fiables) & bit:
                etat = "fiables de nouveau" if etages & bit else "NON FIABLES (ClickBoard, câble ou alimentation ?)"
                self.journal(f"T06 : places {nom} {etat}")

        self._etages_fiables = etages

    def _rendre_inconnu(self, carte: str, raison: str) -> None:
        """Les capteurs lus par cette carte deviennent inconnus."""
        if carte == "BAS":
            self._compteurs["PLACES"] = None
            if any(valeur is not None for valeur in self.places):
                self.journal(f"T06 : places inconnues — {raison}")
            for indice in range(NB_PLACES):
                self._changer_place(indice, None)

        if carte == self._carte_rampe:
            self._compteurs["RAMPE"] = None
            if self.rampe is not None:
                self.journal(f"T06 : rampe inconnue — {raison}")
            self._changer_rampe(None)

    def _changer_place(self, indice: int, valeur: bool | None) -> None:
        if self.places[indice] is valeur:
            return

        self.places[indice] = valeur
        nom = self._noms.get(indice)

        if nom is not None:
            if valeur is not None:          # « inconnu » est déjà écrit par _rendre_inconnu
                self.journal(f"T06 : IR {nom} {'présent' if valeur else 'absent'}")
            self.stationnement.presence_places[nom] = valeur
            self._prevenir(nom, valeur)

    def _changer_rampe(self, valeur: bool | None) -> None:
        if self.rampe is valeur:
            return

        self.rampe = valeur
        if valeur is not None:
            self.journal(f"T06 : IR rampe {'présent' if valeur else 'absent'}")
        self.stationnement.presence_rampe = valeur
        self._prevenir(RAMPE, valeur)

    def _prevenir(self, capteur: str, valeur: bool | None) -> None:
        for fonction in self._abonnes:
            fonction(capteur, valeur)
