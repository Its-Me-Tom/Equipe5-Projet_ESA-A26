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
│       ├── T01_Luminosite/     T01, David : capteur de lumière (Borne)
│       │   └── t01_luminosite.c/.h
│       ├── T05_Impression/     T05, David : billet sur l'imprimante (Borne)
│       │   └── t05_impression.c/.h
│       ├── T06_Detection/      T06 : capteurs IR des 14 places (Bas)
│       │   └── t06_detection.c/.h
│       └── T07_Eclairage/      T07, Tom : DEL des places et éclairage
│           └── t07_eclairage.c/.h
└── Drivers/
    ├── BSP/                    PILOTES DE MATÉRIEL (un dossier par composant)
    │   ├── APA102/             T07, Tom : barre de 15 DEL APA102
    │   │   └── apa102.c/.h
    │   ├── CapteurDeLumiere/   T01, David : photorésistance (LDR_Read)
    │   ├── ThermalPrinter/     T05, David : imprimante MC206H (TP_PrintTicket)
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

## T01 et T05 en bref (David, STM32 Borne)

- Pilotes de David (branche `David`, projet `Code_borne_C`) copiés tels
  quels dans `Drivers/BSP/CapteurDeLumiere` et `Drivers/BSP/ThermalPrinter`.
  Seul changement : `LDR_TEST_USB` à 0 (le projet n'a pas l'USB).
- T01 : photorésistance sur PC5 (ADC1_IN15). `LUMINOSITE_ETAT` (0x320,
  DLC 2, valeur 0 à 4095, octet faible d'abord) toutes les 500 ms et tout
  de suite sur `SYNCHRO_CMD` (0x01 ou 0x03). Moyenne de 4 lectures.
- T05 : imprimante MC206H sur USART3 (PD8 TX, PB11 RX, 9600 bauds).
  Le RPi envoie `IMPRESSION_CMD` (0x360) et `IMPRESSION_DATE` (0x361) avec
  la même séquence. La Borne répond `IMPRESSION_ETAT` (0x230) :
  « validée » (résultat 1), puis « envoyée » (résultat 2) une fois le
  billet parti sur l'UART; ou une seule réponse « erreur » (résultat 0)
  avec un code (`t05_impression.h`).
- Billet : « TICKET », numéro sur 6 chiffres, code-barres Code128 du
  même numéro, date et heure.
- L'impression bloque la boucle pendant l'envoi sur l'UART (environ 1 ms
  par octet) : les DEL et le CAN attendent ce temps-là.
- L'imprimante ne répond rien : « envoyée » ne garantit pas que le papier
  est sorti (imprimante débranchée ou sans papier).
