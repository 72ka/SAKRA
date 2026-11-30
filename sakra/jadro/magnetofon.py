"""Dálkové ovládání kazetového magnetofonu (převodník SAKRA-MGF: Raspberry Pi Pico na konektoru REMOTE).

- Magnetofon: řádkový protokol přes sériový port (pyserial) nebo nad simulátorem; stav ve vlákně.
- SimulovanyMagnetofon: páska C-60 s fyzikou cívky (pulzy rostou s poloměrem návinu) – testy, zkouška GUI.
- ModelPolohy: čas na pásce z pulzů cívky (t = c0 + c1·n + c2·n², kalibruje se při přehrávání).
- AutomatStrany: převinout na začátek → nahrávat a PLAY → konec pásky → zastavit nahrávání.

Nahrávání na kazetu (REC) SAKRA nikdy neposílá – firmware ho neumí a deska ho nemá zapojený.
Protokol a zapojení: hardware/magnetofon/README.md.
"""
from __future__ import annotations

import json
import math
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

RYCHLOST = 115200
PICO_VID = 0x2E8A                     # Raspberry Pi (RP2040)
PRIKAZY = ("PLAY", "STOP", "FF", "REW", "PAUSE", "RTZ", "RPLAY")
SIMULATOR = "simulator"
V_PLAY = 0.04762                      # m/s (4,76 cm/s)


@dataclass
class Stav:
    rezim: str = "?"                  # PLAY RPLAY FF REW PAUSE STOP REC PRECHOD ?
    vpred: bool = True
    pulzy: int = 0
    zmena: float = 0.0                # time.monotonic() poslední změny pulzů
    hlaseni: float = 0.0              # time.monotonic() posledního řádku z převodníku


