"""Dávková linka (návrh C): fronta nahrávek, automatické zpracování, ruční kontrola jen sporných kazet.

Soubory se seskupí do kazet podle inventárního čísla v názvu (HH08518 (1).wav + HH08518 (2).wav = jedna kazeta).
Leží-li vedle nahrávek Excel se stejným inventárním číslem, načtou se z něj metadata.
Každá zpracovaná kazeta se uloží jako projekt .sakra (dá se otevřít na Pracovním stole); bezchybné se mohou
rovnou exportovat do archivu. V seznamu jde vybrat víc kazet a akce (schválit, zpracovat znovu, exportovat,
odebrat) se provedou na všech; celá dávka (fronta, stavy, výsledky a pravidla) se dá uložit a načíst.
"""
from __future__ import annotations

import html
import json
import re
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path

import soundfile as sf
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from ..balicek import TIP_CISTY, bezpecne_jmeno, exportuj
from ..jadro.analyza import popis_stavu
from ..jadro.model import Kazeta, cas_text
from ..jadro.texty import pocet
from ..metadata import excel
from ..platformy import podle_id
from ..projekt import PRIPONA, cislo_strany, inventarni_cislo, uloz, zpracuj
from .. import nastaveni
from ..i18n import tr, tr_data
from . import ikony
from .vyber_platformy import combo_platformy

PRIPONY = (".wav", ".flac", ".aif", ".aiff", ".ogg")
PRIPONA_DAVKY = ".sakra-davka"
STAVY = {
    "fronta": (tr("◷ ve frontě"), "#8A93A3"),
    "bezi": (tr("⟳ zpracovává se"), "#4A86C8"),
    "hotovo": (tr("✓ hotovo"), "#2EA866"),
    "kontrola": (tr("⚠ ke kontrole"), "#D08A10"),
    "chyba": (tr("✗ chyba"), "#E04848"),
}


@dataclass
class Polozka:
    inv: str
    nahravky: dict[int, Path]
    xlsx: Path | None = None
    stav: str = "fronta"
    delka: float = 0.0
    platformy: list[str] = field(default_factory=list)
    souboru: int = 0
    chyb: int = 0
    k_kontrole: list[str] = field(default_factory=list)
    vysledek: list[str] = field(default_factory=list)
    projekt: Path | None = None
    balicek: Path | None = None
    zprava: str = ""
    prubeh: float = 0.0


def polozka_do_json(p: Polozka) -> dict:
    d = asdict(p)
    d["nahravky"] = {str(k): str(v) for k, v in p.nahravky.items()}
    for k in ("xlsx", "projekt", "balicek"):
        d[k] = str(d[k]) if d[k] is not None else None
    if d["stav"] == "bezi":                     # rozpracovaná se po načtení zpracuje znovu
        d["stav"], d["prubeh"] = "fronta", 0.0
    return d


def polozka_z_json(d: dict) -> Polozka:
    d = dict(d)
    d["nahravky"] = {int(k): Path(v) for k, v in d.get("nahravky", {}).items()}
    for k in ("xlsx", "projekt", "balicek"):
        d[k] = Path(d[k]) if d.get(k) else None
    zname = set(Polozka.__dataclass_fields__)
    p = Polozka(**{k: v for k, v in d.items() if k in zname})
    if p.stav not in STAVY or p.stav == "bezi":
        p.stav = "fronta"
    return p


def seskup(cesty: list[Path]) -> list[Polozka]:
    """Nahrávky -> kazety podle inventárního čísla (nebo jména bez označení strany)."""
    kazety: dict[str, Polozka] = {}
    for c in sorted(cesty):
        inv = inventarni_cislo(c)
        klic = inv or re.sub(r"\s*(\(\d\)|[ _-](strana|side|str)[ _-]*[12AB]|[ _-][AB])$", "", c.stem, flags=re.I)
        p = kazety.setdefault(klic, Polozka(inv or bezpecne_jmeno(klic), {}))
        n = cislo_strany(c, 0) or 1
        while n in p.nahravky:
            n += 1
        p.nahravky[n] = c
        xlsx = c.with_name(f"{p.inv}.xlsx")
        if inv and xlsx.exists():
            p.xlsx = xlsx
        try:
            p.delka += sf.info(str(c)).duration
        except Exception:  # noqa: BLE001
            pass
    return list(kazety.values())


