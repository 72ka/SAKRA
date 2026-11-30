"""Archivní balíček (dump) kazety: složka pojmenovaná inventárním číslem, názvy v balíčku anglicky.

    HH08518/
      metadata_HH08518.xlsx        tabulka podle vzoru Herního archivu
      HH08518 (1).wav, …           původní nahrávky stran (beze změny)
      REPORT/report_HH08518.json   všechna data strojově čitelně
      REPORT/SHA1SUMS              kontrolní součty (cesty od kořene balíčku)
      SIDE_1/KORAB/KORAB.tzx|tap|csw|…, KORAB.wav (čistý signál), KORAB.png (obrazovka)
      PHOTOS/HH08518_photo_1.jpg   fotky kazety (jsou-li)
Výřezy původní nahrávky se do složek programů nedávají – celá nahrávka strany je v kořeni. Čistý signál
(Clean WAV, mono 22,05 kHz) se vytvoří z přečtených dat na přání, u platforem bez formátu pro emulátor vždy.
Nerozpoznané úseky se zvlášť neukládají – jsou v původní nahrávce.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from . import AUTOR, PREZDIVKA, ROK, URCENI, WEB, __version__
from .jadro.analyza import VysledekStrany
from .jadro.model import Kazeta, kazeta_do_json
from .metadata import excel
from .platformy import podle_id
from .platformy.zaklad import pripona

TIP_CISTY = ("U platforem bez formátu pro emulátor (POTAS, ŠMS VÚVT, datové soubory IQ 151) se přikládá vždy. Výřezy původní nahrávky se do složek programů nedávají – celá nahrávka je v kořeni balíčku.")
ZAKAZANE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def bezpecne_jmeno(s: str, nejvic: int = 80) -> str:
    s = ZAKAZANE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:nejvic] or "unnamed"


def sha1(cesta: Path) -> str:
    h = hashlib.sha1()
    with open(cesta, "rb") as f:
        for kus in iter(lambda: f.read(1 << 20), b""):
            h.update(kus)
    return h.hexdigest()


def _unikatni(slozka: Path, jmeno: str) -> Path:
    """Cesta ve složce, která ještě neexistuje: jméno, jinak jméno_2, jméno_3…"""
    cil, n = slozka / jmeno, 2
    while cil.exists():
        cil, n = slozka / f"{jmeno}_{n}", n + 1
    return cil


def exportuj(kazeta: Kazeta, kam: Path, vysledky: dict[int, VysledekStrany] | None = None,
             prubeh=None, kopirovat_zdroj: bool = True, cisty_wav: bool = False,
             snimky: bool = True, sbalit_7z: bool = False) -> Path:
    """`kopirovat_zdroj`: přiložit původní nahrávky stran (kopie souborů beze změny).
    `cisty_wav`: ke každému programu čistý signál <jméno>.wav (Clean WAV z přečtených dat, mono 22,05 kHz;
    u platforem bez formátu pro emulátor – `Platforma.jen_wav` – vždy). Výřezy původní nahrávky se nedělají.
    `snimky`: u ZX Spectra spustit program v emulátoru a uložit obrazovku po spuštění (a nahrávací obrazovku).
    `sbalit_7z`: výsledkem je jeden soubor <inventární číslo>.7z (uvnitř stejná složka), složka se pak smaže.
    Vrací složku balíčku, nebo soubor .7z."""
    pr_cely = prubeh or (lambda x, t="": None)
    # se 7z zabere balení (LZMA2) většinu času – průběh: export 0–40 %, balení 40–100 %
    pr = (lambda x, t="": pr_cely(0.4 * x, t)) if sbalit_7z else pr_cely
    inv = bezpecne_jmeno(kazeta.inventar.cislo or "cassette")
    d = Path(kam) / inv
    d.mkdir(parents=True, exist_ok=True)
    (d / "REPORT").mkdir(exist_ok=True)
    celkem = sum(len(s.zaznamy) for s in kazeta.strany) + len(kazeta.strany) + 1
    hotovo = 0

    for s in kazeta.strany:
        zdroj = Path(s.nahravka) if s.nahravka else None
        if kopirovat_zdroj and zdroj and zdroj.exists():
            pr(hotovo / celkem, f"Kopie nahrávky strany {s.cislo}")
            cil = d / zdroj.name
            if cil.exists():                       # dvě strany se stejným jménem souboru (z různých složek)
                cil = d / f"{zdroj.stem}_side_{s.cislo}{zdroj.suffix}"
            shutil.copyfile(zdroj, cil)
        hotovo += 1
        strana = d / f"SIDE_{s.cislo}"
        for z in s.zaznamy:
            pr(hotovo / celkem, f"Strana {s.cislo}: {z.nazev}")
            hotovo += 1
            if z.soubor is None or z.funkcni_edit == "Ne":   # nefunkční program nemá v dumpu vlastní soubory
                continue
            strana.mkdir(exist_ok=True)
            slozka = _unikatni(strana, bezpecne_jmeno(z.nazev))
            slozka.mkdir()
            zaklad = slozka / slozka.name
            pl = podle_id(z.soubor.platforma)
            vystupy = pl.zapis(z.soubor, zaklad) if pl else []
            if snimky and pl is not None and hasattr(pl, "snimky") and z.soubor.ok:
                pr(hotovo / celkem, f"Strana {s.cislo}: {z.nazev} – spouštím v emulátoru")
                try:
                    from .platformy.zx import zapis_snimky
                    vystupy += zapis_snimky(z.soubor, zaklad)
                except Exception as e:  # noqa: BLE001 – snímek je doplněk
                    z.soubor.info["poznamka_emulace"] = f"emulace selhala: {e}"
            if pl is not None and (cisty_wav or pl.jen_wav(z.soubor)):
                sig = pl.cisty_signal(z.soubor)
                if sig is not None:
                    w = pripona(zaklad, ".wav")
                    sig.zapis(w)
                    vystupy.append(w)
            z.soubor.vystup = {p.relative_to(d).as_posix(): sha1(p) for p in vystupy}

    if kazeta.fotky:
        for i, f in enumerate(kazeta.fotky, 1):
            f = Path(f)
            if f.exists():
                (d / "PHOTOS").mkdir(exist_ok=True)
                shutil.copyfile(f, d / "PHOTOS" / f"{inv}_photo_{i}{f.suffix.lower()}")
    pr(hotovo / celkem, "Metadata")
    excel.exportuj(kazeta, d / f"metadata_{inv}.xlsx")
    meta = kazeta_do_json(kazeta)
    meta["sakra"] = {"verze": __version__, "autor": f"{AUTOR} ({PREZDIVKA})", "rok": ROK,
                     "urceni": URCENI, "web": WEB}
    (d / "REPORT" / f"report_{inv}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                                                     encoding="utf-8")
    soucty = d / "REPORT" / "SHA1SUMS"
    soubory = sorted(p for p in d.rglob("*") if p.is_file() and p != soucty)
    soucty.write_text("".join(f"{sha1(p)}  {p.relative_to(d).as_posix()}\n" for p in soubory), encoding="utf-8")
    if sbalit_7z:
        d = sbal_7z(d, lambda x, t="": pr_cely(0.4 + 0.6 * x, t))
    pr_cely(1.0, "Hotovo")
    return d


def sbal_7z(slozka: Path, prubeh=None) -> Path:
    """Složku zabalí do <jméno>.7z vedle ní (uvnitř je složka i s cestami, komprese LZMA2) a složku smaže.
    Archiv se píše do dočasného souboru a přejmenuje až hotový – nepovedené balení nic nepřepíše ani nesmaže.
    Průběh podle objemu zabalených dat."""
    import py7zr
    pr = prubeh or (lambda x, t="": None)
    cil = slozka.parent / f"{slozka.name}.7z"
    docasny = slozka.parent / f".{slozka.name}.7z.tmp"
    polozky = sorted(slozka.rglob("*"))
    celkem = max(1, sum(p.stat().st_size for p in polozky if p.is_file()))
    hotovo = 0
    try:
        with py7zr.SevenZipFile(docasny, "w") as z:
            z.write(slozka, slozka.name)
            for p in polozky:
                pr(hotovo / celkem, f"Balím do 7z: {hotovo * 100 // celkem} %")
                z.write(p, f"{slozka.name}/{p.relative_to(slozka).as_posix()}")
                if p.is_file():
                    hotovo += p.stat().st_size
        docasny.replace(cil)
    finally:
        docasny.unlink(missing_ok=True)
    shutil.rmtree(slozka)
    return cil
