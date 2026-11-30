"""Ekvalizace kazety: úprava signálu před analýzou (ořez nepotřebných frekvencí, brum sítě, vlastní křivka).

Filtr je lineárně fázový FIR navržený vzorkováním kmitočtové odezvy (okno Blackman) a použitý přes FFT po blocích
(overlap-add). Lineární fáze nemění tvar pulzů – všechny frekvence se zpozdí stejně a zpoždění se odečte.
Úzké zářezy brumu potřebují jemné rozlišení, filtr je pak delší (~1,4 s odezvy při 48 kHz).

Doporučené nastavení podle platformy kazety: pásmo z dekodérů platformy (Platforma.pasmo – ořez pod nejnižší
užitečnou frekvencí, ořez nad několikanásobkem nejvyšší), potlačení brumu 50 Hz a dvou násobků.
"""
from __future__ import annotations

import dataclasses

import numpy as np

from .model import Ekvalizace

REZIMY = ("vypnuto", "doporucena", "vlastni")
RAD = 4                  # strmost ořezů (jako Butterworth 4. řádu: 24 dB/oktávu)
ZAREZ_DB = -40.0         # hloubka zářezu brumu
ZAREZ_SIRKA_HZ = 2.0     # šířka zářezu (sigma Gaussova tvaru)
BLOK = 1 << 18           # délka FFT při filtrování
BEZ_ZAREZU = (20, 16000)  # pásmo, když platforma kazety není určená


def doporucena(pocitac: str = "") -> Ekvalizace:
    """Doporučené nastavení pro počítač kazety ("" = neurčený: jen šířka pásma a brum)."""
    from ..platformy import dekodery
    pasma = [p.pasmo for p in dekodery(pocitac)] if pocitac else []    # i modul, který záznam čte
    dolni, horni = (min(a for a, _ in pasma), max(b for _, b in pasma)) if pasma else BEZ_ZAREZU
    return Ekvalizace("doporucena", float(dolni), float(horni), True, 50.0, 3, [])


def ucinna(ek: Ekvalizace | None, pocitac: str = "") -> Ekvalizace | None:
    """Co se skutečně použije: None = bez úprav; doporučená se dopočítá z platformy."""
    if ek is None or ek.rezim not in ("doporucena", "vlastni"):
        return None
    if ek.rezim == "doporucena":
        d = doporucena(pocitac)
        return dataclasses.replace(d, sit_hz=ek.sit_hz or 50.0)
    if not (ek.dolni_hz or ek.horni_hz or ek.brum or ek.body):
        return None
    return ek


def klic(ek: Ekvalizace | None) -> tuple | None:
    """Hodnota pro klíč mezipaměti analýzy."""
    if ek is None:
        return None
    return (round(ek.dolni_hz, 2), round(ek.horni_hz, 2), ek.brum, round(ek.sit_hz, 2), int(ek.nasobku),
            tuple((round(float(f), 2), round(float(g), 2)) for f, g in ek.body))


def popis(ek: Ekvalizace | None) -> str:
    """Krátký popis pro protokol a stavový řádek (česky – jde do dat)."""
    if ek is None:
        return ""
    casti = []
    if ek.dolni_hz:
        casti.append(f"ořez pod {ek.dolni_hz:g} Hz")
    if ek.horni_hz:
        casti.append(f"ořez nad {ek.horni_hz:g} Hz")
    if ek.brum:
        casti.append(f"brum {ek.sit_hz:g} Hz ×{ek.nasobku}")
    if ek.body:
        casti.append("křivka " + ", ".join(f"{f:g} Hz {g:+g} dB" for f, g in ek.body))
    return "; ".join(casti)


def odezva(ek: Ekvalizace, f: np.ndarray, rate: int | None = None) -> np.ndarray:
    """Zesílení (lineárně) na kmitočtech f (Hz)."""
    f = np.asarray(f, np.float64)
    fz = np.maximum(f, 1e-3)
    h = np.ones_like(fz)
    if ek.dolni_hz > 0:
        h /= np.sqrt(1 + (ek.dolni_hz / fz) ** (2 * RAD))
    if ek.horni_hz > 0 and (rate is None or ek.horni_hz < 0.49 * rate):
        h /= np.sqrt(1 + (fz / ek.horni_hz) ** (2 * RAD))
    if ek.brum and ek.sit_hz > 0:
        hloubka = 10 ** (ZAREZ_DB / 20)
        for k in range(1, max(1, int(ek.nasobku)) + 1):
            h *= 1 - (1 - hloubka) * np.exp(-0.5 * ((f - k * ek.sit_hz) / ZAREZ_SIRKA_HZ) ** 2)
    if ek.body:
        body = sorted((float(a), float(b)) for a, b in ek.body if float(a) > 0)
        if body:
            lf = np.log10(fz)
            db = np.interp(lf, [np.log10(a) for a, _ in body], [b for _, b in body])
            h *= 10 ** (db / 20)
    return h


