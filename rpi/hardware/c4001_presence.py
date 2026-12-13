"""
Capteur de presence C4001, I2C, branche sur P12 (PMOD I2C Type 6) du Pi-CAN_PWM.

Cablage (interrupteur du capteur sur I2C, puis coupe et remets l'alimentation) :
    P12 broche 3 (SCL)  -> C/R du capteur
    P12 broche 4 (SDA)  -> D/T du capteur
    P12 broche 5 (GND)  -> GND
    P12 broche 6 (3V3)  -> VIN / +

Utilisation :
    from c4001_presence import presence

    etat = presence()   # True = quelqu'un, False = personne, None = capteur muet

Les reglages sont ci-dessous. Apres les avoir modifies, applique-les UNE fois
(ils sont sauvegardes dans la Flash du capteur) :
    python3 c4001_presence.py --configurer

Autres commandes :
    python3 c4001_presence.py            # affiche les changements d'etat
    python3 c4001_presence.py --lire     # affiche la config actuelle du capteur
"""
import sys
import time

try:
    from smbus2 import SMBus
except ImportError:
    from smbus import SMBus

# ======================= REGLAGES =======================
BUS_I2C = 1                       # /dev/i2c-1 (GPIO2 = SDA, GPIO3 = SCL)
ADRESSE = None                    # None = essaie 0x2A puis 0x2B

PORTEE_MAX = 2.0                  # m (la lib DFRobot annonce 2.4 min en I2C)
DISTANCE_DECLENCHEMENT = 1.4      # m, doit etre <= PORTEE_MAX - 0.6
SENSIBILITE_MAINTIEN = 5          # 0-9, facilite de continuer a voir quelqu'un
SENSIBILITE_DECLENCHEMENT = 5     # 0-9, facilite de detecter (datasheet : 2-6)
LATENCE_CONFIRMATION = 0.3        # s avant de dire "quelqu'un" (0 a 2)
LATENCE_DISPARITION = 2.0         # s avant de dire "personne" (2 min en I2C)
# ========================================================

# Registres (DFRobot_C4001.h)
_REG_STATUS = 0x00
_REG_CTRL0 = 0x01
_REG_CTRL1 = 0x02
_REG_RESULTAT = 0x10
_REG_SENS_DECL = 0x20
_REG_SENS_MAINTIEN = 0x21
_REG_DELAI_DECL = 0x22            # unite 0.01 s
_REG_DELAI_MAINTIEN = 0x23        # 2 octets, unite 0.5 s
_REG_PORTEE_MIN = 0x25            # 2 octets, cm
_REG_PORTEE_MAX = 0x27            # 2 octets, cm
_REG_PORTEE_DECL = 0x29           # 2 octets, cm

_DEMARRER = 0x55
_ARRETER = 0x33
_SAUVEGARDER = 0x5C
_CHANGER_MODE = 0x3B

_bus = None
_adresse = None
_prochain_essai = 0.0


# ---------- Fonction principale ----------
def presence():
    """True = quelqu'un, False = personne, None = capteur introuvable."""
    global _prochain_essai

    if _bus is None:
        if time.time() < _prochain_essai:
            return None
        try:
            _ouvrir()
        except (RuntimeError, OSError):
            _prochain_essai = time.time() + 2
            return None

    try:
        return bool(_lire(_REG_RESULTAT)[0] & 0x01)
    except OSError:
        fermer()
        return None


def fermer():
    global _bus, _adresse
    if _bus is not None:
        _bus.close()
        _bus = None
        _adresse = None