class Zpracovani(QThread):
    zmena = Signal(object)          # Polozka (index se může změnit – položky jde za běhu odebírat)

    def __init__(self, davky: "Davky", volby: dict):
        super().__init__(davky)
        self.d = davky
        self.volby = volby            # kopie nastavení z widgetů (vlákno na widgety nesahá)
        self.zastavit = False

    def run(self):
        while not self.zastavit:
            i = next((i for i, p in enumerate(self.d.polozky) if p.stav == "fronta"), None)
            if i is None:
                return
            p = self.d.polozky[i]
            p.stav = "bezi"
            self.zmena.emit(p)
            try:
                self._zpracuj(p)
            except Exception:  # noqa: BLE001 – chyba jedné kazety nezastaví dávku
                p.stav, p.zprava = "chyba", traceback.format_exc().strip().splitlines()[-1]
            self.zmena.emit(p)

    def _zpracuj(self, p: Polozka):
        kazeta = excel.importuj(p.xlsx) if p.xlsx else Kazeta()
        nastaveni.pouzij_vychozi_profil(kazeta)          # prázdné údaje o pracovišti z výchozího profilu
        kazeta.inventar.cislo = kazeta.inventar.cislo or p.inv
        kazeta.platforma = self.volby.get("platforma", "")
        if self.volby.get("ekvalizace"):
            kazeta.ekvalizace.rezim = "doporucena"

        def pr(x, t=""):
            p.prubeh = float(x)
            self.zmena.emit(p)
        vysledky = zpracuj(kazeta, p.nahravky, pr)
        zaznamy = [(s.cislo, z) for s in kazeta.strany for z in s.zaznamy]
        p.souboru = sum(1 for _, z in zaznamy if z.soubor)
        p.chyb = sum(1 for _, z in zaznamy if z.stav == "chyba")
        p.platformy = sorted({podle_id(z.soubor.platforma).pocitac if podle_id(z.soubor.platforma) else z.platforma
                              for _, z in zaznamy if z.soubor})
        p.k_kontrole = [f"{c}-{cas_text(z.cas_od)} {tr_data(z.nazev)}: " + {
            "chyba": tr("chyba čtení – ") + (tr_data(popis_stavu(z.soubor)) if z.soubor else ""),
            "nerozpoznáno": tr("úsek bez platformy (zůstane jen v původní nahrávce). Určit platformu?"),
            "neověřeno": tr("formát bez kontrolního součtu, ověřeno jen délkou")}[z.stav]
            for c, z in zaznamy if z.stav in ("chyba", "nerozpoznáno", "neověřeno") and z.typ != "Audio"]
        pocty: dict[str, int] = {}
        for _, z in zaznamy:
            if z.soubor:
                pl = podle_id(z.soubor.platforma)
                k = f"{z.platforma} · {z.soubor.info.get('format') or (pl.pripona.upper() if pl else '')}"
                pocty[k] = pocty.get(k, 0) + 1
        nerozp = sum(1 for _, z in zaznamy if z.nerozpoznano and z.typ != "Audio")
        p.vysledek = [f"{k}: {v}" for k, v in pocty.items()] + (
            [tr("Nerozpoznáno: {0}").format(nerozp)] if nerozp else []
        )
        opr = sum(1 for _, z in zaznamy if z.stav == "opraveno")
        if opr:
            p.vysledek.append(tr("Opraveno z kopií: {0}").format(opr))
        vystup = Path(self.volby["vystup"])
        (vystup / "projekty").mkdir(parents=True, exist_ok=True)
        p.projekt = vystup / "projekty" / f"{bezpecne_jmeno(kazeta.inventar.cislo)}{PRIPONA}"
        uloz(kazeta, p.projekt)
        sporna = bool(p.chyb or nerozp)
        p.stav = "kontrola" if sporna else "hotovo"
        if self.volby["auto"] and not sporna:
            p.balicek = exportuj(kazeta, vystup, vysledky, kopirovat_zdroj=self.volby["zdroj"],
                                 cisty_wav=self.volby["cisty"], snimky=self.volby["snimky"])
            uloz(kazeta, p.projekt)


