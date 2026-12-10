# Projet STM32 — Bas, Haut et Borne

Les trois projets `STM32_Bas`, `STM32_Haut` et `STM32_Borne` ont le même
code et le même `.ioc`. La seule différence est la ligne
`#define CARTE ...` dans `Core/Commun/carte_config.h`.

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
│       ├── T07_Eclairage/      T07, Tom : DEL des places et éclairage
│       │   └── t07_eclairage.c/.h
│       └── T08_T10_Mecanique/  T08-T10, Sam : élévation, rotation, bras
│           ├── t08_t10_mecanique.c/.h   point d'entrée (Init, Task, CAN)
│           └── Moteur_Step, Module_ASC, Module_ROT, Drive_DC,
│               Detecteur_Etage, Types_Communs   (code de Sam)
└── Drivers/
    ├── BSP/                    PILOTES DE MATÉRIEL (un dossier par composant)
    │   ├── APA102/             T07, Tom : barre de 15 DEL APA102
    │   │   └── apa102.c/.h
    │   ├── ClickBoard_IO_MUX/  ClickBoard PCB-04 (pilotes du cours)
    │   ├── TCA6416A/           expandeur d'E/S de la ClickBoard
    │   └── MCP3423/            ADC de la ClickBoard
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
6. Recopier les changements dans les trois projets (Bas, Haut, Borne).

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

## T08-T10 en bref (Sam, STM32 Haut)

- Code de la branche `sam` copié tel quel dans `Core/Taches/T08_T10_Mecanique`.
  `t08_t10_mecanique.c` reprend l'initialisation et la boucle de son `main.c`.
- Actif seulement sur le Haut (`T08_T10_ACTIF`). Sur le Bas et la Borne,
  le code est compilé mais ne fait rien.
- Broches : élévation PD12 STEP / PD13 DIR; rotation PC4 STEP / PB0 DIR;
  bras PD14 DIR / PD15 ENABLE; ClickBoard des détecteurs d'étage sur I2C3
  (PA8 SCL, PC9 SDA, mikroBUS 1).
- I2C3 est dans le `.ioc` (fichiers `i2c.c/.h`), commun aux trois cartes :
  le Bas en aura besoin pour sa ClickBoard des IR.
- Toute trame `ARRET_*` coupe les trois moteurs.
- Sans ClickBoard, la carte démarre quand même : l'élévation refuse
  simplement tout mouvement.
- `T08_T10_TEST_BOUTON = 1` : essai de Sam sans CAN, le bouton bleu
  déploie puis retracte le bras.
- Reste à faire : réception de `ELEVATION_CMD`, `ROTATION_CMD`, `BRAS_CMD`
  et réponses `*_ETAT` (voir l'en-tête de `t08_t10_mecanique.c`).
