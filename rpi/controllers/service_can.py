"""Service CAN : actif pendant toute l'utilisation de l'application.

Démarré une seule fois par main.py, arrêté à la fermeture. Il :
  - active l'interface can0 si elle est éteinte ;
  - envoie le heartbeat du RPi (0x040) toutes les 500 ms ;
  - reçoit les trames et les publie avec le signal trame_recue ;
  - indique l'état du bus avec le signal etat_change ;
  - rouvre le bus tout seul après une panne.

Tout se passe dans un fil d'exécution séparé : le heartbeat continue même si
l'interface est en veille ou occupée.

Les réglages viennent de config.py.
"""
import importlib.util
import logging
import subprocess
import threading
import time
from pathlib import Path

import can
from PyQt6.QtCore import QObject, pyqtSignal

log = logging.getLogger("can")


def _charger_config():
    """Trouve config.py dans le projet (celui qui contient SIMULER_CAN)."""
    racine = Path(__file__).resolve().parent.parent
    for chemin in [racine / "config.py", *sorted(racine.glob("*/config.py"))]:
        if (chemin.is_file()
                and "SIMULER_CAN" in chemin.read_text(encoding="utf-8")):
            spec = importlib.util.spec_from_file_location("config_can", chemin)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            log.info("Configuration CAN : %s", chemin)
            return module
    log.warning("config.py introuvable : valeurs par défaut (can0 réel)")
    return None


_config = _charger_config()

SIMULER = getattr(_config, "SIMULER_CAN", False)
INTERFACE = getattr(_config, "CAN_INTERFACE", "socketcan")
CANAL = getattr(_config, "CAN_CANAL", "can0")
CANAL_SIMULE = getattr(_config, "CAN_CANAL_SIMULE", "esa_sim")
HEARTBEAT_ACTIF = getattr(_config, "HEARTBEAT_ACTIF", True)
PERIODE_HEARTBEAT_S = getattr(_config, "PERIODE_HEARTBEAT_S", 0.5)
DELAI_PERTE_S = getattr(_config, "DELAI_PERTE_HEARTBEAT_S", 1.5)

VITESSE = 500000                  # bit/s
HEARTBEAT_RPI = 0x040
ETAT_RPI_PRET = 1
HEARTBEATS_STM = {0x041, 0x042, 0x043}   # HAUT, BAS, BORNE
DELAI_REOUVERTURE_S = 2.0


def _interface_active(canal: str) -> bool:
    """True si l'interface réseau existe et est allumée (UP)."""
    try:
        drapeaux = Path(f"/sys/class/net/{canal}/flags").read_text()
        return bool(int(drapeaux, 16) & 0x1)
    except (OSError, ValueError):
        return False


def _activer_interface(canal: str) -> bool:
    """Allume l'interface au besoin. Demande un sudo sans mot de passe."""
    if _interface_active(canal):
        return True
    commande = ["sudo", "-n", "ip", "link", "set", canal, "up",
                "type", "can", "bitrate", str(VITESSE), "restart-ms", "100"]
    try:
        resultat = subprocess.run(commande, capture_output=True, text=True,
                                  timeout=5)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.debug("Activation de %s impossible : %s", canal, e)
        return False
    if resultat.returncode != 0:
        log.debug("Activation de %s refusée : %s", canal,
                  resultat.stderr.strip())
        return False
    log.info("Interface %s activée à %d bit/s", canal, VITESSE)
    return True


class ServiceCan(QObject):
    # True  = une carte STM32 répond
    # None  = bus ouvert, mais aucune carte entendue
    # False = bus indisponible ou envoi impossible
    etat_change = pyqtSignal(object)
    trame_recue = pyqtSignal(int, bytes)      # identifiant, données

    def __init__(self):
        super().__init__()
        self._bus = None
        self._verrou = threading.Lock()       # protège l'accès au bus
        self._arret = threading.Event()
        self._fil = None
        self._compteur = 0
        self._envoi_ok = True
        self._dernier_stm = float("-inf")
        self._etat = "jamais publié"
        self._panne_signalee = False

    # --- API publique ---
    def demarrer(self) -> None:
        if self._fil is not None:
            return
        self._arret.clear()
        self._fil = threading.Thread(target=self._boucle, name="service-can",
                                     daemon=True)
        self._fil.start()

    def arreter(self) -> None:
        if self._fil is None:
            return
        self._arret.set()
        self._fil.join(timeout=7)
        self._fil = None

    def envoyer(self, can_id: int, data) -> bool:
        """Envoie une trame standard. Retourne False si l'envoi a échoué."""
        with self._verrou:
            if self._bus is None:
                return False
            try:
                self._bus.send(can.Message(arbitration_id=can_id, data=data,
                                           is_extended_id=False))
            except (can.CanError, OSError) as e:
                if self._envoi_ok:            # une seule ligne par panne
                    log.warning("Envoi CAN impossible : %s", e)
                self._envoi_ok = False
                return False
            self._envoi_ok = True
            return True

    # --- Fil d'exécution ---
    def _ouvrir(self) -> bool:
        try:
            if SIMULER:
                bus = can.Bus(interface="virtual", channel=CANAL_SIMULE)
            else:
                if INTERFACE == "socketcan" and not _activer_interface(CANAL):
                    raise OSError(f"interface {CANAL} éteinte ou absente")
                bus = can.Bus(interface=INTERFACE, channel=CANAL)
        except Exception as e:
            if not self._panne_signalee:
                log.warning("Bus CAN indisponible : %s", e)
                self._panne_signalee = True
            return False
        with self._verrou:
            self._bus = bus
            self._envoi_ok = True
        self._panne_signalee = False
        log.info("Bus CAN ouvert (%s)", "simulé" if SIMULER else CANAL)
        return True

    def _fermer(self) -> None:
        with self._verrou:
            bus, self._bus = self._bus, None
        self._dernier_stm = float("-inf")
        if bus is not None:
            try:
                bus.shutdown()
            except Exception as e:
                log.debug("Fermeture du bus : %s", e)

    def _publier_etat(self) -> None:
        if self._bus is None or not self._envoi_ok:
            etat = False
        elif time.monotonic() - self._dernier_stm <= DELAI_PERTE_S:
            etat = True
        else:
            etat = None
        if etat is not self._etat:
            self._etat = etat
            self.etat_change.emit(etat)

    def _boucle(self) -> None:
        prochain_hb = time.monotonic()
        while not self._arret.is_set():
            if self._bus is None and not self._ouvrir():
                self._publier_etat()
                self._arret.wait(DELAI_REOUVERTURE_S)
                continue
            try:
                maintenant = time.monotonic()
                if HEARTBEAT_ACTIF and maintenant >= prochain_hb:
                    prochain_hb = maintenant + PERIODE_HEARTBEAT_S
                    if self.envoyer(HEARTBEAT_RPI,
                                    [self._compteur, ETAT_RPI_PRET]):
                        self._compteur = (self._compteur + 1) % 256

                message = self._bus.recv(timeout=0.05)
                if message is not None and not (message.is_extended_id
                                                or message.is_error_frame
                                                or message.is_remote_frame):
                    if message.arbitration_id in HEARTBEATS_STM:
                        self._dernier_stm = time.monotonic()
                    self.trame_recue.emit(message.arbitration_id,
                                          bytes(message.data))
                self._publier_etat()
            except (can.CanError, OSError) as e:
                log.warning("Erreur CAN, réouverture du bus : %s", e)
                self._fermer()
                self._publier_etat()
                self._arret.wait(DELAI_REOUVERTURE_S)
        self._fermer()