class Davky(QWidget):
    def __init__(self, okno, parent=None):
        super().__init__(parent)
        self.okno = okno
        self.nastaveni = nastaveni.nastaveni()
        self.polozky: list[Polozka] = []
        self.vlakno: Zpracovani | None = None
        self.filtr = "vse"
        self._velikosti: dict[str, int] = {}

        # lišta
        pridat = QPushButton(tr("+ Přidat nahrávky…"))
        pridat.clicked.connect(self._pridej_soubory)
        slozka = QPushButton(tr("+ Přidat složku…"))
        slozka.clicked.connect(self._pridej_slozku)
        self.start = QPushButton(tr("▶ Spustit"))
        self.start.setProperty("primarni", True)
        self.start.clicked.connect(self.spust)
        self.pauza = QPushButton(tr("Pozastavit"))
        self.pauza.clicked.connect(self.pozastav)
        self.export = QPushButton(tr("Exportovat schválené"))
        self.export.clicked.connect(self.exportuj_hotove)
        self.restart = QPushButton(tr("⟲ Restartovat dávku"))
        self.restart.setToolTip(tr("Všechny kazety vrátit do fronty a zpracovat celou dávku znovu"))
        self.restart.clicked.connect(self.restartuj)
        uloz_d = QPushButton(tr("Uložit dávku…"))
        uloz_d.setToolTip(tr("Fronta, stavy, výsledky i pravidla dávky do souboru {0}").format(PRIPONA_DAVKY))
        uloz_d.clicked.connect(lambda: self.uloz_davku())
        nacti_d = QPushButton(tr("Načíst dávku…"))
        nacti_d.clicked.connect(lambda: self.nacti_davku())
        lista = QHBoxLayout()
        for b in (pridat, slozka, self.start, self.pauza, self.export, self.restart):
            lista.addWidget(b)
        lista.addStretch(1)
        for b in (uloz_d, nacti_d):
            lista.addWidget(b)

        # pravidla
        pr = QGroupBox(tr("Pravidla dávky"))
        lp = QVBoxLayout(pr)
        r = QHBoxLayout()
        r.addWidget(QLabel(tr("Výstup (archiv):")))
        self.vystup = QLineEdit(self.nastaveni.value("davky/vystup", str(Path.home() / "SAKRA-archiv")))
        self.vystup.editingFinished.connect(lambda: self.nastaveni.setValue("davky/vystup", self.vystup.text()))
        r.addWidget(self.vystup, 1)
        b = QPushButton("…")
        b.clicked.connect(lambda: self._vyber_slozku(self.vystup, "davky/vystup"))
        r.addWidget(b)
        lp.addLayout(r)
        rp = QHBoxLayout()
        rp.addWidget(QLabel(tr("Platforma kazet:")))
        self.volba_platformy = combo_platformy()
        self.volba_platformy.setCurrentIndex(max(0, self.volba_platformy.findData(
            self.nastaveni.value("davky/platforma", ""))))
        self.volba_platformy.currentIndexChanged.connect(
            lambda _: self.nastaveni.setValue("davky/platforma", self.volba_platformy.currentData() or ""))
        rp.addWidget(self.volba_platformy, 1)
        lp.addLayout(rp)
        self.ekvalizace = QCheckBox(tr("Doporučená ekvalizace (ořez nepotřebných frekvencí, brum sítě)"))
        self.ekvalizace.setChecked(self.nastaveni.value("davky/ekvalizace", False, bool))
        self.ekvalizace.toggled.connect(lambda v: self.nastaveni.setValue("davky/ekvalizace", v))
        lp.addWidget(self.ekvalizace)
        self.auto_export = QCheckBox(tr("Kazety bez chyb rovnou exportovat do archivu"))
        self.auto_export.setChecked(self.nastaveni.value("davky/auto", True, bool))
        self.zdroj = QCheckBox(tr("Přiložit původní nahrávky"))
        self.zdroj.setChecked(True)
        self.cisty = QCheckBox(tr("Clean WAV programů (čistý signál)"))
        self.cisty.setToolTip(tr(TIP_CISTY))
        self.snimky = QCheckBox(tr("Snímky z emulátoru (ZX Spectrum)"))
        self.snimky.setChecked(True)
        for c in (self.auto_export, self.zdroj, self.cisty, self.snimky):
            lp.addWidget(c)
        r2 = QHBoxLayout()
        self.sledovat = QCheckBox(tr("Sledovat složku:"))
        self.sledovat.toggled.connect(self._sledovani)
        self.sledovana = QLineEdit(self.nastaveni.value("davky/sledovana", ""))
        b2 = QPushButton("…")
        b2.clicked.connect(lambda: self._vyber_slozku(self.sledovana, "davky/sledovana"))
        r2.addWidget(self.sledovat)
        r2.addWidget(self.sledovana, 1)
        r2.addWidget(b2)
        lp.addLayout(r2)
        pozn = QLabel(tr("<span style='color:gray'>Nové nahrávky ve sledované složce se zařadí samy, jakmile se "
                         "dopíšou.</span>"))
        pozn.setWordWrap(True)
        lp.addWidget(pozn)
        lp.addStretch(1)
        self.casovac = QTimer(self)
        self.casovac.setInterval(5000)
        self.casovac.timeout.connect(self._zkontroluj_slozku)

        # filtry a tabulka
        self.filtry = QHBoxLayout()
        self.skupina = QButtonGroup(self)
        self.tlacitka_filtru = {}
        for klic, text in (("vse", tr("▤ Všechny")), ("fronta", STAVY["fronta"][0]), ("bezi", STAVY["bezi"][0]),
                           ("kontrola", STAVY["kontrola"][0]), ("chyba", STAVY["chyba"][0]),
                           ("hotovo", STAVY["hotovo"][0])):
            t = QPushButton(text)
            t.setCheckable(True)
            t.setChecked(klic == "vse")
            t.clicked.connect(lambda _=False, k=klic: self._nastav_filtr(k))
            self.skupina.addButton(t)
            self.tlacitka_filtru[klic] = (t, text)
            self.filtry.addWidget(t)
        self.filtry.addStretch(1)
        self.tabulka = QTableWidget(0, 7)
        self.tabulka.setHorizontalHeaderLabels(
            [tr("Inv. číslo"), tr("Nahrávky"), tr("Délka"), tr("Platformy"), tr("Souborů"), tr("Chyby"), tr("Stav")]
        )
        self.tabulka.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tabulka.verticalHeader().hide()
        self.tabulka.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabulka.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tabulka.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabulka.itemSelectionChanged.connect(self._ukaz_detail)
        self.tabulka.doubleClicked.connect(lambda _: self._otevri())
        self.tabulka.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabulka.customContextMenuRequested.connect(self._nabidka)
        smaz = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.tabulka)
        smaz.setContext(Qt.ShortcutContext.WidgetShortcut)
        smaz.activated.connect(lambda: self.odeber(self._vybrane()))
        self.souhrn = QLabel()

        # detail vybrané kazety
        self.detail = QTextBrowser()
        self.otevrit = QPushButton(tr("Otevřít na pracovním stole"))
        self.otevrit.clicked.connect(self._otevri)
        self.schvalit = QPushButton(tr("Schválit"))
        self.schvalit.setToolTip(tr("Kazetu ke kontrole označí jako hotovou (export pak přes „Exportovat schválené“)"))
        self.schvalit.clicked.connect(self._schval)
        self.znovu = QPushButton(tr("Zpracovat znovu"))
        self.znovu.clicked.connect(self._znovu)
        self.export_vybranych = QPushButton(tr("Exportovat vybrané"))
        self.export_vybranych.setToolTip(tr("Vybrané hotové kazety exportovat do archivu (i znovu)"))
        self.export_vybranych.clicked.connect(lambda: self.exportuj(self._vybrane()))
        self.odebrat = QPushButton(tr("Odebrat z dávky"))
        self.odebrat.setToolTip(tr("Vybrané kazety odebrat ze seznamu (Delete); soubory zůstanou"))
        self.odebrat.clicked.connect(lambda: self.odeber(self._vybrane()))
        pravy = QWidget()
        lpr = QVBoxLayout(pravy)
        lpr.setContentsMargins(0, 0, 0, 0)
        lpr.addWidget(self.detail, 1)
        for b in (self.otevrit, self.schvalit, self.znovu, self.export_vybranych, self.odebrat):
            lpr.addWidget(b)
        lpr.addWidget(pr)

        levy = QWidget()
        ll = QVBoxLayout(levy)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addLayout(lista)
        ll.addWidget(self.souhrn)
        ll.addLayout(self.filtry)
        ll.addWidget(self.tabulka, 1)
        from .karta import posuvne
        sp = QSplitter(Qt.Orientation.Horizontal)
        sp.addWidget(levy)
        prava_oblast = posuvne(pravy)
        prava_oblast.setMinimumWidth(220)
        sp.addWidget(prava_oblast)
        sp.setSizes([840, 480])
        lay = QVBoxLayout(self)
        lay.addWidget(sp)
        self.obnov()

    # ------------------------------------------------------------ fronta
    def pridej(self, cesty: list[Path]) -> None:
        zname = {str(c) for p in self.polozky for c in p.nahravky.values()}
        nove = seskup([c for c in cesty if str(c) not in zname])
        self.polozky += nove
        self.obnov()

    def _pridej_soubory(self):
        cesty, _ = QFileDialog.getOpenFileNames(self, tr("Nahrávky do dávky"), self.okno._slozka(),
                                                tr("Nahrávky (*.wav *.flac *.aif *.aiff *.ogg)"))
        if cesty:
            self.okno._pamatuj(cesty[0])
            self.pridej([Path(c) for c in cesty])

    def _pridej_slozku(self):
        d = QFileDialog.getExistingDirectory(self, tr("Složka s nahrávkami"), self.okno._slozka())
        if d:
            self.pridej([p for p in sorted(Path(d).rglob("*")) if p.suffix.lower() in PRIPONY])

    def _vyber_slozku(self, pole: QLineEdit, klic: str):
        d = QFileDialog.getExistingDirectory(self, tr("Složka"), pole.text())
        if d:
            pole.setText(d)
            nastaveni.zapamatuj_slozku(klic, d)

    def _sledovani(self, zapnuto: bool):
        nastaveni.zapamatuj_slozku("davky/sledovana", self.sledovana.text())
        (self.casovac.start if zapnuto else self.casovac.stop)()
        if zapnuto:
            self._zkontroluj_slozku()

    def _zkontroluj_slozku(self):
        """Nový soubor se zařadí, až se jeho velikost mezi dvěma kontrolami nezmění (dopsaný)."""
        d = Path(self.sledovana.text())
        if not d.is_dir():
            return
        zname = {str(c) for p in self.polozky for c in p.nahravky.values()}
        hotove = []
        for c in d.iterdir():
            if c.suffix.lower() not in PRIPONY or str(c) in zname:
                continue
            vel = c.stat().st_size
            if self._velikosti.get(str(c)) == vel:
                hotove.append(c)
            self._velikosti[str(c)] = vel
        if hotove:
            self.pridej(hotove)
            self.spust()

    def spust(self):
        if self.vlakno and self.vlakno.isRunning():
            return
        Path(self.vystup.text()).mkdir(parents=True, exist_ok=True)
        self.nastaveni.setValue("davky/auto", self.auto_export.isChecked())
        self.vlakno = Zpracovani(self, {"vystup": self.vystup.text(), "auto": self.auto_export.isChecked(),
                                        "platforma": self.volba_platformy.currentData() or "",
                                        "ekvalizace": self.ekvalizace.isChecked(),
                                        "zdroj": self.zdroj.isChecked(), "cisty": self.cisty.isChecked(),
                                        "snimky": self.snimky.isChecked()})
        self.vlakno.zmena.connect(self._zmena_polozky)
        self.vlakno.finished.connect(self.obnov)
        self.vlakno.start()
        self.obnov()

    def pozastav(self):
        if self.vlakno:
            self.vlakno.zastavit = True

    def bezi(self) -> bool:
        return bool(self.vlakno and self.vlakno.isRunning())

    def exportuj_hotove(self):
        """Hotové a schválené kazety, které ještě nemají balíček (export ve vlákně okna)."""
        self.exportuj([p for p in self.polozky if p.stav == "hotovo" and p.balicek is None and p.projekt])

    def exportuj(self, polozky: list[Polozka]):
        """Export hotových kazet ze seznamu (u vybraných i znovu, když už balíček mají)."""
        cekaji = [p for p in polozky if p.stav == "hotovo" and p.projekt]
        if not cekaji:
            return

        def prace(pr):
            from ..projekt import otevri
            for i, p in enumerate(cekaji):
                pr(i / len(cekaji), tr("Export {0}").format(p.inv))
                k = otevri(p.projekt)
                p.balicek = exportuj(k, Path(self.vystup.text()), None, kopirovat_zdroj=self.zdroj.isChecked(),
                                     cisty_wav=self.cisty.isChecked(), snimky=self.snimky.isChecked())
            return len(cekaji)
        self.okno._spust(tr("Export schválených kazet…"), prace,
                         lambda n: (self.okno._zapis(tr("Exportováno kazet: {0}").format(n)), self.obnov()))

    # ------------------------------------------------------------ zobrazení
    def _zmena_polozky(self, p: Polozka):
        if not any(x is p for x in self.polozky):        # mezitím odebraná
            return
        i = next(k for k, x in enumerate(self.polozky) if x is p)
        self._radek(i)
        self._souhrn()
        if self._vybrana() is p:
            self._ukaz_detail()

    def _viditelne(self) -> list[int]:
        return [i for i, p in enumerate(self.polozky) if self.filtr == "vse" or p.stav == self.filtr]

    def _nastav_filtr(self, k: str):
        self.filtr = k
        self.obnov()

    def obnov(self):
        vid = self._viditelne()
        self.tabulka.setRowCount(len(vid))
        for r, _ in enumerate(vid):
            self._radek(vid[r], r)
        self._souhrn()
        bezi = self.bezi()
        self.start.setEnabled(not bezi and any(p.stav == "fronta" for p in self.polozky))
        self.pauza.setEnabled(bezi)
        self.restart.setEnabled(not bezi and any(p.stav != "fronta" for p in self.polozky))
        self._ukaz_detail()

    def _radek(self, i: int, r: int | None = None):
        if r is None:
            vid = self._viditelne()
            if i not in vid:
                return
            r = vid.index(i)
        p = self.polozky[i]
        text, barva = STAVY[p.stav]
        if p.stav == "bezi":
            text += f" {p.prubeh * 100:.0f} %"
        hodnoty = [p.inv, ", ".join(c.name for _, c in sorted(p.nahravky.items())), cas_text(p.delka),
                   ", ".join(p.platformy) or "–", str(p.souboru) if p.stav not in ("fronta", "bezi") else "–",
                   str(p.chyb) if p.stav not in ("fronta", "bezi") else "–", text]
        for c, h in enumerate(hodnoty):
            it = QTableWidgetItem(h)
            if c == 6:
                it.setForeground(QColor(barva))
            if c == 3 and p.platformy:            # ikona první platformy, všechny v popisku
                it.setIcon(ikony.ikona(p.platformy[0]))
                it.setToolTip(", ".join(p.platformy))
            self.tabulka.setItem(r, c, it)

    def _souhrn(self):
        pocty = {k: sum(1 for p in self.polozky if p.stav == k) for k in STAVY}
        for k, (t, text) in self.tlacitka_filtru.items():
            t.setText(f"{text}  {len(self.polozky) if k == 'vse' else pocty.get(k, 0)}")
        souboru = sum(p.souboru for p in self.polozky)
        self.souhrn.setText(
            tr("{0} v dávce · {1} hotovo · {2} ke kontrole · {3}").format(
                pocet(len(self.polozky), 'kazeta', 'kazety', 'kazet'),
                pocty['hotovo'],
                pocty['kontrola'],
                pocet(souboru, 'dekódovaný soubor', 'dekódované soubory', 'dekódovaných souborů'),
            )
        )

    def _vybrana(self) -> Polozka | None:
        r = self.tabulka.currentRow()
        vid = self._viditelne()
        return self.polozky[vid[r]] if 0 <= r < len(vid) else None

    def _vybrane(self) -> list[Polozka]:
        vid = self._viditelne()
        radky = sorted({i.row() for i in self.tabulka.selectionModel().selectedRows()})
        return [self.polozky[vid[r]] for r in radky if r < len(vid)]

    def _ukaz_detail(self):
        p = self._vybrana()
        vyb = self._vybrane()
        n = len(vyb)
        self.otevrit.setEnabled(bool(p and p.projekt))
        self.schvalit.setEnabled(any(x.stav == "kontrola" for x in vyb))
        self.znovu.setEnabled(not self.bezi() and any(x.stav in ("kontrola", "chyba", "hotovo") for x in vyb))
        self.export_vybranych.setEnabled(any(x.stav == "hotovo" and x.projekt for x in vyb))
        self.odebrat.setEnabled(any(x.stav != "bezi" for x in vyb))
        for b, text in ((self.schvalit, tr("Schválit")), (self.znovu, tr("Zpracovat znovu")),
                        (self.export_vybranych, tr("Exportovat vybrané")), (self.odebrat, tr("Odebrat z dávky"))):
            b.setText(f"{text} ({n})" if n > 1 else text)
        if n > 1:
            pocty = {k: sum(1 for x in vyb if x.stav == k) for k in STAVY}
            self.detail.setHtml(tr("<h3>Vybráno kazet: {0}</h3><p>").format(n) + "<br>".join(
                f"<span style='color:{STAVY[k][1]}'>{STAVY[k][0]}</span>: {v}" for k, v in pocty.items() if v)
                + "</p>")
            return
        if p is None:
            self.detail.setHtml(tr("<p style='color:gray'>Vyberte kazetu.</p>"))
            return
        e = html.escape
        casti = [
            tr("<h3>{0}</h3><p style='color:gray'>{1} · {2}").format(
                e(p.inv), e(', '.join((c.name for c in p.nahravky.values()))), cas_text(p.delka)
            )
            + (tr(" · metadata z {0}").format(e(p.xlsx.name)) if p.xlsx else "")
            + "</p>"
        ]
        if p.zprava:
            casti.append(tr("<p style='color:#E04848'>{0}</p>").format(e(p.zprava)))
        if p.k_kontrole:
            casti.append(
                tr("<h4>Co potřebuje člověk</h4><ul>") + "".join(f"<li>⚠ {e(x)}</li>" for x in p.k_kontrole) + "</ul>"
            )
        if p.vysledek:
            casti.append(tr("<h4>Výsledek</h4><ul>") + "".join(f"<li>{e(x)}</li>" for x in p.vysledek) + "</ul>")
        if p.balicek:
            casti.append(tr("<p>Balíček: {0}</p>").format(e(str(p.balicek))))
        self.detail.setHtml("".join(casti))

    def _otevri(self):
        p = self._vybrana()
        if p and p.projekt:
            self.okno.prepni_rezim("stul")
            self.okno.otevri_projekt(str(p.projekt))

    def _schval(self):
        self.schval(self._vybrane())

    def schval(self, polozky: list[Polozka]):
        for p in polozky:
            if p.stav == "kontrola":
                p.stav = "hotovo"
        self.obnov()

    def _znovu(self):
        self.znovu_zpracuj(self._vybrane())

    def znovu_zpracuj(self, polozky: list[Polozka]):
        if self.bezi():
            return
        for p in polozky:
            if p.stav in ("kontrola", "chyba", "hotovo"):
                self._do_fronty(p)
        self.obnov()

    @staticmethod
    def _do_fronty(p: Polozka):
        p.stav, p.zprava, p.balicek, p.prubeh = "fronta", "", None, 0.0
        p.platformy, p.souboru, p.chyb, p.k_kontrole, p.vysledek = [], 0, 0, [], []

    def odeber(self, polozky: list[Polozka]):
        """Odebere kazety ze seznamu (ne tu, která se právě zpracovává). Soubory na disku zůstanou."""
        pryc = [p for p in polozky if p.stav != "bezi"]
        if not pryc:
            return
        self.polozky = [p for p in self.polozky if not any(p is x for x in pryc)]
        self.tabulka.clearSelection()
        self.obnov()

    def restartuj(self, zeptat: bool = True):
        """Celou dávku znovu: všechny kazety do fronty (výsledky, projekty a balíčky z minula se přepíšou)."""
        if self.bezi() or not self.polozky:
            return
        if zeptat and QMessageBox.question(
                self, "SAKRA", tr("Vrátit všechny kazety ({0}) do fronty a zpracovat celou dávku znovu?").format(
                    len(self.polozky))) != QMessageBox.StandardButton.Yes:
            return
        for p in self.polozky:
            self._do_fronty(p)
        self.obnov()

    def _nabidka(self, pos):
        idx = self.tabulka.indexAt(pos)
        if not idx.isValid():
            return
        if not self.tabulka.selectionModel().isRowSelected(idx.row(), idx.parent()):
            self.tabulka.selectRow(idx.row())
        vyb = self._vybrane()
        m = QMenu(self)
        n = f" ({len(vyb)})" if len(vyb) > 1 else ""
        a = m.addAction(tr("Otevřít na pracovním stole"), self._otevri)
        a.setEnabled(len(vyb) == 1 and bool(vyb[0].projekt))
        m.addSeparator()
        for text, fce, lze in ((tr("Schválit"), self.schval, any(x.stav == "kontrola" for x in vyb)),
                               (tr("Zpracovat znovu"), self.znovu_zpracuj,
                                not self.bezi() and any(x.stav in ("kontrola", "chyba", "hotovo") for x in vyb)),
                               (tr("Exportovat vybrané"), self.exportuj,
                                any(x.stav == "hotovo" and x.projekt for x in vyb)),
                               (tr("Odebrat z dávky"), self.odeber, any(x.stav != "bezi" for x in vyb))):
            a = m.addAction(text + n, lambda f=fce: f(vyb))
            a.setEnabled(lze)
        m.exec(self.tabulka.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ uložení a načtení dávky
    def _pravidla(self) -> dict:
        return {"vystup": self.vystup.text(), "platforma": self.volba_platformy.currentData() or "",
                "ekvalizace": self.ekvalizace.isChecked(), "auto": self.auto_export.isChecked(),
                "zdroj": self.zdroj.isChecked(), "cisty": self.cisty.isChecked(), "snimky": self.snimky.isChecked()}

    def uloz_davku(self, cesta: Path | None = None) -> Path | None:
        if cesta is None:
            c, _ = QFileDialog.getSaveFileName(self, tr("Uložit dávku"),
                                               str(Path(self.vystup.text()) / f"davka{PRIPONA_DAVKY}"),
                                               tr("Dávka SAKRA (*{0})").format(PRIPONA_DAVKY))
            if not c:
                return None
            cesta = Path(c if c.endswith(PRIPONA_DAVKY) else c + PRIPONA_DAVKY)
        data = {"format": "sakra-davka", "verze": 1, "pravidla": self._pravidla(),
                "polozky": [polozka_do_json(p) for p in self.polozky]}
        Path(cesta).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        self.okno._zapis(tr("Dávka uložena: {0}").format(cesta))
        return Path(cesta)

    def nacti_davku(self, cesta: Path | None = None) -> bool:
        if self.bezi():
            QMessageBox.information(self, "SAKRA", tr("Dávka běží – nejdřív ji pozastavte."))
            return False
        if cesta is None:
            c, _ = QFileDialog.getOpenFileName(self, tr("Načíst dávku"), self.vystup.text(),
                                               tr("Dávka SAKRA (*{0})").format(PRIPONA_DAVKY))
            if not c:
                return False
            cesta = Path(c)
            if self.polozky and QMessageBox.question(
                    self, "SAKRA", tr("Nahradit současný seznam kazet ({0}) načtenou dávkou?").format(
                        len(self.polozky))) != QMessageBox.StandardButton.Yes:
                return False
        try:
            data = json.loads(Path(cesta).read_text(encoding="utf-8"))
            if data.get("format") != "sakra-davka":
                raise ValueError(tr("není to soubor dávky SAKRA"))
            polozky = [polozka_z_json(d) for d in data.get("polozky", [])]
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "SAKRA", tr("Dávku nejde načíst:\n{0}").format(e))
            return False
        pr = data.get("pravidla", {})
        if pr.get("vystup"):
            self.vystup.setText(pr["vystup"])
        i = self.volba_platformy.findData(pr.get("platforma", ""))
        if i >= 0:
            self.volba_platformy.setCurrentIndex(i)
        for klic, cb in (("ekvalizace", self.ekvalizace), ("auto", self.auto_export), ("zdroj", self.zdroj),
                         ("cisty", self.cisty), ("snimky", self.snimky)):
            if klic in pr:
                cb.setChecked(bool(pr[klic]))
        self.polozky = polozky
        self.obnov()
        self.okno._zapis(tr("Načtena dávka {0}: {1}").format(cesta, pocet(len(polozky), "kazeta", "kazety", "kazet")))
        return True
