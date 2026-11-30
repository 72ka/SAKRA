"""SAKRA – dálkové ovládání kazetového magnetofonu (Raspberry Pi Pico, MicroPython).

Pico se přes USB hlásí jako sériový port. Řádkový textový protokol (ASCII, konec řádku \\n):

  od počítače        PLAY  STOP  FF  REW  PAUSE  RTZ  RPLAY      stisk tlačítka (60 ms)
                     STAV                                         okamžitý stav
                     NULUJ                                        vynulovat počítadlo pulzů cívky
                     ID                                           verze a zapojení
  do počítače        SAKRA-MGF 1 <magnetofon> <příkazy>           odpověď na ID
                     OK <příkaz> | CHYBA <text>
                     STAV <režim> <F|R> <pulzy>                    po změně, na STAV a každou sekundu
                     P <pulzy>                                    při pohybu nejvýš 10× za sekundu

Režim: PLAY, RPLAY, FF, REW, PAUSE, STOP, REC, PRECHOD (mechanika se přepíná), ? (nic nehlásí).
Nahrávání (REC) firmware záměrně neumí a deska vstup REC nemá zapojený – archivní kazetu nejde
omylem přemazat.

Zapojení (optočleny, viz hardware/magnetofon/README.md): výstup Pica = LED optočlenu, jehož tranzistor
spíná vstup magnetofonu na zem; výstup magnetofonu (aktivní v nule) rozsvítí LED optočlenu a jeho
tranzistor stáhne vstup Pica k zemi (interní pull-up) – logika zůstává: 0 = aktivní.
"""
import select
import sys
import time

from machine import Pin

MAGNETOFON = "tascam-122mk3"
PULZ_MS = 60                  # vstup magnetofonu musí být v nule aspoň 24 ms
ZAKMIT_US = 800               # pulzy cívky kratší po sobě = zákmit

# GPIO -> vstup magnetofonu (DB-25 Tascam: PLAY 1, FF 2, REW 3, PAUSE 4, STOP 5, RTZ 21; R.PLAY 17 jen 112R)
OVLADANI = {"PLAY": 2, "FF": 3, "REW": 4, "PAUSE": 5, "STOP": 6, "RTZ": 7, "RPLAY": None}
# výstup magnetofonu -> GPIO (F.PLAY 11, FF 12, REW 13, PAUSE 14, STOP 15, REC 16; R.PLAY 18 jen 112R)
HLASENI = {"PLAY": 10, "FF": 11, "REW": 12, "PAUSE": 13, "STOP": 14, "REC": 15, "RPLAY": None}
SMER = 16                     # UP/DOWN OUT (pin 9): 1 = vpřed
CIVKA = 17                    # REEL PULSE (pin 19)

vystupy = {k: Pin(g, Pin.OUT, value=0) for k, g in OVLADANI.items() if g is not None}
vstupy = {k: Pin(g, Pin.IN, Pin.PULL_UP) for k, g in HLASENI.items() if g is not None}
smer = Pin(SMER, Pin.IN, Pin.PULL_UP)
civka = Pin(CIVKA, Pin.IN, Pin.PULL_UP)
try:
    led = Pin("LED", Pin.OUT)
except (TypeError, ValueError):
    led = Pin(25, Pin.OUT)

pulzy = 0
_posledni_us = 0


def _pulz(_):
    global pulzy, _posledni_us
    t = time.ticks_us()
    if time.ticks_diff(t, _posledni_us) < ZAKMIT_US:
        return
    _posledni_us = t
    pulzy += 1 if smer.value() else -1


civka.irq(trigger=Pin.IRQ_FALLING, handler=_pulz)


def rezim():
    a = {k for k, p in vstupy.items() if p.value() == 0}
    for k in ("REC", "FF", "REW", "PAUSE", "RPLAY", "PLAY", "STOP"):   # REC = nahrává (ručně na magnetofonu)
        if k in a:
            return k
    return "PRECHOD" if vstupy else "?"


def posli(text):
    sys.stdout.write(text + "\n")


def stav():
    posli("STAV %s %s %d" % (rezim(), "F" if smer.value() else "R", pulzy))


def stiskni(k):
    p = vystupy[k]
    led.value(1)
    p.value(1)
    time.sleep_ms(PULZ_MS)
    p.value(0)
    led.value(0)


def prikaz(radek):
    global pulzy
    s = radek.strip().upper()
    if not s:
        return
    if s == "ID":
        posli("SAKRA-MGF 1 %s %s" % (MAGNETOFON, ",".join(sorted(vystupy))))
    elif s == "STAV":
        stav()
    elif s == "NULUJ":
        pulzy = 0
        posli("OK NULUJ")
    elif s in vystupy:
        stiskni(s)
        posli("OK " + s)
    else:
        posli("CHYBA neznamy prikaz " + s)


def hlavni():
    poll = select.poll()
    poll.register(sys.stdin, select.POLLIN)
    radek = ""
    minule = None
    minule_pulzy = None
    t_stav = t_pulzy = time.ticks_ms()
    posli("SAKRA-MGF 1 %s %s" % (MAGNETOFON, ",".join(sorted(vystupy))))
    while True:
        while poll.poll(0):
            z = sys.stdin.read(1)
            if z in "\r\n":
                prikaz(radek)
                radek = ""
            elif len(radek) < 40:
                radek += z
        ted = time.ticks_ms()
        stav_ted = (rezim(), smer.value())
        if stav_ted != minule or time.ticks_diff(ted, t_stav) >= 1000:
            minule = stav_ted
            t_stav = ted
            stav()
        elif pulzy != minule_pulzy and time.ticks_diff(ted, t_pulzy) >= 100:
            minule_pulzy = pulzy
            t_pulzy = ted
            posli("P %d" % pulzy)
        time.sleep_ms(5)


hlavni()