# ---------- Configuration ----------
def configurer():
    """Ecrit les reglages dans le capteur (Flash), puis relit pour verifier."""
    if DISTANCE_DECLENCHEMENT > PORTEE_MAX - 0.6 + 1e-9:
        raise ValueError("DISTANCE_DECLENCHEMENT doit etre <= PORTEE_MAX - 0.6")
    if not 0 <= LATENCE_CONFIRMATION <= 2:
        raise ValueError("LATENCE_CONFIRMATION : 0 a 2 s")
    if not 2 <= LATENCE_DISPARITION <= 1500:
        raise ValueError("LATENCE_DISPARITION : 2 a 1500 s")
    for s in (SENSIBILITE_MAINTIEN, SENSIBILITE_DECLENCHEMENT):
        if not 0 <= s <= 9:
            raise ValueError("Sensibilite : 0 a 9")
    if _bus is None:
        _ouvrir()

    voulu = {
        "portee_min_cm": (_REG_PORTEE_MIN, 2, 60),
        "portee_max_cm": (_REG_PORTEE_MAX, 2, round(PORTEE_MAX * 100)),
        "declench_cm": (_REG_PORTEE_DECL, 2, round(DISTANCE_DECLENCHEMENT * 100)),
        "sens_maintien": (_REG_SENS_MAINTIEN, 1, SENSIBILITE_MAINTIEN),
        "sens_declench": (_REG_SENS_DECL, 1, SENSIBILITE_DECLENCHEMENT),
        "delai_declench": (_REG_DELAI_DECL, 1, round(LATENCE_CONFIRMATION * 100)),
        "delai_maintien": (_REG_DELAI_MAINTIEN, 2, round(LATENCE_DISPARITION * 2)),
    }

    _commande(_REG_CTRL0, _ARRETER)
    try:
        if _lire(_REG_STATUS)[0] & 0x02:          # en mode vitesse/distance
            _commande(_REG_CTRL1, _CHANGER_MODE)  # retour en mode presence
            _commande(_REG_CTRL0, _ARRETER)
        for registre, taille, valeur in voulu.values():
            _ecrire(registre, list(valeur.to_bytes(taille, "little")))
        _commande(_REG_CTRL0, _SAUVEGARDER)
    finally:
        _commande(_REG_CTRL0, _DEMARRER)

    lu = lire_config()
    print("Verification (valeurs brutes du capteur) :")
    for nom, (_, _, valeur) in voulu.items():
        etat = "ok       " if lu[nom] == valeur else "ATTENTION"
        print(f"  {etat} {nom:<15} voulu={valeur:<5} lu={lu[nom]}")


def lire_config():
    """Config du capteur, en valeurs brutes (cm, 0.01 s, 0.5 s)."""
    if _bus is None:
        _ouvrir()
    champs = {
        "portee_min_cm": (_REG_PORTEE_MIN, 2),
        "portee_max_cm": (_REG_PORTEE_MAX, 2),
        "declench_cm": (_REG_PORTEE_DECL, 2),
        "sens_maintien": (_REG_SENS_MAINTIEN, 1),
        "sens_declench": (_REG_SENS_DECL, 1),
        "delai_declench": (_REG_DELAI_DECL, 1),
        "delai_maintien": (_REG_DELAI_MAINTIEN, 2),
    }
    return {
        nom: int.from_bytes(bytes(_lire(registre, taille)), "little")
        for nom, (registre, taille) in champs.items()
    }


# ---------- Interne ----------
def _ouvrir():
    global _bus, _adresse
    bus = SMBus(BUS_I2C)
    for adresse in ([ADRESSE] if ADRESSE else [0x2A, 0x2B]):
        try:
            bus.read_i2c_block_data(adresse, _REG_STATUS, 1)
        except OSError:
            continue
        _bus, _adresse = bus, adresse
        return
    bus.close()
    raise RuntimeError(
        "Capteur introuvable en I2C : verifie l'interrupteur, le cablage "
        "sur P12 et la commande 'i2cdetect -y 1'."
    )


def _lire(registre, taille=1):
    return _bus.read_i2c_block_data(_adresse, registre, taille)


def _ecrire(registre, octets):
    _bus.write_i2c_block_data(_adresse, registre, octets)
    time.sleep(0.05)


def _commande(registre, code):
    _ecrire(registre, [code])
    time.sleep(1.0)               # laisse le temps au capteur d'executer


# ---------- Test en ligne de commande ----------
if __name__ == "__main__":
    try:
        if "--configurer" in sys.argv:
            configurer()
        elif "--lire" in sys.argv:
            for cle, val in lire_config().items():
                print(f"{cle:<15} {val}")
        else:
            noms = {True: "il y a quelqu'un", False: "personne", None: "inconnu"}
            precedent = "init"
            while True:
                etat = presence()
                if etat != precedent:
                    print(f"[{time.strftime('%H:%M:%S')}] {noms[etat]}")
                    precedent = etat
                time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        fermer()