def navrh_fir(ek: Ekvalizace, rate: int) -> np.ndarray:
    """Lineárně fázový FIR, střed (zpoždění) na indexu len // 2."""
    rozliseni = ZAREZ_SIRKA_HZ / 2 if ek.brum else 10.0      # Hz na bin
    n = min(1 << int(np.ceil(np.log2(rate / rozliseni))), BLOK // 2)
    f = np.fft.rfftfreq(n, 1 / rate)
    h = np.roll(np.fft.irfft(odezva(ek, f, rate), n), n // 2)   # nulová fáze -> střed
    return h * np.blackman(n)


def _filtruj(x: np.ndarray, fir: np.ndarray):
    """Konvoluce po blocích (overlap-add) zarovnaná o zpoždění filtru: dává (začátek, kus) výstupu délky len(x)."""
    m, n, d = len(fir), len(x), len(fir) // 2
    krok = BLOK - m + 1
    H = np.fft.rfft(fir, BLOK)
    prenos = np.zeros(m - 1)
    for zac in range(0, n, krok):
        kus = x[zac:zac + krok].astype(np.float64)
        y = np.fft.irfft(np.fft.rfft(kus, BLOK) * H, BLOK)[:len(kus) + m - 1]
        y[:m - 1] += prenos
        prenos = y[len(kus):].copy()
        a = zac - d                       # úplná konvoluce y[k] patří k výstupu k - d
        hotovo = y[:len(kus)]
        if a < 0:
            hotovo, a = hotovo[-a:], 0
        if len(hotovo):
            yield a, hotovo
    a = max(0, n - d)
    if n - a > 0:
        yield a, prenos[max(0, d - n):][:n - a]


def aplikuj(x: np.ndarray, rate: int, ek: Ekvalizace | None, prubeh=None) -> np.ndarray:
    """Upravený signál (int16, znovu normalizovaný na stejnou úroveň jako audio.nacti)."""
    if ek is None or not len(x):
        return x
    fir = navrh_fir(ek, rate)
    # úroveň: 99,9. percentil z ukázky (každý ~10. blok), aby se celý výsledek nemusel držet ve float
    ukazka = []
    krok = max(1, len(x) // (BLOK * 20))
    for i, (_, kus) in enumerate(_filtruj(x, fir)):
        if i % krok == 0:
            ukazka.append(np.abs(kus[::7]))
    vrchol = float(np.percentile(np.concatenate(ukazka), 99.9)) if ukazka else 0.0
    meritko = 30000.0 / vrchol if vrchol > 0 else 1.0
    out = np.empty(len(x), np.int16)
    for a, kus in _filtruj(x, fir):
        out[a:a + len(kus)] = np.clip(kus * meritko, -32767, 32767)
        if prubeh:
            prubeh(min(1.0, (a + len(kus)) / len(x)))
    return out


def spektrum_souboru(cesta, kanal: int = 0, n: int = 1 << 15, kusu: int = 40) -> tuple[np.ndarray, np.ndarray, int]:
    """Průměrné spektrum neupravené nahrávky ze souboru (čte jen `kusu` krátkých úseků). Vrací (f, dB, vzorkování)."""
    import soundfile as sf
    with sf.SoundFile(str(cesta)) as s:
        rate, delka = s.samplerate, s.frames
        kanal = min(max(0, kanal), s.channels - 1)
        n = min(n, max(256, delka))
        okno = np.hanning(n)
        p = np.zeros(n // 2 + 1)
        zacatky = np.linspace(0, max(0, delka - n), kusu).astype(int)
        for z in zacatky:
            s.seek(int(z))
            d = s.read(n, dtype="float32", always_2d=True)[:, kanal]
            if len(d) < n:
                d = np.pad(d, (0, n - len(d)))
            p += np.abs(np.fft.rfft(d * okno)) ** 2
    p /= max(1, len(zacatky))
    db = 10 * np.log10(np.maximum(p, 1e-14))
    return np.fft.rfftfreq(n, 1 / rate), db - db.max(), rate
