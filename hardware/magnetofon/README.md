# SAKRA-MGF – dálkové ovládání magnetofonu

Převodník mezi počítačem (USB) a konektorem dálkového ovládání kazetového magnetofonu. SAKRA s ním
převine kazetu na začátek, nahraje celou stranu a na konci pásky zastaví – bez obsluhy. Ze stavových
výstupů ví, co mechanika dělá, a z pulzů cívky, kde na pásce je.

První cílový magnetofon: **TASCAM 122 MKIII** (platí i pro 112 MKII a 112R MKII, které mají navíc END a
R.PLAY). Další (Tesla SP 210) přibude podle jeho schématu.

```
PC (SAKRA) ──USB── Raspberry Pi Pico ──optočleny── DB-25 REMOTE CONTROL magnetofonu
                                                    (vstupy PLAY/FF/REW/PAUSE/STOP/RTZ, stavové výstupy,
                                                     směr pásky, pulzy cívky, +5 V a GND magnetofonu)
zvuk: magnetofon LINE OUT ── zvuková karta (beze změny)
```

**Galvanické oddělení.** Strana magnetofonu je napájená z jeho vlastních +5 V (pin 25, max. 50 mA),
strana Pica z USB. Počítač a magnetofon tak nemají přes ovládání společnou zem a do nahrávky
nepřibude brum ze zemní smyčky.

**Nahrávání na kazetu (REC) převodník neumí.** Vstup REC (pin 6) se nezapojuje a firmware ho nezná,
takže archivní kazetu nejde omylem přemazat.

## Konektor REMOTE CONTROL (TASCAM 122 MKIII)

Podle návodu k magnetofonu (strana 9). Vstup se aktivuje spojením se zemí na **aspoň 24 ms**
(převodník drží 60 ms). Výstupy jsou aktivní v nule.

| Pin | Signál | Směr | Zapojení | GPIO Pica |
|---|---|---|---|---|
| 1 | PLAY IN | do magnetofonu | ano | GP2 |
| 2 | FF IN | do magnetofonu | ano | GP3 |
| 3 | REW IN | do magnetofonu | ano | GP4 |
| 4 | PAUSE IN | do magnetofonu | ano | GP5 |
| 5 | STOP IN | do magnetofonu | ano | GP6 |
| 6 | REC IN | do magnetofonu | **ne** (ochrana kazety) | – |
| 21 | RTZ IN (převinout na 00 00) | do magnetofonu | ano | GP7 |
| 9 | UP/DOWN OUT (1 = vpřed) | z magnetofonu | ano | GP16 |
| 11 | F.PLAY TALLY OUT | z magnetofonu | ano | GP10 |
| 12 | FF TALLY OUT | z magnetofonu | ano | GP11 |
| 13 | REW TALLY OUT | z magnetofonu | ano | GP12 |
| 14 | PAUSE TALLY OUT | z magnetofonu | ano | GP13 |
| 15 | STOP TALLY OUT | z magnetofonu | ano | GP14 |
| 16 | REC TALLY OUT | z magnetofonu | ano (jen hlášení) | GP15 |
| 19 | REEL PULSE | z magnetofonu | ano | GP17 |
| 24 | GND | – | zem strany magnetofonu | – |
| 25 | +5 V (max. 50 mA) | – | napájení LED výstupních kanálů | – |

Piny 10 (END TALLY), 17 (R.PLAY IN) a 18 (R.PLAY TALLY) má jen 112R MKII; 122 MKIII je nemá,
konec pásky se pozná podle STOP TALLY a zastavené cívky.

## Schéma

Čtyři čtyřnásobné optočleny (TLP291‑4 nebo PC847) = 16 kanálů: 6 povelů do magnetofonu (2 rezervní),
8 hlášení z magnetofonu.

**Povel do magnetofonu** (6×: PLAY, FF, REW, PAUSE, STOP, RTZ):

```
Pico GPx ──[680 Ω]──►|── Pico GND          LED optočlenu, ~3 mA
                     LED
                  ┌──────┐
 DB-25 pin povelu ┤C    E├── DB-25 pin 24 (GND magnetofonu)
                  └──────┘
```

**Hlášení z magnetofonu** (8×: F.PLAY, FF, REW, PAUSE, STOP, REC, UP/DOWN, REEL PULSE):

```
DB-25 pin 25 (+5 V) ──|>|──[1,5 kΩ]──►|── DB-25 pin výstupu (aktivní v nule)
                     1N4148           LED      ~2 mA, 8 kanálů ≤ 16 mA z 50 mA
                  ┌──────┐
 Pico GPx ────────┤C    E├── Pico GND          (GPx s interním pull-upem)
                  └──────┘
```

Dioda 1N4148 v sérii zaručí, že LED zhasne i u výstupu TTL, jehož úroveň H je jen kolem 3,5 V.
Výstup aktivní v nule rozsvítí LED a tranzistor stáhne vstup Pica k zemi – logika zůstává „0 = aktivní“.
U **REEL PULSE** (GP17) přidejte vnější pull-up **10 kΩ na 3V3** (rychlejší hrany než s interním).

