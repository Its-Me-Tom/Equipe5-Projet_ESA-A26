"""Accès au bus CAN du Raspberry Pi (python-can) — classe du labo 5."""

import errno
from collections import deque

import can

import config

# Trames qui attendent que la file d'envoi du noyau se libère
TAILLE_FILE_ENVOI = 64


class CanManager:
    """Ouvre le bus CAN, envoie et reçoit des trames.

    En simulation, le bus est un bus virtuel de python-can : le faux STM32
    (simulation/faux_stm32.py) y est branché lui aussi. Le reste du
    programme ne voit aucune différence avec le vrai bus can0.

    C'est le gestionnaire CAN UNIQUE du Raspberry Pi : les modules des
    coéquipiers doivent l'utiliser au lieu d'ouvrir leur propre bus.
    """

    def __init__(self, simulate: bool | None = None):
        self.simulate = config.SIMULER_CAN if simulate is None else simulate
        self.bus = None
        self.last_error = ""
        self._sequence = 0
        self._file_envoi = deque(maxlen=TAILLE_FILE_ENVOI)
        self.trames_perdues = 0             # retirées d'une file d'envoi pleine

    def connect(self) -> bool:
        """Ouvre le bus. Retourne False si l'interface n'est pas disponible."""
        try:
            if self.simulate:
                self.bus = can.Bus(interface="virtual", channel=config.CAN_CANAL_SIMULE)
            else:
                self.bus = can.Bus(interface=config.CAN_INTERFACE, channel=config.CAN_CANAL)

            return True

        except Exception as error:   # can0 absent, interface down, etc.
            self.bus = None
            self.last_error = str(error)
            return False

    def disconnect(self):
        """Ferme le bus."""
        if self.bus is not None:
            try:
                self.bus.shutdown()
            except Exception:
                pass
            self.bus = None

        self._file_envoi.clear()

    def is_connected(self) -> bool:
        return self.bus is not None

    def next_sequence(self) -> int:
        """Retourne un numéro de séquence de 0 à 254.

        0xFF est réservé aux états spontanés des STM32.
        """
        self._sequence = (self._sequence + 1) % 255
        return self._sequence

    def send(self, can_id: int, data: list) -> bool:
        """Envoie une trame standard (11 bits). Retourne False si échec.

        La file d'envoi du noyau pour can0 ne garde que 10 trames
        (txqueuelen). Une rafale (ex. les 17 consignes de T07 au démarrage)
        la remplit : « No buffer space available ». La trame attend alors
        dans la file du programme et part au tour suivant (receive() appelle
        vider_envoi()). L'ordre des trames est gardé.
        """
        if self.bus is None:
            self.last_error = "Bus CAN non connecté"
            return False

        if len(self._file_envoi) == TAILLE_FILE_ENVOI:
            self.trames_perdues += 1        # la plus ancienne est retirée

        self._file_envoi.append(can.Message(arbitration_id=can_id, data=data, is_extended_id=False))
        return self.vider_envoi()

    def vider_envoi(self) -> bool:
        """Envoie les trames en attente, dans l'ordre.

        Retourne False si le bus a rejeté une trame pour une autre raison
        que la file pleine (la trame est alors abandonnée).
        """
        while self._file_envoi and self.bus is not None:
            try:
                self.bus.send(self._file_envoi[0])

            except (can.CanError, OSError) as error:
                self.last_error = str(error)

                if _file_pleine(error):
                    return True             # nouvel essai au prochain tour

                self._file_envoi.popleft()
                return False

            self._file_envoi.popleft()

        return True

    def trames_en_attente(self) -> int:
        return len(self._file_envoi)

    def receive(self):
        """Retourne la prochaine trame reçue, ou None s'il n'y en a pas.

        Ne bloque jamais : la boucle du service l'appelle à chaque tour.
        Envoie d'abord les trames restées dans la file d'envoi.
        """
        if self.bus is None:
            return None

        self.vider_envoi()

        try:
            return self.bus.recv(timeout=0)

        except (can.CanError, OSError) as error:   # can0 tombé
            self.last_error = str(error)
            self.disconnect()
            return None


def _file_pleine(error) -> bool:
    """True si l'envoi a échoué seulement parce que la file d'envoi est pleine."""
    code = getattr(error, "error_code", None) or getattr(error, "errno", None)
    return code == errno.ENOBUFS or "buffer full" in str(error).lower()
