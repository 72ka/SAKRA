"""Sinclair ZX81 – standardní záznam ROM a domácí turbo FASTSAVER (podle zx81fastwav2p, J. Heřman).

ROM: bit = dávka pulzů (150 µs + 150 µs) a ticho 1300 µs; 4 pulzy = 0, 9 pulzů = 1. Bajty od MSB bez rámců.
  Soubor: jméno (poslední znak má bit 7), pak data od adresy 4009h do E_LINE (systémová proměnná 4014h).
FASTSAVER: bit = perioda (mezi vzestupnými průchody nulou) ~250 µs = 0, ~500 µs = 1; úvod aspoň 50 krátkých,
  dlouhý start bit, pak bity od MSB. Data jsou rovnou obsah souboru .P.
Výstup: .P (data od 4009h). Úplnost se ověří délkou podle E_LINE (záznam nemá kontrolní součet).

Záložní čtení ROM záznamu přes obálku: u některých kazet (střídavě vázaný záznam, profesionální kopírka) jede
dávka pulzů jen jako malé zvlnění na pomalé vlně – celá dávka zvedne úroveň, mezera ji stáhne a v mezeře je
pomalý hrb. Průchody nulou pak pulzy nenajdou. Pulzy se proto vytáhnou horní propustí (odečtení průměru přes
periodu pulzu), dávky se najdou z obálky a bit určí délka dávky (4 pulzy ~1,2 ms, 9 pulzů ~2,7 ms). Bez
kontrolního součtu se výsledek ověří strukturou souboru (řádky BASICu navazují až na D_FILE, 25 konců řádků).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..jadro.model import Blok, Soubor
from ..jadro.pulzy import Usek
from ..jadro.signaly import bajty_msb, behy_us, periody
from .zaklad import Kontext, Platforma, pripona, podil_v_pasmu

ZNAKY = {0x00: " ", 0x0B: '"', 0x0C: "£", 0x0D: "$", 0x0E: ":", 0x0F: "?", 0x10: "(", 0x11: ")", 0x12: ">",
         0x13: "<", 0x14: "=", 0x15: "+", 0x16: "-", 0x17: "*", 0x18: "/", 0x19: ";", 0x1A: ",", 0x1B: "."}
ZNAKY.update({0x1C + i: str(i) for i in range(10)})
ZNAKY.update({0x26 + i: chr(65 + i) for i in range(26)})

# FASTSAVER: meze z zx81fastwav2p (vzorky při 44,1 kHz) převedené na µs
S1 = 1e6 / 4000
F_L1 = (44100 / 4000 - 3) / 44100 * 1e6       # 182 µs
F_RES = 1.5 * 44100 / 4000 / 44100 * 1e6        # 375 µs
F_H2 = (2 * 44100 / 4000 + 4) / 44100 * 1e6     # 591 µs

# ROM přes obálku
OB_PERIODA_US = 300         # perioda pulzu 150 + 150 µs: okno horní propusti i obálky
OB_REL = 0.35               # práh dávky vůči místní úrovni obálky
OB_DIRA_US = 500            # kratší pokles uvnitř dávky není mezera (nominální mezera 1300 µs)
OB_MIN_DAVKA_US = 600       # kratší = šum
OB_MAX_DAVKA_US = 3900      # delší dávka = slité dávky (mezera nespadla pod práh) -> rozdělit
OB_MIN_CAST_US = 1000       # při dělení: nejkratší část
OB_HLOUBKA = 0.7            # dělit jen v poklesu obálky pod tento podíl úrovně dávky
OB_HRANICE_US = 2200        # délka dávky: kratší = 0 (4 pulzy), delší = 1 (9 pulzů)
OB_REL_PULZ = 0.25          # hystereze vzestupu pulzu vůči místní úrovni obálky
OB_HRANICE_ROZESTUP_US = 3250  # rozestup začátků dávek: 0 = 1200 + 1300 µs, 1 = 2700 + 1300 µs
OB_MAX_ROZESTUP_US = 5000   # delší rozestup = výpadek nebo konec, bit podle délky dávky
OB_MAX_DELKA_S = 12 * 60    # delší úsek není jeden program ZX81 (16 KB ~ 7 min)


def text_zx81(data: bytes) -> str:
    return "".join(ZNAKY.get(b & 0x7F, "?") for b in data)


def _delka_p(data: bytes) -> int | None:
    """Očekávaná délka .P podle E_LINE (4014h, tj. posun 0Bh od 4009h)."""
    if len(data) < 0x0D:
        return None
    e_line = data[0x0B] | data[0x0C] << 8
    n = e_line - 0x4009
    return n if 0x74 < n <= 0xBFF7 else None


def _texty(data: bytes) -> list[str]:
    out = []
    for kus in text_zx81(data).split("?"):
        kus = kus.strip()
        if len(kus) >= 5 and sum(c.isalpha() for c in kus) >= 3 and kus not in out:
            out.append(kus)
    return out[:30]


def _prumer(x: np.ndarray, n: int) -> np.ndarray:
    c = np.concatenate(([0.0], np.cumsum(x, dtype=np.float64)))
    a = np.clip(np.arange(len(x)) - n // 2, 0, len(x))
    b = np.clip(a + n, 0, len(x))
    return ((c[b] - c[a]) / np.maximum(b - a, 1)).astype(np.float32)


def rom_obalka(x: np.ndarray, rate: int) -> tuple[list[int], np.ndarray, int]:
    """ROM záznam z obálky dávek. Vrací (bity, vzorek začátku dávky, nejasných dávek)."""
    x = x.astype(np.float32)
    n = max(2, int(round(OB_PERIODA_US * rate / 1e6)))
    y = x - _prumer(x, n)
    e = _prumer(np.abs(y), n)
    # místní úroveň: 90. percentil po 20 ms, maximum přes ±2 bloky; spodní mez proti šumu v tichu
    blk = max(1, int(0.02 * rate))
    m = len(e) // blk
    if m < 5:
        return [], np.zeros(0, np.int64), 0
    pk = np.percentile(e[:m * blk].reshape(m, blk), 90, axis=1)
    okoli = pk.copy()
    for d in (1, 2):
        okoli[d:] = np.maximum(okoli[d:], pk[:-d])
        okoli[:-d] = np.maximum(okoli[:-d], pk[d:])
    okoli = np.maximum(okoli, 0.1 * float(np.percentile(pk, 95)))
    prah = np.repeat(okoli * OB_REL, blk)
    prah = np.concatenate((prah, np.full(len(e) - len(prah), prah[-1])))
    hr = np.diff(np.concatenate(([0], (e > prah).astype(np.int8), [0])))
    zac, kon = np.flatnonzero(hr == 1), np.flatnonzero(hr == -1)
    if not len(zac):
        return [], np.zeros(0, np.int64), 0
    spoj = (zac[1:] - kon[:-1]) < OB_DIRA_US * rate / 1e6
    zac = zac[np.concatenate(([True], ~spoj))]
    kon = kon[np.concatenate((~spoj, [True]))]
    us = 1e6 / rate
    davky: list[tuple[int, int]] = []

    def rozdel(a: int, b: int) -> None:
        cast = int(OB_MIN_CAST_US / us)
        if (b - a) * us <= OB_MAX_DAVKA_US or b - a <= 2 * cast + 1:
            davky.append((a, b))
            return
        i = a + cast + int(np.argmin(e[a + cast:b - cast]))
        if e[i] > OB_HLOUBKA * np.percentile(e[a:b], 90):
            davky.append((a, b))
            return
        # začátek druhé dávky: kde obálka za poklesem znovu vystoupá do půli úrovně dávky
        vystup = np.flatnonzero(e[i:b] > (e[i] + np.percentile(e[a:b], 90)) / 2)
        j = i + int(vystup[0]) if len(vystup) else i
        rozdel(a, i)
        rozdel(j, b)

    for a, b in zip(zac, kon):
        if (b - a) * us >= OB_MIN_DAVKA_US:
            rozdel(int(a), int(b))
    if not davky:
        return [], np.zeros(0, np.int64), 0
    d = np.array(davky)
    # bit rozhodnou hlasy tří znaků dávky (každý zvlášť se na špatném záznamu občas splete):
    #  - délka dávky: 4 pulzy ~1,5 ms, 9 pulzů ~3 ms (konec dávky se v dobíhajícím zvlnění hledá hůř),
    #  - rozestup začátků: náběh je ostrý a mezera pevná -> 0 ~2,5 ms, 1 ~4 ms (ne před výpadkem),
    #  - počet pulzů (vzestupů zvlnění) jako v ROM ZX81; slabé zvlnění se může nedopočítat.
    delky = (d[:, 1] - d[:, 0]) * us
    rozestup = np.append(np.diff(d[:, 0]) * us, np.inf)
    hlas_delka = delky > OB_HRANICE_US
    hlas_rozestup = rozestup > OB_HRANICE_ROZESTUP_US
    mame_rozestup = rozestup < OB_MAX_ROZESTUP_US
    urov = np.repeat(okoli * OB_REL_PULZ, blk)
    urov = np.concatenate((urov, np.full(len(y) - len(urov), urov[-1])))
    st = np.zeros(len(y), np.int8)
    st[y > urov] = 1
    st[y < -urov] = -1
    i = np.flatnonzero(st)
    v = st[i]
    vzestupy = i[1:][(v[1:] == 1) & (v[:-1] == -1)]
    okraj = int(200 / us)
    pulzy = np.searchsorted(vzestupy, d[:, 1] + okraj) - np.searchsorted(vzestupy, d[:, 0] - okraj)
    hlas_pulzy = pulzy >= 7
    mame_pulzy = (pulzy >= 3) & (pulzy <= 12)
    jedna = hlas_delka.astype(int) + np.where(mame_rozestup, hlas_rozestup, 0) + np.where(mame_pulzy, hlas_pulzy, 0)
    hlasu = 1 + mame_rozestup.astype(int) + mame_pulzy.astype(int)
    bity = np.where(2 * jedna == hlasu, np.where(mame_pulzy, hlas_pulzy, hlas_delka), 2 * jedna > hlasu)
    nejasne = int(np.sum((jedna > 0) & (jedna < hlasu)))
    return bity.astype(int).tolist(), d[:, 0], nejasne


def struktura_ok(data: bytes) -> bool:
    """Soubor .P drží pohromadě: řádky BASICu od 407Dh navazují až na D_FILE a display file má 25 konců řádků."""
    if len(data) < 0x0D or (n := _delka_p(data)) is None or len(data) < n:
        return False
    sv = lambda a: data[a - 0x4009] | data[a - 0x4009 + 1] << 8  # noqa: E731
    d_file, vars_ = sv(0x400C), sv(0x4010)
    if not 0x407D <= d_file < vars_ <= 0x4009 + n:
        return False
    i, konec = 0x407D - 0x4009, d_file - 0x4009
    while i < konec:
        if i + 4 > konec:
            return False
        delka = data[i + 2] | data[i + 3] << 8
        if delka == 0 or i + 4 + delka > konec or data[i + 3 + delka] != 0x76:
            return False
        i += 4 + delka
    return data[konec:vars_ - 0x4009].count(0x76) == 25


def rom_bity(r: np.ndarray) -> tuple[list[int], list[int], int]:
    """Dávky krátkých běhů oddělené tichem -> bity. Vrací (bity, index běhu začátku bitu, nejasných dávek)."""
    kratke = r < 450
    bity, kde, nejasne = [], [], 0
    i = 0
    n = len(r)
    while i < n:
        if not kratke[i]:
            i += 1
            continue
        j = i
        while j < n and kratke[j]:
            j += 1
        pulzu = (j - i + 1) // 2
        if pulzu >= 2:
            if not (3 <= pulzu <= 5 or 8 <= pulzu <= 10):
                nejasne += 1
            bity.append(1 if pulzu >= 7 else 0)
            kde.append(i)
        i = j
    return bity, kde, nejasne


def fast_bity(per: np.ndarray, pul: np.ndarray | None = None):
    """FASTSAVER: úvod ≥ 50 krátkých, dlouhý start bit, pak bity. Vrací (bity, index periody, nejisté indexy).

    Poslední bit před tichem nemá koncovou hranu periody – určí se z jeho první půlvlny (`pul[k]`)."""
    kratke = (per > F_L1) & (per < F_RES)
    for i in range(50, len(per)):
        if per[i] >= F_RES and kratke[i - 50:i].all():
            zac = i + 1
            break
    else:
        return [], [], []
    bity, kde, nejiste = [], [], []
    spatnych = 0
    pred_chybou = 0                     # délka proudu před poslední řadou chybných period
    for k in range(zac, len(per)):
        d = per[k]
        if F_L1 < d < F_H2:
            bity.append(0 if d < F_RES else 1)
            spatnych = 0
        else:
            if spatnych == 0:
                pred_chybou = len(bity)
            spatnych += 1
            if spatnych >= 8 or d > 4 * F_H2:          # konec záznamu
                break
            bity.append(0 if d <= F_RES else 1)
            nejiste.append(len(bity) - 1)
        kde.append(k)
    if spatnych:                        # chybné periody na konci = už ticho nebo šum, ne data
        del bity[pred_chybou:], kde[pred_chybou:]
        nejiste = [x for x in nejiste if x < pred_chybou]
    konec = kde[-1] + 1 if kde else zac
    if len(bity) % 8 == 7 and pul is not None and konec < len(pul) and F_L1 < 2 * pul[konec] < F_H2:
        bity.append(0 if 2 * pul[konec] < F_RES else 1)
        kde.append(konec)
    n = len(bity) // 8 * 8
    return bity[:n], kde[:n], [x for x in nejiste if x < n]


class ZX81(Platforma):
    id = "zx81"
    pocitac = "ZX81"
    varianta = ""
    pasmo = (100, 12000)       # doporučená ekvalizace (ořez pod, nad v Hz): pulzy 150 + 150 µs (3,3 kHz), FASTSAVER 2–4 kHz
    barva = "#9C5BD1"
    pripona = "p"
    poradi = 25

    def skore(self, usek: Usek, rate: int) -> float:
        h = usek.histogram
        rom = podil_v_pasmu(h, 90, 260) > 0.6 and podil_v_pasmu(h, 1000, 2500) > 0.03
        fast = podil_v_pasmu(h, 80, 330) > 0.85
        # ROM přes obálku: průchody nulou dávají jen pomalou vlnu (dávka ~1,5/3 ms, mezera ~1 ms)
        obalka = podil_v_pasmu(h, 1000, 2500) > 0.5 and usek.delka <= OB_MAX_DELKA_S
        return 0.8 if rom or fast else 0.6 if obalka else 0.0

    def dekoduj(self, ktx: Kontext, useky: list[Usek]) -> list[Soubor]:
        p = ktx.pulzy
        out = []
        for u in useky:
            r = behy_us(p, u.i0, u.i1)
            bity, kde, nejasne = rom_bity(r)
            if len(bity) >= 8 * 0x80:
                s = self._rom(bity, p.hrany[u.i0 + np.array(kde)] / p.rate, nejasne)
                if s and s.bloky[0].ok:
                    out.append(s)
                    continue
            vadny = s if len(bity) >= 8 * 0x80 else None
            pocet = len(out)
            for smer in (1, -1):          # zx81fastwav2p měří od vzestupných průchodů nulou
                per, zac = periody(p, u.i0, u.i1, smer)
                hr = np.flatnonzero(p.urovne[u.i0:u.i1 + 1] == smer) + u.i0
                hr = hr[hr < u.i1]
                pul = (p.hrany[hr + 1] - p.hrany[hr]) * 1e6 / p.rate
                bity, kde, nejiste = fast_bity(per, pul)
                s = self._fast(bity, kde, nejiste, zac, p.rate) if len(bity) >= 8 * 0x80 else None
                if s and s.bloky[0].ok:
                    out.append(s)
                    break
            if len(out) == pocet and u.delka <= OB_MAX_DELKA_S:
                s = self._rom_obalka(ktx, u)
                if s:
                    out.append(s)
            if len(out) == pocet and vadny:
                out.append(vadny)           # vadný ROM záznam (aspoň do přehledu, s chybou)
        return out

    def _rom_obalka(self, ktx: Kontext, u: Usek) -> Soubor | None:
        rate = ktx.nahravka.rate
        a = max(0, int((u.zacatek - 0.05) * rate))
        x = ktx.nahravka.vzorky[a:int((u.konec + 0.05) * rate)]
        bity, zac, nejasne = rom_obalka(x, rate)
        if len(bity) < 8 * 0x80:
            return None
        casy = (zac + a) / rate
        # před záznamem může být pár falešných dávek (náběh, šum) -> hledá se začátek s platným souborem
        nahradni = None
        for od in range(min(400, len(bity) - 8 * 0x80)):
            s = self._rom(bity[od:], casy[od:], nejasne, obalka=True)
            if s and not s.bloky[0].ok:
                s = self._dopln_vypadek(bity[od:], casy[od:], nejasne, s) or s
            if s and s.bloky[0].ok:
                return s
            if s and nahradni is None and s.kompletni:
                nahradni = s
        return nahradni

    def _dopln_vypadek(self, bity, casy, nejasne, s: Soubor) -> Soubor | None:
        """Jediný výpadek (dávky bez pulzů, mezera nad 5 ms): počet chybějících bitů připouští délka mezery
        (0 ~2,5 ms, 1 ~4 ms), správný počet potvrdí struktura souboru (za výpadkem musí řádky BASICu dál
        navazovat). Hodnoty bitů jsou jen odhad podle délky mezery -> bajty se označí jako neznámé."""
        dj = s.info["delka_jmena"]
        n = _delka_p(s.bloky[0].data[dj:])
        rozestup = np.diff(casy[:8 * (dj + n)]) * 1e6
        vypadky = np.flatnonzero(rozestup > OB_MAX_ROZESTUP_US)
        if len(vypadky) != 1:
            return None
        i = int(vypadky[0])
        zbyva = rozestup[i] - (4000 if bity[i] else 2500)     # mezera bez bitu i (ten určil rozestup/délka)
        for chybi in range(max(1, int(zbyva / 4000)), min(16, int(np.ceil(zbyva / 2500))) + 1):
            jednicek = int(np.clip(round((zbyva - 2500 * chybi) / 1500), 0, chybi))
            doplnek = [0] * (chybi - jednicek) + [1] * jednicek
            t = np.linspace(casy[i], casy[i + 1], chybi + 2)[1:-1]
            s2 = self._rom(list(bity[:i + 1]) + doplnek + list(bity[i + 1:]),
                           np.concatenate((casy[:i + 1], t, casy[i + 1:])), nejasne, obalka=True)
            if s2 and s2.bloky[0].ok:
                b = s2.bloky[0]
                b.chybne_bajty = list(range((i + 1) // 8 - dj, (i + chybi) // 8 - dj + 1))
                b.oprava = f"výpadek signálu v {float(casy[i]):.1f} s: {chybi} b odhadnuto z délky mezery"
                s2.info["vypadek_s"] = round(float(casy[i]), 3)
                return s2
        return None

    def _rom(self, bity, casy, nejasne, obalka: bool = False) -> Soubor | None:
        b = bajty_msb(np.array(bity[:8 * 128], np.uint8))
        konec_jmena = next((i for i, x in enumerate(b[:127]) if x & 0x80), None)
        if konec_jmena is None or (obalka and any((x & 0x7F) > 0x3F for x in b[:konec_jmena + 1])):
            return None
        b = bajty_msb(np.array(bity, np.uint8))
        jm, data = b[:konec_jmena + 1], b[konec_jmena + 1:]
        n = _delka_p(data)
        if n is None:
            return None
        # záznam přes obálku se nedá ověřit pulzy jednotlivě -> rozhodne struktura souboru
        ok = len(data) >= n and (struktura_ok(data[:n]) if obalka else not nejasne)
        t0 = float(casy[0])
        t1 = float(casy[min(len(casy) - 1, 8 * (konec_jmena + 1 + n))])
        blok = Blok(t0, t1, "data", None, bytes(jm + data[:n]), ok)
        s = Soubor(self.id, "", text_zx81(jm), "Program", bloky=[blok], overeno=False)
        s.info.update({"delka_jmena": len(jm), "nejasnych_davek": nejasne})
        if obalka:
            s.info["cteni"] = "obálka dávek"
        self.dokonci(s)
        return s

    def _fast(self, bity, kde, nejiste, zac, rate) -> Soubor | None:
        data = bajty_msb(np.array(bity, np.uint8))
        n = _delka_p(data)
        if n is None:
            return None
        ok = len(data) >= n and not [x for x in nejiste if x < 8 * n]
        t0 = float(zac[max(0, kde[0] - 52)]) / rate
        t1 = float(zac[min(kde[min(len(kde) - 1, 8 * n)], len(zac) - 1)]) / rate
        blok = Blok(t0, t1, "data", None, data[:n], ok,
                    chybne_bajty=sorted({x // 8 for x in nejiste if x < 8 * n}))
        s = Soubor(self.id, "", "", "Program", bloky=[blok], overeno=False)
        s.info.update({"turbo": "FASTSAVER", "nejistych_bitu": len(nejiste)})
        self.dokonci(s)
        return s

    def dokonci(self, s: Soubor) -> None:
        b = s.bloky[0]
        dj = s.info.get("delka_jmena", 0)
        data = b.data[dj:]
        n = _delka_p(data)
        s.kompletni = n is not None and len(data) >= n
        s.chybi = []
        txt = _texty(data)
        s.nazev = s.nazev_bloku or (txt[0][:24] if txt else "(bez jména)")
        s.info.update({"delka_dat": len(data), "texty": txt})
        s._data = data  # type: ignore[attr-defined]

    def turbo(self, s: Soubor) -> str:
        return s.info.get("turbo", "Není v Turbo")

    def cisty_signal(self, s: Soubor):
        """ROM: jméno a data, bit = 4 (0) nebo 9 (1) pulzů 150 + 150 µs a 1300 µs ticha.
        FASTSAVER: úvod 400 krátkých půlvln, start bit, bit = perioda 250 µs (0) / 500 µs (1)."""
        from ..jadro.cisty import Signal, uvod
        sig = Signal()
        data = s.bloky[0].data
        if s.info.get("turbo") == "FASTSAVER":
            d = [125.0] * 400 + [250.0, 250.0]
            for x in data:
                for q in range(7, -1, -1):
                    d += [250.0, 250.0] if (x >> q) & 1 else [125.0, 125.0]
            sig.pulzy(d)
        else:
            for x in data:
                for q in range(7, -1, -1):
                    for _ in range(9 if (x >> q) & 1 else 4):
                        sig.uroven(1, 150.0)
                        sig.uroven(-1, 150.0)
                    sig.uroven(-1, 1300.0)
        return uvod(sig)

    def zapis(self, s: Soubor, cil: Path) -> list[Path]:
        out = pripona(cil, ".p")
        out.write_bytes(s.bloky[0].data[s.info.get("delka_jmena", 0):])
        return [out]
