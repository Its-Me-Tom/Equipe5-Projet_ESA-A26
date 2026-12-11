# Projet STM32 — Bas, Haut et Borne

Les trois projets `STM32_Bas`, `STM32_Haut` et `STM32_Borne` ont le même
code et le même `.ioc`. La seule différence est la ligne
`#define CARTE ...` dans `Core/Commun/carte_config.h`.

Exception : le code des moteurs de Sam (T08-T10) est seulement dans
`STM32_Haut` (dossier `Core/Taches/T08_T10_Mecanique`, pilotes
`ClickBoard_IO_MUX` et `MCP3423`, section T08-T10 de `carte_config.h`,
appels dans `main.c` et `can_esa.c`).

Exception : le code de David pour la borne (T01 luminosité, T05
imprimante) est seulement dans `STM32_Borne` (dossiers
`Core/Taches/T01_Luminosite` et `T05_Impression`, pilotes
`CapteurDeLumiere` et `ThermalPrinter`, section T01/T05 de
`carte_config.h`, appels dans `main.c` et `can_esa.c`, UART3 à 9600 bauds
et ADC à 480 cycles dans `usart.c`, `adc.c` et le `.ioc`).

Exception : l'IR et les DEL de la rampe (PCB-09) sont seulement dans
`STM32_Bas` (dossier `Core/Taches/T06_Rampe`, section « rampe » de
`carte_config.h`, appels dans `main.c` et `can_esa.c`). Le protocole met
la rampe sur le Haut, mais le Haut n'est pas branché.

## Arborescence

Même organisation que le projet LitDeClous : les pilotes de matériel dans
`Drivers/BSP/<Nom>/`, le code de l'application dans `Core/`.

```
STM32_Xxx/
├── Core/
│   ├── Inc/ Src/ Startup/      Généré par CubeMX. Seul main.c est modifié,
│   │                           dans les zones USER CODE.
│   ├── Commun/                 PARTIE COMMUNE (toute l'équipe)
│   │   ├── carte_config.h      Choix de la carte + une section par tâche
│   │   ├── protocole_can.h     Identifiants du protocole CAN v1.6
│   │   └── can_esa.c/.h        Gestionnaire CAN unique, heartbeat
│   └── Taches/                 UN DOSSIER PAR TÂCHE
│       ├── T06_Detection/      T06 : capteurs IR des 14 places (Bas)
│       │   └── t06_detection.c/.h
│       ├── T06_Rampe/          T06 : IR et DEL de la rampe (Bas seulement)
│       │   └── ir_rampe.c/.h
│       └── T07_Eclairage/      T07, Tom : DEL des places et éclairage
│           └── t07_eclairage.c/.h
└── Drivers/
    ├── BSP/                    PILOTES DE MATÉRIEL (un dossier par composant)
    │   ├── APA102/             T07, Tom : barre de 15 DEL APA102
    │   │   └── apa102.c/.h
    │   └── TCA6416A/           expandeur d'E/S de la ClickBoard (T06)
    ├── CMSIS/                  ST, ne pas modifier
    └── STM32F4xx_HAL_Driver/   ST, ne pas modifier
```

Un pilote (`Drivers/BSP`) parle à un composant et ne connaît rien du
projet. Une tâche (`Core/Taches`) contient la logique du projet et
utilise les pilotes.

## Ajouter une tâche

1. Créer `Core/Taches/TXX_Nom/` avec `tXX_nom.c` et `tXX_nom.h`.
   Un nouveau composant va dans `Drivers/BSP/<Composant>/`.
2. Ajouter le dossier aux chemins d'inclusion : clic droit sur le projet >
   Properties > C/C++ Build > Settings > MCU GCC Compiler > Include paths,
   pour **Debug et Release**.