def porty() -> list[tuple[str, str]]:
    """(port, popis) sériových portů, převodník (Pico) první; [] bez pyserial."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        pico = p.vid == PICO_VID
        out.append((not pico, p.device, f"{p.device} – {p.description or ''}".strip(" –")))
    return [(d, t) for _, d, t in sorted(out)]


class _Serial:
    def __init__(self, port: str):
        import serial
        self.s = serial.Serial(port, RYCHLOST, timeout=0.2)

    def write(self, b: bytes):
        self.s.write(b)

    def readline(self) -> bytes:
        return self.s.readline()

    def close(self):
        self.s.close()


class Magnetofon:
    """Spojení s převodníkem. `spojeni`: write(bytes), readline() -> bytes (s timeoutem), close()."""

    def __init__(self, spojeni, pri_zmene=None):
        self.spojeni = spojeni
        self.pri_zmene = pri_zmene
        self.stav = Stav()
        self.id = ""
        self.prikazy: tuple[str, ...] = ()
        self.chyba = ""
        self._zamek = threading.Lock()
        self._bezi = True
        self._vlakno = threading.Thread(target=self._cti, daemon=True)
        self._vlakno.start()
        self.posli("ID")
        self.posli("STAV")

    @classmethod
    def otevri(cls, port: str, pri_zmene=None) -> "Magnetofon":
        if port == SIMULATOR:
            return cls(SimulovanyMagnetofon(), pri_zmene)
        return cls(_Serial(port), pri_zmene)

    def _cti(self):
        while self._bezi:
            try:
                r = self.spojeni.readline()
            except Exception as e:  # noqa: BLE001 – odpojený převodník
                self.chyba = str(e)
                return
            if r:
                self._zpracuj(r.decode("ascii", "replace").strip())

    def _zpracuj(self, r: str):
        c = r.split()
        if not c:
            return
        ted = time.monotonic()
        with self._zamek:
            s = self.stav
            s.hlaseni = ted
            if c[0] == "STAV" and len(c) >= 4:
                n = int(c[3])
                if n != s.pulzy:
                    s.zmena = ted
                s.rezim, s.vpred, s.pulzy = c[1], c[2] == "F", n
            elif c[0] == "P" and len(c) >= 2:
                n = int(c[1])
                if n != s.pulzy:
                    s.zmena = ted
                s.pulzy = n
            elif c[0] == "SAKRA-MGF":
                self.id = " ".join(c[2:3])
                self.prikazy = tuple(c[3].split(",")) if len(c) > 3 else PRIKAZY
            elif c[0] == "CHYBA":
                self.chyba = r
        if self.pri_zmene:
            self.pri_zmene(self.stav)

    def posli(self, prikaz: str):
        prikaz = prikaz.strip().upper()
        if prikaz.startswith("REC"):
            raise ValueError("Nahrávání na kazetu SAKRA neovládá")
        self.spojeni.write((prikaz + "\n").encode("ascii"))

    def umi(self, prikaz: str) -> bool:
        return prikaz in (self.prikazy or PRIKAZY)

    @property
    def pripojeno(self) -> bool:
        return self._bezi and not self.chyba

    def zavri(self):
        self._bezi = False
        try:
            self.spojeni.close()
        except Exception:  # noqa: BLE001
            pass
        self._vlakno.join(1)


# ------------------------------------------------------------------------------------------- simulátor
class SimulovanyMagnetofon:
    """Magnetofon s kazetou C-60 za převodníkem: stejné řádky jako firmware. Pulzy z navíjecí cívky
    (k na otáčku), poloměr návinu roste s pozicí pásky – vztah čas/pulzy je kvadratický jako u skutečné."""

    def __init__(self, delka_m: float = 85.7, r0: float = 0.011, tloustka: float = 18e-6, k: int = 2,
                 v_rychle: float = 1.3, zrychleni: float = 1.0, poloha_m: float | None = None):
        self.L, self.r0, self.d, self.k = delka_m, r0, tloustka, k
        self.v_rychle, self.zrychleni = v_rychle, zrychleni
        self.s = delka_m / 3 if poloha_m is None else poloha_m
        self.rezim = "STOP"
        self.nula = self._pulzy_abs()
        self._fronta: queue.Queue = queue.Queue()
        self._zamek = threading.Lock()
        self._t = time.monotonic()
        self._bezi = True
        self._minule = None
        threading.Thread(target=self._chod, daemon=True).start()

    def _pulzy_abs(self) -> int:
        r = math.sqrt(self.r0 ** 2 + self.s * self.d / math.pi)
        return int(self.k * (r - self.r0) / self.d)

    def cas_na_pasce(self) -> float:
        return self.s / V_PLAY

    def _chod(self):
        while self._bezi:
            time.sleep(0.01)
            with self._zamek:
                ted = time.monotonic()
                dt = (ted - self._t) * self.zrychleni
                self._t = ted
                v = {"PLAY": V_PLAY, "FF": self.v_rychle, "REW": -self.v_rychle}.get(self.rezim, 0.0)
                if v:
                    self.s = min(self.L, max(0.0, self.s + v * dt))
                    # konec pásky ve směru pohybu: mechanika zastaví (PLAY ze začátku pásky ne – na Windows
                    # bývá dt = 0, protože hodiny mají rozlišení ~16 ms, a páska by „skončila“ hned)
                    if (v > 0 and self.s >= self.L) or (v < 0 and self.s <= 0.0):
                        self.rezim = "STOP"
                n = self._pulzy_abs() - self.nula
                if self._minule != (self.rezim, n):
                    zmena_rezimu = self._minule is None or self._minule[0] != self.rezim
                    self._minule = (self.rezim, n)
                    self._fronta.put(f"STAV {self.rezim} {'R' if self.rezim == 'REW' else 'F'} {n}" if zmena_rezimu
                                     else f"P {n}")

    def write(self, b: bytes):
        p = b.decode().strip()
        with self._zamek:
            if p == "ID":
                self._fronta.put("SAKRA-MGF 1 simulator " + ",".join(sorted(PRIKAZY[:6])))
                return
            if p == "STAV":
                self._fronta.put(f"STAV {self.rezim} {'R' if self.rezim == 'REW' else 'F'} "
                                 f"{self._pulzy_abs() - self.nula}")
                return
            if p == "NULUJ":
                self.nula = self._pulzy_abs()
            elif p == "RTZ":
                self.rezim = "REW"                    # zjednodušeně: k začátku
            elif p in ("PLAY", "FF", "REW", "STOP", "PAUSE"):
                if not ((p == "FF" and self.s >= self.L) or (p in ("REW",) and self.s <= 0)):
                    self.rezim = p
            else:
                self._fronta.put("CHYBA neznamy prikaz " + p)
                return
            self._fronta.put("OK " + p)

    def readline(self) -> bytes:
        try:
            return (self._fronta.get(timeout=0.1) + "\n").encode()
        except queue.Empty:
            return b""

    def close(self):
        self._bezi = False


# ------------------------------------------------------------------------------------------- poloha
@dataclass
class ModelPolohy:
    """Čas na pásce (s od začátku nahrávky strany) z pulzů cívky: t = c0 + c1·n + c2·n² (poloměr návinu
    roste lineárně s počtem otáček, délka pásky kvadraticky). Vzorky (čas nahrávky, pulzy) při PLAY."""
    vzorky: list[tuple[float, int]] = field(default_factory=list)
    koef: tuple[float, float, float] | None = None

    def pridej(self, t: float, n: int) -> None:
        if not self.vzorky or abs(n - self.vzorky[-1][1]) >= 1 and t > self.vzorky[-1][0]:
            self.vzorky.append((float(t), int(n)))
            self.koef = None

    def prizpusob(self) -> bool:
        if len(self.vzorky) < 8:
            return False
        a = np.array(self.vzorky, float)
        if np.ptp(a[:, 0]) < 10:
            return False
        c2, c1, c0 = np.polyfit(a[:, 1], a[:, 0], 2)
        self.koef = (float(c0), float(c1), float(c2))
        return True

    def cas(self, n: float) -> float | None:
        if self.koef is None and not self.prizpusob():
            return None
        c0, c1, c2 = self.koef
        return c0 + c1 * n + c2 * n * n

    def pulzy(self, t: float) -> float | None:
        """Pulzy pro čas t (kořen kvadratické rovnice blíž lineárnímu odhadu)."""
        if self.koef is None and not self.prizpusob():
            return None
        c0, c1, c2 = self.koef
        if abs(c2) < 1e-12:
            return (t - c0) / c1
        disk = c1 * c1 - 4 * c2 * (c0 - t)
        if disk < 0:
            return None
        koreny = [(-c1 + s * math.sqrt(disk)) / (2 * c2) for s in (1, -1)]
        odhad = (t - c0) / c1
        return min(koreny, key=lambda x: abs(x - odhad))

    def uloz(self, cesta: Path, magnetofon: str = "") -> None:
        cesta.write_text(json.dumps({"magnetofon": magnetofon, "koeficienty": self.koef,
                                     "vzorky": self.vzorky}, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def nacti(cls, cesta: Path) -> "ModelPolohy":
        d = json.loads(Path(cesta).read_text(encoding="utf-8"))
        m = cls([tuple(v) for v in d.get("vzorky", [])])
        m.koef = tuple(d["koeficienty"]) if d.get("koeficienty") else None
        return m


def soubor_polohy(wav: Path) -> Path:
    """Kalibrace polohy vedle nahrávky: „HH08518 (1).wav“ -> „HH08518 (1).mgf.json“."""
    return Path(wav).with_suffix(".mgf.json")


# ------------------------------------------------------------------------------------------- automat
class AutomatStrany:
    """Celá strana bez obsluhy. krok(cas_nahravky) volá GUI asi 10× za sekundu a vrací akci:
    "nahravat" (spustit nahrávání), "zastavit" (konec pásky – zastavit nahrávání), "chyba", nebo None."""
    LIMIT_PREVIJENI_S = 400
    LIMIT_ODEZVY_S = 3.0

    def __init__(self, mgf: Magnetofon, previnout: bool = True, ticho_s: float = 4.0, dobeh_s: float = 1.0):
        self.mgf, self.previnout, self.ticho_s, self.dobeh_s = mgf, previnout, ticho_s, dobeh_s
        self.faze = "start"
        self.zprava = ""
        self.model = ModelPolohy()
        self._t = time.monotonic()

    def _prejdi(self, faze: str):
        self.faze, self._t = faze, time.monotonic()

    def zrus(self):
        if self.faze not in ("hotovo", "chyba", "zruseno"):
            self.mgf.posli("STOP")
            self._prejdi("zruseno")

    def krok(self, cas_nahravky: float | None = None) -> str | None:
        s, ted = self.mgf.stav, time.monotonic()
        doba = ted - self._t
        if self.mgf.chyba:
            self.zprava = self.mgf.chyba
            self._prejdi("chyba")
            return "chyba"
        if self.faze == "start":
            if self.previnout and self.mgf.umi("REW"):
                self.mgf.posli("REW")
                self._prejdi("previjim")
            else:
                self._prejdi("nuluj")
        elif self.faze == "previjim":
            if doba > 1.0 and (s.rezim == "STOP" or (s.rezim == "REW" and ted - s.zmena > 2.0)):
                self.mgf.posli("STOP")
                self._prejdi("nuluj")
            elif doba > self.LIMIT_PREVIJENI_S:
                return self._chyba("Převíjení na začátek nekončí")
        elif self.faze == "nuluj":
            if s.rezim in ("STOP", "PRECHOD", "?") and doba > 0.3:
                self.mgf.posli("NULUJ")
                self._prejdi("nahravam")
                return "nahravat"
        elif self.faze == "nahravam":
            if doba > 0.5:                                 # nahrávání běží – teď pustit pásku
                self.mgf.posli("PLAY")
                self._prejdi("hraje")
        elif self.faze == "hraje":
            if s.rezim == "PLAY":
                s_cas = cas_nahravky if cas_nahravky is not None else doba
                self.model.pridej(s_cas, s.pulzy)
                if ted - max(s.zmena, self._t) > self.ticho_s:     # cívka stojí, ač hraje: konec pásky
                    self.mgf.posli("STOP")
                    self._prejdi("dobeh")
            elif doba > self.LIMIT_ODEZVY_S and not self.model.vzorky:
                return self._chyba("Magnetofon nezačal přehrávat")
            elif s.rezim == "STOP" and self.model.vzorky:      # mechanika zastavila na konci pásky
                self._prejdi("dobeh")
        elif self.faze == "dobeh":
            if doba >= self.dobeh_s:
                self.model.prizpusob()
                self._prejdi("hotovo")
                return "zastavit"
        return None

    def _chyba(self, text: str) -> str:
        self.zprava = text
        self.mgf.posli("STOP")
        self._prejdi("chyba")
        return "chyba"

    @property
    def bezi(self) -> bool:
        return self.faze not in ("hotovo", "chyba", "zruseno")