Napájení Pica z USB. Kondenzátor 100 nF mezi pin 25 a 24 co nejblíž optočlenům.

## Součástky

| Kus | Součástka | Pozn. | Cena orientačně |
|---|---|---|---|
| 1 | Raspberry Pi Pico / Pico W (RP2040) nebo Pico 2 / Pico 2 W (RP2350) | MicroPython | 120 Kč |
| 4 | TLP291‑4 / PC847 (4× optočlen) | nebo 16× PC817 | 4× 30 Kč |
| 6 | rezistor 680 Ω | povely | |
| 8 | rezistor 1,5 kΩ | hlášení | |
| 8 | dioda 1N4148 | hlášení | |
| 1 | rezistor 10 kΩ | pull-up REEL PULSE | |
| 1 | kondenzátor 100 nF | | |
| 1 | konektor D‑sub 25 (protikus k zásuvce REMOTE CONTROL) + kryt | | 40 Kč |
| 1 | kabel 25 žil (stačí 16) do 2 m, univerzální DPS, krabička | | 150 Kč |

Celkem asi 500 Kč.

## Měření před připojením

Magnetofon zapnutý, nic nepřipojeno, záporný hrot multimetru na **pin 24**:

1. Pin 25: asi +5 V.
2. Piny 1–5 a 21 v klidu: asi +5 V (vstup s pull-upem). Krátké spojení **pin 1 – pin 24** drátkem
   spustí přehrávání, **pin 5 – pin 24** zastaví. Tím je ověřené, že vstupy jsou aktivní v nule.
3. Ve stavu STOP: pin 15 asi 0 V, piny 11–14 a 16 vysoko. Při přehrávání: pin 11 asi 0 V.
4. Pin 9: při přehrávání a převíjení vpřed vysoko, při převíjení zpět asi 0 V.
5. Pin 19 při přehrávání kolísá (pulzy cívky). Počet pulzů na otáčku není potřeba znát – SAKRA si
   převod čas ↔ pulzy zkalibruje sama při každém nahrávání.

Pokud něco nesedí (např. jiné napětí), převodník nepřipojujte a pošlete naměřené hodnoty.

## Firmware

1. Nahrajte do Pica MicroPython: podržte BOOTSEL, připojte USB, na disk RPI‑RP2 (u Pico 2: RP2350)
   zkopírujte UF2 z https://micropython.org/download/ – RPI_PICO, RPI_PICO_W, RPI_PICO2 nebo RPI_PICO2_W
   podle desky. Firmware je pro obě generace stejný (stejné rozložení vývodů, LED i USB identifikace).
2. Nahrajte [firmware/main.py](firmware/main.py) do Pica jako `main.py` (Thonny: Soubor → Uložit jako →
   Raspberry Pi Pico, nebo `mpremote cp firmware/main.py :main.py`).
3. Po připojení se Pico hlásí jako sériový port (Windows COMx, Linux /dev/ttyACM0). Na Linuxu musí být
   uživatel ve skupině `dialout`.

Zkouška bez SAKRA: libovolný sériový terminál (115200 Bd, na rychlosti u USB nezáleží), napište `ID`,
`STAV`, `PLAY`, `STOP`. Při každém povelu krátce blikne LED na Picu.

## V SAKRA

Soubor → Nahrát z magnetofonu… (Ctrl+R) → **Dálkové ovládání magnetofonu**: port, Připojit, tlačítka
mechaniky (na začátek, převíjení, přehrávání, pauza, stop), stav a pulzy cívky. Se zaškrtnutým **Celá
strana automaticky** tlačítko Nahrávat převine pásku na začátek, spustí nahrávání a přehrávání a na
konci pásky (mechanika zastaví nebo cívka stojí) obojí ukončí. Vedle nahrávky uloží
`<inv> (<strana>).mgf.json` – kalibraci času na pásce z pulzů cívky pro pozdější návrat na místo
(např. opakované čtení vadného bloku). Z ní SAKRA také určí **otáčky** každého programu na původní
kazetě (sloupec Otáčky v tabulce Obsah pásky, protokol) – změřené, ne odhadnuté z času.

V seznamu portů je i **Simulátor** – kazeta C‑60 bez hardwaru, na zkoušku ovládání.

## Protokol (řádky ASCII, konec `\n`)

| Od počítače | Význam |
|---|---|
| `PLAY` `STOP` `FF` `REW` `PAUSE` `RTZ` (`RPLAY`) | stisk tlačítka (60 ms) |
| `STAV` | okamžitý stav |
| `NULUJ` | vynulovat počítadlo pulzů |
| `ID` | verze, magnetofon, dostupné povely |

| Do počítače | Význam |
|---|---|
| `SAKRA-MGF 1 <magnetofon> <povely>` | odpověď na ID (i po startu) |
| `OK <povel>` / `CHYBA <text>` | potvrzení |
| `STAV <režim> <F\|R> <pulzy>` | po změně, na `STAV` a každou sekundu; režim PLAY, RPLAY, FF, REW, PAUSE, STOP, REC, PRECHOD |
| `P <pulzy>` | při pohybu nejvýš 10× za sekundu |

Pulzy cívky se počítají se znaménkem podle směru (UP/DOWN).