3. Ajouter sa section dans `carte_config.h`.
4. Dans `can_esa.c`, ajouter ses ID dans `ids_acceptes[]` et sa fonction
   de réception dans `recepteurs[]` (« POINT DE BRANCHEMENT » 1 et 2).
   Si la tâche a des conditions de reprise après un arrêt, ajouter
   `{ verifier, appliquer }` dans `rearmements[]` (point 3).
5. Dans `main.c`, appeler `XX_Init()` avant `CanEsa_Init()` et `XX_Task()`
   dans la boucle.
6. Recopier les changements dans les trois projets (Bas, Haut, Borne),
   sauf ceux de T08-T10 (Haut seulement) et de T01/T05 (Borne seulement).

Règles : un seul gestionnaire CAN par carte, rien de long sous
interruption, pas de `HAL_Delay()` dans la boucle principale.

## Arrêt et réarmement (partie commune, `can_esa.c`)

- Toute trame `ARRET_*` (0x001 à 0x004) verrouille la carte : heartbeat
  « arrêt verrouillé », puis la trame continue vers les tâches pour que
  chacune arrête ce qui la concerne.
- Défaut critique local : appeler `CanEsa_DeclencherArret(motif, source,
  détail)`. La carte envoie son `ARRET_*` et s'arrête elle-même.
- `REARMEMENT_CMD` (0x050) : `can_esa.c` consulte `rearmements[]`. Si
  aucune tâche ne refuse, il appelle les `appliquer`, remet « prêt » et
  répond accepté; sinon il répond refusé avec le motif de la tâche.
  Aucun mouvement n'est relancé.

## T07 en bref

