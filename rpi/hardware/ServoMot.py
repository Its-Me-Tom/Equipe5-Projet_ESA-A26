"""Pilote minimal du PCA9685 (I2C, adresse 0x40) du Pi-CAN_PWM.

    from hardware import pca9685
    pca9685.definir_rapport(4, 50)    # canal 4 (P5) à 50 %
    pca9685.fermer()

ouvrir()    Ouvre le bus I2C et règle la fréquence (1000 Hz). 
            Lève RuntimeError si le PCA9685 est introuvable.

definir_rapport(canal, pct)     Règle le rapport cyclique de 
                                0 à 100 %. Lève OSError si le bus échoue.

"""
import time

try:
    from smbus2 import SMBus
except ImportError:
    from smbus import SMBus

# ======================= REGLAGES =======================
BUS_I2C = 1
ADRESSE = 0x40
FREQUENCE_HZ = 600     # moteur DC : 1000 (max ~1526). Servo : mettre 50.
CANAL_P5 = 4            # PWM5 = LED4 du PCA9685
# ========================================================

_MODE1 = 0x00
_PRESCALE = 0xFE
_LED0_ON_L = 0x06

_bus = None


def ouvrir(frequence_hz=FREQUENCE_HZ):
    """Ouvre le bus et règle la fréquence. Lève RuntimeError si introuvable."""
    global _bus
    if _bus is not None:
        return
    bus = SMBus(BUS_I2C)
    try:
        bus.read_byte_data(ADRESSE, _MODE1)          # test de présence
        prescale = round(25_000_000 / (4096 * frequence_hz)) - 1
        prescale = max(3, min(255, prescale))
        bus.write_byte_data(ADRESSE, _MODE1, 0x10)   # veille (requis pour PRESCALE)
        bus.write_byte_data(ADRESSE, _PRESCALE, prescale)
        bus.write_byte_data(ADRESSE, _MODE1, 0x20)   # réveil + auto-incrément
        time.sleep(0.005)
        bus.write_byte_data(ADRESSE, _MODE1, 0xA0)   # restart
    except OSError as e:
        bus.close()
        raise RuntimeError(f"PCA9685 introuvable à 0x{ADRESSE:02X} : {e}")
    _bus = bus


def definir_rapport(canal, pourcentage):
    """Rapport cyclique 0..100 % sur un canal (0..15). Lève OSError si le bus échoue."""
    pct = max(0.0, min(100.0, float(pourcentage)))
    if pct <= 0:
        donnees = [0, 0, 0, 0x10]                    # forcé à 0
    elif pct >= 100:
        donnees = [0, 0x10, 0, 0]                    # forcé à 1
    else:
        off = max(1, min(4095, round(pct * 4096 / 100)))
        donnees = [0, 0, off & 0xFF, off >> 8]
    _bus.write_i2c_block_data(ADRESSE, _LED0_ON_L + 4 * canal, donnees)


def fermer(canal=CANAL_P5):
    """Arrête le canal puis ferme le bus."""
    global _bus
    if _bus is not None:
        try:
            definir_rapport(canal, 0)
        except OSError:
            pass
        _bus.close()
        _bus = None


def invalider():
    """Ferme le bus sans écrire (après une erreur), pour réessayer ensuite."""
    global _bus
    if _bus is not None:
        try:
            _bus.close()
        except OSError:
            pass
        _bus = None