"""Otáčky kazety u záznamů – kde na původní kazetě program leží, jako „počítadlo“ v osmibitových katalozích.

Otáčky = otáčky navíjecí cívky od začátku pásky (nezávisle na převodu počítadla konkrétního magnetofonu).
- Změřeno: nahrávka pořízená s dálkovým ovládáním (vedle WAV soubor .mgf.json s kalibrací pulzů cívky).
  Snímá-li magnetofon navíjecí cívku, otáčky = pulzy / pulzy na otáčku (ty se určí z kalibrace); jinak
  se z kalibrace vezme přesný čas od začátku pásky a otáčky se dopočtou z fyziky návinu.
- Odhad: bez měření se čas od začátku pásky bere jako čas v nahrávce (nahrávka začíná na začátku pásky).

Fyzika návinu: poloměr náboje r0, tloušťka pásku d; po navinutí délky s je poloměr √(r0² + d·s/π)
a otáček (r − r0)/d. Tloušťka podle délky strany: C-60 a kratší 18 µm, C-90 12 µm, C-120 9 µm.
"""
from __future__ import annotations

import math
from pathlib import Path

from .model import Strana, Zaznam

R0 = 0.0109                  # m, poloměr náboje cívky kompaktní kazety
V = 0.04762                  # m/s
PASKY = ((33 * 60, 18e-6, "C-60"), (48 * 60, 12e-6, "C-90"), (math.inf, 9e-6, "C-120"))


def pasek(delka_s: float) -> tuple[float, str]:
    """(tloušťka m, typ) podle délky strany."""
    return next((d, t) for mez, d, t in PASKY if delka_s <= mez)


def z_casu(tau: float, d: float, r0: float = R0) -> float:
    """Otáčky navíjecí cívky po tau sekundách přehrávání od začátku pásky."""
    s = V * max(0.0, tau)
    return (math.sqrt(r0 * r0 + d * s / math.pi) - r0) / d


def _model(strana: Strana):
    from .magnetofon import ModelPolohy, soubor_polohy
    if not strana.nahravka:
        return None
    p = soubor_polohy(Path(strana.nahravka))
    if not p.exists():
        return None
    try:
        m = ModelPolohy.nacti(p)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return m if m.koef is not None or m.prizpusob() else None


def prevod(strana: Strana):
    """Funkce čas v nahrávce -> otáčky a popis zdroje (uloží se do strana.pocitadlo)."""
    d, typ = pasek(strana.delka or 0)
    m = _model(strana)
    if m is None:
        return (lambda t: z_casu(t, d)), {"zdroj": "odhad z času", "pasek": typ}
    c0, c1, c2 = m.koef
    if c2 > 0 and c1 > 0:                       # navíjecí cívka: přímo z pulzů
        k = max(1, round(2 * math.pi * R0 / (c1 * V)))
        return (lambda t: max(0.0, (m.pulzy(t) or 0.0) / k)), {"zdroj": "změřeno (pulzy cívky)",
                                                                 "pulzu_na_otacku": k}
    return (lambda t: z_casu(t - c0, d)), {"zdroj": "změřený čas od začátku pásky", "pasek": typ}


def doplnit(strana: Strana) -> None:
    """Otáčky začátku a konce u všech záznamů strany."""
    f, popis = prevod(strana)
    strana.pocitadlo = popis
    for z in strana.zaznamy:
        doplnit_zaznam(z, f)


def doplnit_zaznam(z: Zaznam, f) -> None:
    z.otacky_od = None if z.cas_od is None else round(f(z.cas_od))
    z.otacky_do = None if z.cas_do is None else round(f(z.cas_do))


def text(z: Zaznam, strana: Strana | None = None) -> str:
    """„123“ změřeno, „≈123“ odhad."""
    if z.otacky_od is None:
        return ""
    odhad = not (strana and strana.pocitadlo.get("zdroj", "").startswith("změřen"))
    return ("≈" if odhad else "") + str(z.otacky_od)