- Barre de DEL : SPI1 (PA5 = CLOCK, PA7 = DATA) par le PMOD type 2 et le
  PCB-11. PE3 (CS de l'accéléromètre) reste haute. PE0 (OE du PCB-11) ne
  doit jamais être mise à 0.
- DEL paires : places. DEL impaires : éclairage blanc.
- Chaque carte pilote la plaque la plus proche (choix de l'équipe 5) :
  Borne = places 1-7 et niveau 0; Bas = places 8-14 et niveau 1;
  Haut = toit, niveau 2, DEL paires en décoration (`T07_DISCO`).
- `T07_MODE_DEMO = 1` dans `carte_config.h` : démonstration sans RPi.
- Arrêt : DEL de places en jaune clignotant (`T07_JAUNE_SUR_ARRET`),
  couleurs rétablies quand le réarmement est accepté.
- DEL de la Discovery (sauf sur le Haut) : vert = heartbeat,
  orange = RPi présent, rouge = erreur CAN.

## T06 en bref (STM32 Bas)

- Actif seulement sur le Bas (`T06_ACTIF`). Sur le Haut et la Borne,
  le code est compilé mais ne fait rien.
- I2C3 (mikroBUS 1) et I2C1 (mikroBUS 2) servent aux deux ClickBoards IR.
- Une ClickBoard (PCB-04) par plaque de stationnement (PCB-03, via PCB-06) :
  - mikroBUS 1 (I2C3 PA8/PC9, PWM PB1 = TIM3_CH4) : étage 2, places 8 à 14
  - mikroBUS 2 (I2C1 PB6/PB9, PWM PA1 = TIM2_CH2) : étage 1, places 1 à 7
- Câblage : ClickBoard J1 -> IR_IN (récepteurs), J2 -> IR_PWM (émetteurs).
  Cavaliers « Mode » de la ClickBoard sur PWM. Adresse 0x20 ou 0x21
  (le code essaie les deux).
- Le PWM 38 kHz (50 %) part du mikroBUS et passe par le multiplexeur : un seul
  émetteur allumé à la fois. Le code choisit un canal (P1.0-P1.2), attend
  `T06_ATTENTE_US`, puis lit le récepteur (P0.x, à 0 = voiture).
- Un changement est publié après `T06_LECTURES_CONFIRMATION` lectures
  identiques (environ 30 ms) : `IR_BAS_CHANGEMENT` (0x300).
- `IR_BAS_COMPLET` (0x301) : au démarrage, sur `IR_LECTURE_CMD` (0x302),
  sur `SYNCHRO_CMD` (0x01 ou 0x03), toutes les 60 s et quand la validité
  change. Validité 0 si une ClickBoard ne répond pas (reconnexion toutes
  les 2 s).
- Ordre des capteurs et polarité dans `carte_config.h`
  (`T06_CANAUX_MIKROBUS1/2`, `T06_PRESENCE_NIVEAU_BAS`).
- Le pilote TCA6416A (de Sam) inverse les ports dans ses fonctions par broche;
  T06 n'utilise que les fonctions par port et ne modifie pas le pilote.
- Périphériques ajoutés au `.ioc` : I2C1, TIM2 CH2, TIM3 CH4.

## Rampe en bref (STM32 Bas, `Core/Taches/T06_Rampe`)

- `IR_Rampe_Init()` avant `CanEsa_Init()`, `IR_Rampe()` dans la boucle.
  Séparé du code des 14 places.
- PCB-09 (J1) sur les PMOD P11 et P9 du PCB-12 :

  | J1 du PCB-09 | PMOD | Broche STM32 |
  |---|---|---|
  | 1 P3V3 | P11 br. 6 | 3,3 V |
  | 2 IR_PWM | P11 br. 1 (IO1_T6) | PB14 = TIM12_CH1, 38 kHz |
  | 3 IR_OUT | P11 br. 2 (IO2_T6) | PC8, entrée |
  | 4 GLED | P9 br. 1 (IO1_T3) | PC4, sortie (DEL allumée à 0) |
  | 5 RLED | P9 br. 4 (IO2_T3) | PB0, sortie (DEL allumée à 0) |
  | 6 GND | P11 br. 5 | GND |

- Pas sur P10 : PD12 à PD15 sont les DEL de la Discovery, utilisées pour
  le diagnostic du CAN. P9 br. 2-3 (TX/RX) ne sont pas reliées (R5/R6 non
  montées) et P11 br. 3-4 sont l'I2C3 de la ClickBoard du mikroBUS 1.
- Ces broches et TIM12 ne sont pas dans le `.ioc` : `ir_rampe.c` les
  configure lui-même. Ne pas les attribuer dans CubeMX.
- Mesure toutes les 10 ms, comme les places : porteuse allumée 600 µs puis
  lecture. La porteuse est ensuite éteinte 600 µs et IR_OUT relu, pour le
  diagnostic seulement. 3 mesures identiques pour un changement (≈ 30 ms).
- Trames : `IR_ENTREE_CHANGEMENT` (0x310), `IR_ENTREE_COMPLET` (0x311) au
  démarrage, sur `IR_LECTURE_CMD` (cible 1, 2 ou 0xFF), sur `SYNCHRO_CMD`,
  toutes les 60 s et quand la validité change.
- 0x311 a 6 octets : les 3 du protocole, puis 3 de diagnostic (DB3 : bit 0
  porteuse reçue, bit 1 IR_OUT à 0 émetteur éteint, bit 2 timer démarré;
  DB4 : porteuse reçue sur les 16 dernières mesures; DB5 : IR_OUT à 0
  émetteur éteint sur les 16 dernières). Le RPi lit seulement les 3 premiers.
  `rpi/tests_rpi/test_T06/test_t06_03_rampe.py` les affiche et dit quoi faire.
- DEL de la rampe (règle locale, aucune trame prévue) : verte = libre,
  rouge = véhicule, rouge clignotante = non fiable ou carte en arrêt.
- Polarité : `RAMPE_PRESENCE_SI_RECU` dans `carte_config.h` (1 = véhicule
  présent quand la porteuse est reçue, IR renvoyé par le véhicule; 0 =
  l'inverse). Le test T06-03 indique la bonne valeur.
