"""Čistý signál programu (Clean WAV): obdélníkový průběh se jmenovitým časováním, poskládaný z přečtených dat.

Platformy ho skládají z úseků (úroveň +1 / −1 / 0 = ticho, délka v µs). Zapisuje se mono 16 bit
na 22,05 kHz; když má signál pulzy kratší než NEJKRATSI_22K µs (Atari, MSX 2400 Bd, ZX81, rychlá turba),
na 44,1 kHz, ať má i nejkratší půlvlna aspoň ~7 vzorků.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

RATE = 22050
RATE_RYCHLY = 44100
NEJKRATSI_22K = 160.0     # µs
AMPLITUDA = 0.7
TICHO_US = 5000.0         # delší pulz v datech platformy (runy) je ticho
UZAVRENI_US = 1000.0      # pulz opačné úrovně před tichem


class Signal:
    """Skládání čistého signálu: úseky (úroveň, µs); sousední úseky se stejnou úrovní se slijí."""

    def __init__(self, uroven: int = 1):
        self.useky: list[list[float]] = []
        self._dalsi = 1 if uroven >= 0 else -1

    def uroven(self, u: int, us: float) -> None:
        if us <= 0:
            return
        if self.useky and self.useky[-1][0] == u:
            self.useky[-1][1] += us
        else:
            self.useky.append([u, float(us)])
        if u:
            self._dalsi = -u

    def pulzy(self, delky_us) -> None:
        """Půlvlny střídavé polarity (navazují na poslední úroveň)."""
        u = self._dalsi
        for d in delky_us:
            self.uroven(u, d)
            u = -u

    def pulbity(self, urovne, T_us: float) -> None:
        """Půlbity Manchesteru / bifáze: 1 = vysoká, 0 = nízká, každý T µs."""
        for b in urovne:
            self.uroven(1 if b else -1, T_us)

    def ticho(self, us: float) -> None:
        """Ticho; poslední pulz před ním se uzavře hranou (1 ms opačné úrovně jako v TZX), jinak by
        dekodér konec posledního pulzu neviděl."""
        if self.useky and self.useky[-1][0]:
            u = -self.useky[-1][0]
            self.uroven(u, min(UZAVRENI_US, us))
            us -= UZAVRENI_US
        self.uroven(0, us)

    def nejkratsi(self) -> float:
        d = [us for u, us in self.useky if u]
        return min(d) if d else 1e9

    def vzorky(self, rate: int) -> np.ndarray:
        if not self.useky:
            return np.zeros(1, np.int16)
        u = np.array([x[0] for x in self.useky], np.float64)
        t = np.cumsum([x[1] for x in self.useky]) * rate / 1e6
        n = np.diff(np.concatenate(([0], np.rint(t)))).astype(np.int64)      # kumulativně – bez ujíždění
        return np.repeat((u * AMPLITUDA * 32767).astype(np.int16), np.maximum(n, 0))

    def zapis(self, cesta: Path, rate: int | None = None) -> int:
        """Zapíše WAV (mono, PCM 16 bit). Vrací použité vzorkování."""
        rate = rate or (RATE_RYCHLY if self.nejkratsi() < NEJKRATSI_22K else RATE)
        sf.write(str(cesta), self.vzorky(rate), rate, subtype="PCM_16", format="WAV")
        return rate


def z_run(runy, uroven: int, rate: int) -> Signal:
    """Signál z délek pulzů ve vzorcích (CSW, `Platforma.runy`); dlouhé pulzy jsou ticho."""
    s = Signal()
    u = 1 if uroven else -1
    for n in runy:
        us = float(n) * 1e6 / rate
        s.uroven(0 if us > TICHO_US else u, us)
        u = -u
    return s


def uvod(s: Signal, us: float = 500_000.0) -> Signal:
    """Ticho na začátku a na konci (signál nezačíná ani nekončí uprostřed pulzu)."""
    s.useky.insert(0, [0.0, us])
    s.ticho(us)
    return s


def pwm_blok(s: Signal, data: bytes, pilot: float, pilot_pocet: int, sync, nula: float, jedna: float,
             pauza_ms: float = 1000.0) -> None:
    """Blok „úvodní tón + synchronizace + bity od MSB jako dvojice stejných půlvln“ (ZX, turba, CPC)."""
    s.pulzy([pilot] * int(pilot_pocet) + [float(x) for x in sync])
    d: list[float] = []
    for x in data:
        for q in range(7, -1, -1):
            t = jedna if x >> q & 1 else nula
            d += [t, t]
    s.pulzy(d)
    s.ticho(pauza_ms * 1000.0)


def fsk_bity(s: Signal, bity, pul0: float, n0: int, pul1: float, n1: int) -> None:
    """Bity jako dávky půlvln: 0 = n0 půlvln po pul0 µs, 1 = n1 půlvln po pul1 µs."""
    d: list[float] = []
    for b in bity:
        d += [pul1] * n1 if b else [pul0] * n0
    s.pulzy(d)


def uart_bity(data: bytes, stop: int = 1, start: int = 0, parita=None) -> list[int]:
    """Bajty jako rámce: start bit, 8 bitů od LSB, (parita), stop bity."""
    out: list[int] = []
    for x in data:
        out.append(start)
        out += [(x >> q) & 1 for q in range(8)]
        if parita is not None:
            out.append(parita(x))
        out += [1 - start] * stop
    return out
