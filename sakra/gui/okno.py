"""Hlavní okno se třemi režimy: Průvodce (návrh A), Pracovní stůl (B – časová osa, strom, tabulka podle vzoru,
karta kazety, detail) a Dávky (C)."""
from __future__ import annotations

import html
import re
import sys
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QProcess, QSignalBlocker, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QApplication, QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
                               QMenu, QMenuBar, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QStackedWidget, QTableView,
                               QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import NAVOD, __version__
from ..balicek import TIP_CISTY, bezpecne_jmeno, exportuj as exportuj_balicek
from ..jadro.analyza import (VysledekStrany, obnov_navrhy, oznac_usek_vysledku, popis_upravy, prenes_rucni,
                              uplatni_rucni_useky, znovu_dekoduj_blok)
from ..jadro.model import DRUHY_ZVUKU, SMAZANO, Kazeta, Nosna, UpravaSignalu, Zaznam, cas_text
from ..jadro.pulzy import odeber_hranu, vloz_hranu
from ..jadro.texty import pocet
from ..metadata import excel
from ..platformy import bloky_pro_zobrazeni, podle_id
from ..projekt import PRIPONA, analyzuj_strany, cislo_strany, otevri, uloz, vloz_vysledky
from .. import i18n
from .. import nastaveni
from ..i18n import tr, tr_data
from . import ikony, vzhled
from .casova_osa import CasovaOsa
from .davky import Davky
from .detail import Detail
from .karta import KartaKazety, posuvne
from .obsah import SLOUPCE, STAVY, ObsahModel, VolbyDelegat
from .prehravac import Prehravac
from .stul_panely import HistogramDelek, PrehledKazety, PulzyPohled, nadpis_sekce
from .pruvodce import Pruvodce
from .vyber_platformy import DialogPlatformy, combo_platformy
from .zahlavi import DialogNastaveni, Zahlavi

REZIMY = [("pruvodce", tr("Průvodce")), ("stul", tr("Pracovní stůl")), ("davky", tr("Dávky"))]

FILTR_ZVUK = tr("Nahrávky (*.wav *.flac *.aif *.aiff *.ogg);;Všechny soubory (*)")


class Ukol(QThread):
    """Práce na pozadí (analýza, export) s průběhem."""
    prubeh = Signal(float, str)
    hotovo = Signal(object)
    chyba = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.hotovo.emit(self.fn(lambda x, t="": self.prubeh.emit(float(x), tr_data(str(t)))))
        except Exception:  # noqa: BLE001 – chyba se ukáže uživateli
            self.chyba.emit(traceback.format_exc())


def _sekce(nadpis, vpravo, *obsah, natahnout: int = 0) -> QWidget:
    """Sekce Pracovního stolu: řádek s nadpisem (a údajem vpravo), pod ním obsah; poslední prvek se natahuje."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(4)
    r = QHBoxLayout()
    r.addWidget(nadpis)
    r.addStretch(1)
    if vpravo is not None:
        r.addWidget(vpravo)
    lay.addLayout(r)
    for i, o in enumerate(obsah):
        lay.addWidget(o, natahnout if i == len(obsah) - 1 else 0)
    return w


class HlavniOkno(QMainWindow):
    prehravani_skoncilo = Signal()      # dohrálo, nebo bylo zastaveno

    def __init__(self):
        super().__init__()
        self.kazeta = Kazeta()
        self.vysledky: dict[int, VysledekStrany] = {}
        self.cesta_projektu: Path | None = None
        self.ukol: Ukol | None = None
        self.nastaveni = nastaveni.nastaveni()
        # výchozí velikost podle obrazovky (ne víc, než se vejde), pak naposledy použitá
        plocha = self.screen().availableGeometry() if self.screen() else None
        if plocha is not None:
            self.resize(min(1440, int(plocha.width() * 0.92)), min(900, int(plocha.height() * 0.88)))
        else:
            self.resize(1280, 760)

        # časová osa + výběr strany
        self.osa = CasovaOsa()
        self.osa.klik.connect(self._klik_na_ose)
        self.osa.uprava.connect(self._uprava_signalu)
        self.osa.oznaceni.connect(self._oznac_usek)
        self.uprava: dict | None = None
        self._vybrany: tuple | None = None       # (záznam, blok) – co je vybrané v tabulce, stromu nebo na ose
        self.strana = QComboBox()
        self.strana.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.strana.setMinimumContentsLength(14)
        self.strana.currentIndexChanged.connect(self._zobraz_stranu)
        nad_osou = QToolBar()
        nad_osou.addWidget(QLabel(tr(" Strana: ")))
        nad_osou.addWidget(self.strana)
        # kanál a polarita nahrávky (změna = nová analýza strany)
        self.volba_kanalu = QComboBox()
        for text, k in ((tr("Auto"), "auto"), (tr("Levý"), "levy"), (tr("Pravý"), "pravy"),
                        (tr("L+P (součet)"), "soucet")):
            self.volba_kanalu.addItem(text, k)
        self.volba_kanalu.setToolTip(tr("Kanál stereo nahrávky: Auto = ten se silnějším signálem; L+P = součet "
                                        "obou stop srovnaných o posun (sešikmená hlava, lepší odstup od šumu)"))
        # posun P proti L pro součet (µs); prázdné = změřený automaticky
        self.posun_kanalu = QDoubleSpinBox()
        self.posun_kanalu.setRange(-1001, 1000)
        self.posun_kanalu.setSingleStep(5)
        self.posun_kanalu.setDecimals(0)
        self.posun_kanalu.setSuffix(" µs")
        self.posun_kanalu.setSpecialValueText(tr("auto"))
        self.posun_kanalu.setKeyboardTracking(False)
        self.posun_kanalu.setToolTip(tr("Posun pravé stopy proti levé pro součet L+P (kladný: pravá se zpožďuje). "
                                        "„auto“ = změřit z nahrávky. Náhled ukazuje zobrazení „L+P“, "
                                        "analýza proběhne po potvrzení (Enter)."))
        self.posun_kanalu.valueChanged.connect(self._nahled_posunu)
        self.posun_kanalu.editingFinished.connect(self._zmena_volby)
        # co se kreslí na časové ose u sterea (analýzu nemění)
        self.volba_zobrazeni = QComboBox()
        for text, k in ((tr("Vstup analýzy"), "vstup"), (tr("Levá stopa"), "levy"), (tr("Pravá stopa"), "pravy"),
                        (tr("Součet L+P"), "soucet"), (tr("Obě stopy"), "obe")):
            self.volba_zobrazeni.addItem(text, k)
        self.volba_zobrazeni.setToolTip(tr("Co ukázat na časové ose stereo nahrávky – analýzu to nemění"))
        self.volba_zobrazeni.currentIndexChanged.connect(self._zmena_zobrazeni)
        self.volba_polarity = QComboBox()
        for text, k in ((tr("Auto"), "auto"), (tr("Normální"), "normalni"), (tr("Obrácená"), "obracena")):
            self.volba_polarity.addItem(text, k)
        self.volba_polarity.setToolTip(
            tr("Polarita signálu: Auto = při chybách se zkusí i obrácený signál a ponechá se lepší výsledek")
        )
        self.volba_kanalu.activated.connect(lambda _: self._zmena_volby())
        self.volba_polarity.activated.connect(lambda _: self._zmena_volby())
        # pro jaký počítač je kazeta (ruční volba = jen jeho dekodéry, rychlejší); změna = nová analýza stran
        self.volba_platformy = combo_platformy()
        self.volba_platformy.activated.connect(lambda _: self._zmena_platformy())
        for cb in (self.volba_kanalu, self.volba_polarity):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.volba_platformy.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.volba_platformy.setMinimumContentsLength(12)
        nad_osou.addWidget(QLabel(tr("  Zobrazit: ")))
        nad_osou.addWidget(self.volba_zobrazeni)
        nad_osou.addAction(tr("Celá strana"), self.osa.cele)
        akce_prehrat = nad_osou.addAction(tr("▶ Přehrát"), self.prehraj_vyber)
        akce_prehrat.setToolTip(tr("Přehrát vybraný úsek (mezerník)"))
        nad_osou.addAction("■", self.zastav_prehravani).setToolTip(tr("Zastavit přehrávání"))
        nad_osou.addSeparator()
        self.akce_bajty = nad_osou.addAction(tr("Bajty a bity"))
        self.akce_bajty.setCheckable(True)
        self.akce_bajty.setChecked(True)
        self.akce_bajty.setToolTip(tr("Po přiblížení: hranice bajtů a datových bitů; START modře, STOP fialově."))
        self.akce_bajty.toggled.connect(self.osa.nastav_zobrazeni_bajtu)
        self.akce_uprava = nad_osou.addAction(tr("✎ Ruční úprava"))
        self.akce_uprava.setCheckable(True)
        self.akce_uprava.setEnabled(False)
        self.akce_uprava.setToolTip(
            tr(
                "Oprava vadného bloku přidáním nebo odebráním přechodů přes nulu (po přiblížení "
                "na jednotlivé vzorky)"
            )
        )
        self.akce_uprava.toggled.connect(self._prepni_upravu)
        # pruh ruční úpravy: stav kontrolního součtu po každém kliknutí
        self.panel_upravy = QWidget()
        pu = QHBoxLayout(self.panel_upravy)
        pu.setContentsMargins(10, 4, 10, 4)
        self.stav_upravy = QLabel()
        self.stav_upravy.setTextFormat(Qt.TextFormat.RichText)
        self.stav_upravy.setWordWrap(True)
        pu.addWidget(self.stav_upravy, 1)
        vratit = QPushButton(tr("Vrátit úpravy"))
        vratit.clicked.connect(self._vrat_upravy)
        hotovo = QPushButton(tr("Hotovo"))
        hotovo.clicked.connect(lambda: self.akce_uprava.setChecked(False))
        pu.addWidget(vratit)
        pu.addWidget(hotovo)
        self.panel_upravy.hide()
        self.osa.rozsah.connect(self._zmena_pohledu)
        self.osa.mys.connect(self._mys_na_ose)

        # přehled kazety: všechny strany, rámeček = co ukazuje detail strany
        self.prehled = PrehledKazety()
        self.prehled.klik.connect(self._klik_v_prehledu)
        self.legenda = QLabel()
        self.legenda.setTextFormat(Qt.TextFormat.RichText)
        # záhlaví přehledu: pro jaký počítač kazeta je (týká se celé kazety)
        zahlavi_prehledu = QWidget()
        zp = QHBoxLayout(zahlavi_prehledu)
        zp.setContentsMargins(0, 0, 0, 0)
        zp.addWidget(nadpis_sekce(tr("PŘEHLED KAZETY")))
        zp.addSpacing(10)
        zp.addWidget(self.volba_platformy)
        sekce_prehled = _sekce(zahlavi_prehledu, self.legenda, self.prehled)

        # detail strany
        self.nadpis_strany = nadpis_sekce("STRANA")
        self.info_strany = QLabel()
        self.info_strany.setStyleSheet("color:#8C95A6")
        horni = _sekce(self.nadpis_strany, self.info_strany, nad_osou, self.panel_upravy, self.osa, natahnout=4)

        # pulzy a histogram délek
        self.pulzy = PulzyPohled()
        self.nadpis_pulzu = nadpis_sekce(tr("PULZY"))
        self.histogram = HistogramDelek()
        self.nadpis_histogramu = nadpis_sekce(tr("HISTOGRAM DÉLEK"))
        self._kotva_pulzu: float | None = None
        radek_pulzu = QWidget()
        rp = QHBoxLayout(radek_pulzu)
        rp.setContentsMargins(0, 0, 0, 0)
        rp.setSpacing(0)
        rp.addWidget(_sekce(self.nadpis_pulzu, None, self.pulzy, natahnout=2), 3)
        sh = _sekce(self.nadpis_histogramu, None, self.histogram, natahnout=2)
        sh.setMinimumWidth(220)
        sh.setMaximumWidth(340)
        rp.addWidget(sh, 1)

        # dolní záložky
        self.model = ObsahModel(self.kazeta)
        self.tabulka = QTableView()
        self.tabulka.setModel(self.model)
        self.tabulka.setItemDelegate(VolbyDelegat(self.tabulka))
        self.tabulka.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabulka.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)   # Ctrl/Shift = víc řádků
        self.tabulka.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabulka.customContextMenuRequested.connect(self._nabidka_tabulky)
        QShortcut(QKeySequence.StandardKey.Delete, self.tabulka, lambda: self.smaz_vybrane(self._vybrane_v_tabulce()),
                  context=Qt.ShortcutContext.WidgetShortcut)      # jen tabulka, ne editor buňky
        self.tabulka.setAlternatingRowColors(True)
        self.tabulka.verticalHeader().setDefaultSectionSize(22)
        self.tabulka.verticalHeader().hide()
        sirky = {"_strana": 60, "_stav": 110, "cas_od": 70, "cas_do": 70, "_otacky": 72, "typ": 55, "platforma": 190,
                 "nazev": 190, "obsah": 75, "funkcni_orig": 95, "funkcni_edit": 90, "turbo": 100,
                 "nazev_bloku": 120, "typ_bloku": 75}
        for i, (_, pole) in enumerate(SLOUPCE):
            if pole in sirky:
                self.tabulka.setColumnWidth(i, sirky[pole])
        self.tabulka.horizontalHeader().setSectionResizeMode(len(SLOUPCE) - 1, QHeaderView.ResizeMode.Stretch)
        self.tabulka.selectionModel().currentRowChanged.connect(self._vybran_radek)
        self.model.dataChanged.connect(lambda *_: self._zmena())

        self.karta = KartaKazety()
        self.karta.zmeneno.connect(self._zmena_karty)
        self.karta.spravovat_profily.connect(lambda: self.nastaveni_vzhledu("profily"))
        self.detail = Detail()
        self.detail.ulozit.connect(self._uloz_program)
        self.detail.emulovat.connect(self.emuluj)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)

        self.zalozky = QTabWidget()
        self.zalozky.addTab(self.tabulka, tr("Obsah pásky"))
        self.zalozky.addTab(posuvne(self.karta), tr("Kazeta"))
        self.zalozky.addTab(self.log, tr("Protokol"))

        self.detail.blok.connect(lambda z, b: self._vyber_zaznam(z, blok=b))
        self.detail.setMinimumWidth(280)

        stred = QSplitter(Qt.Orientation.Vertical)
        stred.setChildrenCollapsible(False)
        for w in (sekce_prehled, horni, radek_pulzu, self.zalozky):
            stred.addWidget(w)
        stred.setStretchFactor(1, 3)
        stred.setStretchFactor(3, 2)
        stred.setSizes([110, 260, 130, 260])

        stul = QSplitter(Qt.Orientation.Horizontal)
        stul.addWidget(stred)
        stul.addWidget(self.detail)
        stul.setStretchFactor(0, 3)
        stul.setStretchFactor(1, 1)
        stul.setSizes([1000, 360])
        self.stul = stul

        # strom vlevo
        self.strom = QTreeWidget()
        self.strom.setHeaderLabels([tr("Obsah"), tr("Stav")])
        self.strom.setColumnWidth(0, 210)
        self.strom.itemClicked.connect(self._klik_ve_stromu)
        self.strom.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)     # Ctrl/Shift = víc záznamů
        QShortcut(QKeySequence.StandardKey.Delete, self.strom, lambda: self.smaz_vybrane(self._vybrane_ve_stromu()),
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.strom.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.strom.customContextMenuRequested.connect(
            lambda pos: self.nabidka_stromu(self.strom.itemAt(pos)).exec(self.strom.viewport().mapToGlobal(pos)))
        self.nadpis_obsahu = nadpis_sekce(tr("OBSAH KAZETY"))
        self.platformy = QTreeWidget()
        self.platformy.setColumnCount(2)
        self.platformy.setHeaderHidden(True)
        self.platformy.setRootIsDecorated(False)
        self.platformy.setIndentation(0)
        self.platformy.setUniformRowHeights(True)
        self.platformy.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.platformy.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.platformy.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.platformy.setStyleSheet("QTreeWidget { border: 0; background: transparent; }")
        self.platformy.setToolTip(tr("Zaškrtnuté platformy se zobrazují v obsahu kazety a pásky. Filtr nemění analýzu ani export."))
        self.platformy.itemChanged.connect(self._zmena_filtru_platformy)
        levy = QWidget()
        ll = QVBoxLayout(levy)
        ll.setContentsMargins(0, 6, 0, 0)
        ll.setSpacing(4)
        self.nadpis_obsahu.setContentsMargins(10, 0, 10, 0)
        ll.addWidget(self.nadpis_obsahu)
        ll.addWidget(self.strom, 1)
        np_ = nadpis_sekce(tr("PLATFORMY NA PÁSCE"))
        np_.setContentsMargins(10, 6, 10, 0)
        ll.addWidget(np_)
        ll.addWidget(self.platformy)
        dok = QDockWidget(tr("Kazeta"), self)
        self.dok = dok
        dok.setObjectName("strom")
        dok.setTitleBarWidget(QWidget())        # nadpis je v panelu (Obsah kazety)
        dok.setWidget(levy)
        dok.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dok)
        self.resizeDocks([dok], [310], Qt.Orientation.Horizontal)

        # režimy: Průvodce, Pracovní stůl, Dávky
        self.pruvodce = Pruvodce(self)
        self.davky = Davky(self)
        self.stack = QStackedWidget()
        # Průvodce a Dávky v posuvné oblasti – okno jde zmenšit i na malou obrazovku
        self.stranky_rezimu = {"pruvodce": posuvne(self.pruvodce), "stul": self.stul, "davky": posuvne(self.davky)}
        for w in self.stranky_rezimu.values():
            self.stack.addWidget(w)
        self.setCentralWidget(self.stack)

        self.prehravac = Prehravac()
        self._strana_prehravani: int | None = None
        self.casovac_prehravani = QTimer(self)
        self.casovac_prehravani.setInterval(50)
        self.casovac_prehravani.timeout.connect(self._kurzor_prehravani)

        self._akce()
        self.prubeh = QProgressBar()
        self.prubeh.setMaximumWidth(260)
        self.prubeh.setRange(0, 1000)
        self.prubeh.hide()
        self.statusBar().addPermanentWidget(self.prubeh)
        self._nastav_kazetu(self._nova_kazeta())
        self.prepni_rezim(self.nastaveni.value("rezim", "stul"))
        geometrie = self.nastaveni.value("okno/geometrie")
        if geometrie:
            self.restoreGeometry(geometrie)
        self._zapis(tr("SAKRA {0} – připraveno.").format(__version__))

    # ------------------------------------------------------------ nabídky
    def _akce(self):
        # nahoře: (záhlaví), logo, nabídka a přepínač režimů jako segmenty – podle návrhu
        self.menu_lista = QMenuBar()
        self.zahlavi = Zahlavi(self, self.menu_lista, REZIMY, self.prepni_rezim)
        self.setMenuWidget(self.zahlavi)
        skupina = QActionGroup(self)
        self.akce_rezimu = {}
        for klic, text in REZIMY:
            a = QAction(text, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, k=klic: self.prepni_rezim(k))
            skupina.addAction(a)
            self.akce_rezimu[klic] = a
        lista = QToolBar(tr("Hlavní"))
        lista.setObjectName("hlavni")
        lista.setMovable(False)
        lista.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(lista)
        self.lista = lista
        m_soubor = self.menu_lista.addMenu(tr("&Soubor"))
        m_metadata = self.menu_lista.addMenu(tr("&Metadata"))
        m_zobrazit = self.menu_lista.addMenu(tr("&Zobrazit"))
        m_pomoc = self.menu_lista.addMenu(tr("&Nápověda"))

        def akce(text, fn, menu, klavesa=None, do_listy=True):
            a = QAction(text, self)
            a.triggered.connect(fn)
            if klavesa:
                a.setShortcut(QKeySequence(klavesa))
            menu.addAction(a)
            if do_listy:
                lista.addAction(a)
            return a

        akce(tr("Nová kazeta"), self.nova, m_soubor, QKeySequence.StandardKey.New)
        akce(tr("Otevřít nahrávku…"), self.otevri_nahravky, m_soubor, "Ctrl+O")
        akce(tr("Nahrát z magnetofonu…"), self.nahraj_z_magnetofonu, m_soubor, "Ctrl+R", do_listy=False)
        akce(tr("Otevřít projekt…"), self.otevri_projekt, m_soubor, "Ctrl+Shift+O")
        akce(tr("Uložit projekt"), self.uloz_projekt, m_soubor, QKeySequence.StandardKey.Save)
        m_soubor.addSeparator()
        lista.addSeparator()
        export = akce(tr("Archivní balíček…"), self.export_balicku, m_soubor, "Ctrl+E")
        lista.widgetForAction(export).setProperty("primarni", True)
        m_soubor.addSeparator()
        akce(tr("Nastavení…"), self.nastaveni_vzhledu, m_soubor, "Ctrl+,", do_listy=False)
        m_soubor.addSeparator()
        akce(tr("Konec"), self.close, m_soubor, "Ctrl+Q", do_listy=False)
        lista.addSeparator()
        akce(tr("Načíst z Excelu…"), self.nacti_excel, m_metadata)
        akce(tr("Uložit Excel…"), self.uloz_excel, m_metadata)
        lista.addSeparator()                     # jak se čte zobrazená strana (jako v návrhu: v hlavní liště)
        lista.addWidget(QLabel(tr(" Kanál: ")))
        lista.addWidget(self.volba_kanalu)
        self.akce_posunu = lista.addWidget(self.posun_kanalu)
        lista.addWidget(QLabel(tr("  Polarita: ")))
        lista.addWidget(self.volba_polarity)
        self.akce_ekvalizace = QAction(tr("Ekvalizace…"), self)
        self.akce_ekvalizace.setToolTip(tr("Ekvalizace kazety: ořez nepotřebných frekvencí, brum sítě, vlastní křivka "
                                           "(upraví se jen signál pro analýzu)"))
        self.akce_ekvalizace.setCheckable(True)
        self.akce_ekvalizace.triggered.connect(lambda _: self.uprav_ekvalizaci())
        lista.addAction(self.akce_ekvalizace)
        for klic, text in REZIMY:
            m_zobrazit.addAction(self.akce_rezimu[klic])
        m_zobrazit.addSeparator()
        m_zobrazit.addAction(self.akce_bajty)
        prehrat = QAction(tr("Přehrát výběr"), self)
        prehrat.setShortcut(QKeySequence(Qt.Key.Key_Space))
        prehrat.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        prehrat.triggered.connect(self.prehraj_vyber)
        self.osa.addAction(prehrat)
        m_zobrazit.addSeparator()
        m_zobrazit.addAction(prehrat)
        akce(tr("Návod (PDF)"), self.otevri_navod, m_pomoc, QKeySequence.StandardKey.HelpContents, do_listy=False)
        m_pomoc.addSeparator()
        akce(tr("O aplikaci"), self.o_aplikaci, m_pomoc, do_listy=False)

    # ------------------------------------------------------------ stav
    def _zapis(self, text: str) -> None:
        self.log.appendPlainText(text)
        self.statusBar().showMessage(text, 8000)

    def _titulek(self):
        cislo = self.kazeta.inventar.cislo or tr("nová kazeta")
        self.setWindowTitle(
            tr("SAKRA — {0}").format(cislo) + (f" ({self.cesta_projektu.name})" if self.cesta_projektu else "")
        )

    def _nastav_kazetu(self, k: Kazeta) -> None:
        # rozdělaná ruční úprava patří ke staré kazetě/výsledku – ukončit (jinak visí pruh a tlačítko
        # zůstane zamáčknuté, další klik ho vypne a klik do signálu pak jen vybere blok)
        self._ukonci_upravu()
        self._vybrany = None
        self.akce_uprava.setEnabled(False)
        self.kazeta = k
        self._vybrany = None
        self.model.nastav(k)
        self.karta.nastav(k)
        self.detail.nastav(None)
        if hasattr(self, "pruvodce"):
            self.pruvodce.karta.nastav(k)
        self._obnov_strany()
        self._obnov_strom()
        self._titulek()
        self._obnov_platformu()

    def _obnov_platformu(self):
        """Volba platformy kazety v liště (a v průvodci) podle kazety."""
        if hasattr(self, "akce_ekvalizace"):
            self.akce_ekvalizace.setChecked(self.kazeta.ekvalizace.rezim != "vypnuto")
        self.volba_platformy.setCurrentIndex(max(0, self.volba_platformy.findData(self.kazeta.platforma)))
        if hasattr(self, "pruvodce"):
            self.pruvodce.vyber_platformy.nastav(self.kazeta.platforma)

    def nastav_platformu(self, hodnota: str) -> None:
        self.kazeta.platforma = hodnota
        self._obnov_platformu()

    def _zmena_platformy(self):
        nova = self.volba_platformy.currentData() or ""
        if nova == self.kazeta.platforma:
            return
        nahravky = {s.cislo: Path(s.nahravka) for s in self.kazeta.strany if s.nahravka and Path(s.nahravka).exists()}
        if nahravky:
            if self.ukol and self.ukol.isRunning():
                QMessageBox.information(self, "SAKRA", tr("Počkejte, až doběhne předchozí úloha."))
                self._obnov_platformu()
                return
            if QMessageBox.question(self, "SAKRA", tr("Zpracovat znovu všechny strany kazety pro: {0}?").format(
                    self.volba_platformy.currentText())) != QMessageBox.StandardButton.Yes:
                self._obnov_platformu()
                return
        self.nastav_platformu(nova)
        if nahravky:
            self.analyzuj(nahravky)

    def uprav_ekvalizaci(self) -> None:
        """Dialog ekvalizace kazety; změna = nová analýza všech stran."""
        from .ekvalizace import DialogEkvalizace
        from ..jadro import ekvalizace as ekv
        self._obnov_platformu()
        spektrum, rate = None, 48000
        s = next((s for s in self.kazeta.strany if s.cislo == self.strana.currentData() and s.nahravka), None) \
            or next((s for s in self.kazeta.strany if s.nahravka), None)
        if s and Path(s.nahravka).exists():
            try:
                f, db, rate = ekv.spektrum_souboru(s.nahravka, max(0, s.kanal))
                spektrum = (f, db)
            except Exception:  # noqa: BLE001 – graf bez spektra
                spektrum = None
        d = DialogEkvalizace(self.kazeta.ekvalizace, self.kazeta.platforma, spektrum, rate, self)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        nova = d.hodnota()
        stara = self.kazeta.ekvalizace
        self.kazeta.ekvalizace = nova
        self._obnov_platformu()
        if ekv.klic(ekv.ucinna(nova, self.kazeta.platforma)) == ekv.klic(ekv.ucinna(stara, self.kazeta.platforma)):
            return
        nahravky = {s.cislo: Path(s.nahravka) for s in self.kazeta.strany if s.nahravka and Path(s.nahravka).exists()}
        if not nahravky:
            return
        if self.ukol and self.ukol.isRunning():
            QMessageBox.information(self, "SAKRA", tr("Ekvalizace se použije při příští analýze (běží jiná úloha)."))
            return
        self._zapis(tr("Ekvalizace: {0} – nová analýza stran.").format(
            ekv.popis(ekv.ucinna(nova, self.kazeta.platforma)) or tr("vypnuto")))
        self.analyzuj(nahravky)

    def _zmena(self):
        if self.model.skryte_platformy:
            self._obnov_viditelny_obsah()
        else:
            self._obnov_strom()
        self.obnov_oblasti()

    def obnov_oblasti(self):
        """Barvy nerozpoznaných úseků na časové ose a v přehledu podle ručního určení (žádná data = zvuk)."""
        zmena = False
        for s in self.kazeta.strany:
            v = self.vysledky.get(s.cislo)
            if v is None:
                continue
            for z in s.zaznamy:
                if not z.nerozpoznano or z.rucni_usek or z.cas_od is None:
                    continue
                for o in v.oblasti:
                    if o.platforma is None and not o.rucni and abs(o.zacatek - z.cas_od) < 0.05:
                        nazev = "audio" if z.typ == "Audio" else ""
                        if o.nazev != nazev:
                            o.nazev = nazev
                            zmena = True
        if zmena:
            self.prehled.nastav(self.vysledky)
            self._zmena_pohledu(self.osa.od, self.osa.do)
            self.osa.update()

    def _zmena_karty(self):
        self._titulek()
        if hasattr(self, "pruvodce"):
            self.pruvodce.obnov_inv()

    def _obnov_strany(self):
        self.prehled.nastav(self.vysledky)
        akt = self.strana.currentData()
        self.strana.blockSignals(True)
        self.strana.clear()
        for s in self.kazeta.strany:
            self.strana.addItem(f"{s.cislo} – {Path(s.nahravka).name if s.nahravka else 'bez nahrávky'}", s.cislo)
        i = self.strana.findData(akt)
        self.strana.setCurrentIndex(i if i >= 0 else 0)
        self.strana.blockSignals(False)
        self._zobraz_stranu()

    def _zobraz_stranu(self, *_):
        cislo = self.strana.currentData()
        if self.uprava is not None and self.uprava["v"] is not self.vysledky.get(cislo):
            # úprava jiné strany (nebo staré analýzy): uložit / zahodit, nebo zůstat na její straně
            if not self._potvrd_upravu():
                i = self.strana.findData(self.uprava["v"].strana.cislo)
                self.strana.blockSignals(True)
                self.strana.setCurrentIndex(i)
                self.strana.blockSignals(False)
                return
        self._kotva_pulzu = None
        self.osa.nastav(self.vysledky.get(cislo))
        self._obnov_volby()
        pl = {z.soubor.platforma for s in self.kazeta.strany for z in s.zaznamy if z.soubor}
        nazvy = {}
        for p in sorted(pl):
            if podle_id(p):
                nazvy.setdefault(podle_id(p).pocitac, podle_id(p).barva)
        self.legenda.setText("&nbsp;&nbsp;".join(
            f"<span style='color:{b}'>●</span> {n}" for n, b in nazvy.items())
            + tr("&nbsp;&nbsp;<span style='color:#8A93A3'>●</span> nerozpoznáno"))

    # ------------------------------------------------------------ kanál a polarita
    def _obnov_volby(self):
        """Výběry kanálu a polarity podle zobrazené strany; u Auto i to, co se skutečně použilo."""
        cislo = self.strana.currentData()
        s = next((s for s in self.kazeta.strany if s.cislo == cislo), None)
        v = self.vysledky.get(cislo)
        for cb, hodnota, auto in (
                (self.volba_kanalu, s.volba_kanalu if s else "auto",
                 ((tr("levý"), tr("pravý"))[min(1, s.kanal)] if s.kanal >= 0 else tr("L+P")) if s else ""),
                (self.volba_polarity, s.polarita if s else "auto",
                 tr("obrácená") if s and s.signal.get("polarita_obracena") else tr("normální"))):
            cb.blockSignals(True)
            cb.setItemText(0, tr("Auto"))
            cb.setItemData(
                0, tr("Auto – použit: {0}").format(auto) if s and v else tr("Auto"), Qt.ItemDataRole.ToolTipRole
            )
            i = cb.findData(hodnota)
            cb.setCurrentIndex(i if i >= 0 else 0)
            cb.blockSignals(False)
        stereo = bool(v and v.nahravka.kanaly > 1)
        self.volba_kanalu.setEnabled(stereo)
        self.volba_polarity.setEnabled(v is not None)
        self.akce_posunu.setVisible(bool(s and s.volba_kanalu == "soucet" and stereo))
        self.posun_kanalu.blockSignals(True)
        self.posun_kanalu.setValue(s.posun_kanalu if s and s.posun_kanalu is not None
                                   else self.posun_kanalu.minimum())
        self.posun_kanalu.blockSignals(False)
        self.volba_zobrazeni.setEnabled(bool(stereo and v.nahravka.stopy is not None))
        if v is not None and stereo:
            sig = v.strana.signal or {}
            p, k = sig.get("posun_kanalu_us"), sig.get("korelace_kanalu")
            self.volba_zobrazeni.setToolTip(
                tr("Co ukázat na časové ose stereo nahrávky – analýzu to nemění") + "\n"
                + (tr("Změřený posun P proti L: {0:+.0f} µs, shoda stop {1:.0%}").format(p, k or 0)
                   if p is not None else tr("Posun stop nejde změřit (stopy spolu nesouhlasí – jiný obsah, "
                                            "jedna prázdná?)")))
        self.osa.posun_nahled = None
        if v is not None and v.nahravka.kanaly == 1:
            self.volba_kanalu.setItemText(0, tr("Mono"))

    def _zmena_volby(self):
        cislo = self.strana.currentData()
        s = next((s for s in self.kazeta.strany if s.cislo == cislo), None)
        if s is None or not s.nahravka or not Path(s.nahravka).exists():
            self._obnov_volby()
            return
        kanal, polarita = self.volba_kanalu.currentData(), self.volba_polarity.currentData()
        posun = (None if kanal != "soucet" or self.posun_kanalu.value() <= self.posun_kanalu.minimum()
                 else self.posun_kanalu.value())
        if (kanal, polarita, posun) == (s.volba_kanalu, s.polarita, s.posun_kanalu if kanal == "soucet" else None):
            self._obnov_volby()
            return
        if self.uprava is not None and self.uprava["v"].strana is s:
            self._ukonci_upravu()               # uloží se do strany – dotaz níž ji zahrne
        rucni = [z.nazev for z in s.zaznamy if z.soubor and any(b.oprava.startswith("ruční úprava")
                                                                  for b in z.soubor.bloky)]
        if (rucni or s.upravy_signalu) and QMessageBox.question(
                self, "SAKRA", tr("Nová analýza strany zahodí ruční úpravy signálu (") + ", ".join(rucni[:3])
                + tr("). Pokračovat?")) != QMessageBox.StandardButton.Yes:
            self._obnov_volby()
            return
        if not self._potvrd_upravu():
            self._obnov_volby()
            return
        s.upravy_signalu = []                   # jiný kanál/polarita = jiné pulzy, úpravy by neseděly
        s.volba_kanalu, s.polarita, s.posun_kanalu = kanal, polarita, posun
        if kanal == "soucet":
            self._zapis(tr("Strana {0}: součet L+P, posun P {1}.").format(
                cislo, tr("auto") if posun is None else f"{posun:+.0f} µs"))
            v = self.vysledky.get(cislo)
            if v is not None and v.nahravka.posun_us is None:
                self._zapis(tr("Pozor: stopy spolu nesouhlasí (jiný obsah nebo jedna prázdná) – součet čtení "
                               "spíš zhorší."))
        self._zapis(
            tr("Strana {0}: kanál {1}, polarita {2} – nová analýza.").format(
                cislo,
                self.volba_kanalu.currentText().split(' (')[0].lower(),
                self.volba_polarity.currentText().split(' (')[0].lower(),
            )
        )
        self.analyzuj({cislo: Path(s.nahravka)})

    def _nahled_posunu(self, hodnota: float) -> None:
        """Ladění posunu: časová osa hned ukáže součet s novým posunem (analýza až po Enter)."""
        v = self._strana_v()
        if (hodnota == self.posun_kanalu.minimum() + self.posun_kanalu.singleStep() and v is not None
                and v.nahravka.posun_us is not None and self.osa.posun_nahled is None):
            self.posun_kanalu.setValue(round(v.nahravka.posun_us))   # z „auto“ se začne od změřeného
            return
        self.osa.posun_nahled = None if hodnota <= self.posun_kanalu.minimum() else hodnota
        if self.volba_zobrazeni.currentData() != "soucet" and self.volba_zobrazeni.isEnabled():
            self.volba_zobrazeni.setCurrentIndex(self.volba_zobrazeni.findData("soucet"))
        self.osa.update()

    def _zmena_zobrazeni(self, _=None) -> None:
        self.osa.zobrazeni = self.volba_zobrazeni.currentData()
        self.osa.update()

    # ------------------------------------------------------------ přehled, pulzy, histogram
    def _strana_v(self):
        return self.vysledky.get(self.strana.currentData())

    def _chyby_strany(self, v) -> list[float]:
        return [b.konec for s in v.soubory for b in s.bloky if not b.ok] if v else []

    def _zmena_pohledu(self, od: float, do: float):
        v = self._strana_v()
        cislo = self.strana.currentData()
        self.prehled.nastav_vyber(cislo if v else None, od, do)
        self.histogram.nastav(v, od, do)
        z = self._vybrany[0] if self._vybrany else None
        nazev = f" · {z.nazev}" if z is not None and z in (self._zaznamy_strany() or []) else ""
        self.nadpis_strany.setText(
            tr("STRANA {0} · {1} – {2}{3}").format(
                cislo if cislo is not None else '', cas_text(od)[:8], cas_text(do)[:8], html.escape(nazev).upper()
            )
            if v
            else tr("STRANA")
        )
        if v:
            sig = v.strana.signal or {}
            rychl = sig.get("rychlost")
            casti = [tr("zobrazeno {0}").format(cas_text(do - od)[:8])]
            if rychl:
                rt = tr("rychlost {0:+.1f} %").format((rychl - 1) * 100)
                casti.append(rt.replace(".", ",") if i18n.jazyk() == "cs" else rt)
            casti.append(f"{v.nahravka.vzorkovani_popis}, {v.nahravka.format_popis}")
            if v.nahravka.kanaly > 1:
                if v.nahravka.kanal < 0:
                    casti.append(tr("součet L+P (posun {0:+.0f} µs)").format(sig.get("posun_souctu_us") or 0))
                else:
                    casti.append((tr("levý"), tr("pravý"))[min(1, v.nahravka.kanal)] + tr(" kanál"))
            if sig.get("polarita_obracena"):
                casti.append(tr("obrácená polarita"))
            if sig.get("ekvalizace"):
                casti.append(tr("ekvalizace"))
                self.info_strany.setToolTip(tr("Ekvalizace: {0}").format(sig["ekvalizace"]))
            else:
                self.info_strany.setToolTip("")
            self.info_strany.setText(" · ".join(casti))
        else:
            self.info_strany.setText("")
        if self.osa._mys is None:
            self._ukaz_pulzy(self._kotva_pulzu if self._kotva_pulzu is not None and od <= self._kotva_pulzu <= do
                             else (od + do) / 2)

    def _zaznamy_strany(self):
        return next((s.zaznamy for s in self.kazeta.strany if s.cislo == self.strana.currentData()), [])

    def _ukaz_pulzy(self, t: float | None):
        v = self._strana_v()
        self.pulzy.nastav(v, t if v else None, self._chyby_strany(v))
        popis = self.pulzy.text_popisu() if v and t is not None else ""
        cas_pulzu = f"{t:.3f} s" if t is not None else ""
        if i18n.jazyk() == "cs":
            cas_pulzu = cas_pulzu.replace(".", ",")
        self.nadpis_pulzu.setText(tr("PULZY") + f" · {cas_pulzu}" + (
            tr("   <span style='font-weight:normal'>{0}</span>").format(popis) if popis else "") if v and t is not None
            else tr("PULZY"))

    def _mys_na_ose(self, t: float):
        if t != t:                                   # NaN: myš odešla z průběhu
            self._zmena_pohledu(self.osa.od, self.osa.do)
        else:
            self._ukaz_pulzy(t)

    def _klik_v_prehledu(self, strana: int, t: float):
        if strana != self.strana.currentData():
            self.strana.setCurrentIndex(self.strana.findData(strana))
        s = next((s for s in self.kazeta.strany if s.cislo == strana), None)
        z = next((z for z in (s.zaznamy if s else []) if z.cas_od is not None and z.cas_do is not None
                  and z.cas_od <= t <= z.cas_do and z.soubor is not None), None) if s else None
        if z is not None:
            self._vyber_zaznam(z)
        else:
            sirka = min(self.osa.do - self.osa.od, 30.0)
            self.osa.vyber = None
            self.osa._nastav_rozsah(t - sirka / 2, t + sirka / 2)

    def _obnov_platformy(self):
        pocty: dict[str, list[int]] = {}
        for s in self.kazeta.strany:
            for z in s.zaznamy:
                d = pocty.setdefault(ikony.klic_zaznamu(z), [0, 0])
                d[0] += 1
                d[1] += z.stav in ("ok", "opraveno", "neověřeno")
        with QSignalBlocker(self.platformy):
            self.platformy.clear()
            for klic, (celkem, ok) in sorted(pocty.items(), key=lambda x: (
                    x[0] in (ikony.NEROZPOZNANO, ikony.ZADNA), -x[1][0], x[0])):
                nazev = tr("Nerozpoznáno") if klic == ikony.NEROZPOZNANO else tr("Zvuk") if klic == ikony.ZADNA else klic
                pocet_text = tr("{0} · {1} v pořádku").format(celkem, ok) if ok or klic not in (
                    ikony.NEROZPOZNANO, ikony.ZADNA) else str(celkem)
                it = QTreeWidgetItem([nazev, pocet_text])
                it.setData(0, Qt.ItemDataRole.UserRole, klic)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Unchecked if klic in self.model.skryte_platformy else Qt.CheckState.Checked)
                it.setIcon(0, ikony.ikona(klic))
                it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it.setForeground(1, QColor("#8A93A3"))
                self.platformy.addTopLevelItem(it)
        self.platformy.setFixedHeight(min(max(1, len(pocty)), 6) * 24 + 6)

    def _zmena_filtru_platformy(self, it, sloupec):
        if sloupec != 0:
            return
        skryte = set(self.model.skryte_platformy)
        klic = it.data(0, Qt.ItemDataRole.UserRole)
        if it.checkState(0) == Qt.CheckState.Checked:
            skryte.discard(klic)
        else:
            skryte.add(klic)
        self._obnov_viditelny_obsah(skryte, obnov_platformy=False)

    def _obnov_viditelny_obsah(self, skryte=None, obnov_platformy=True):
        vybrany = self._vybrany
        skryte = self.model.skryte_platformy if skryte is None else skryte
        if vybrany and ikony.klic_zaznamu(vybrany[0]) in skryte and self.akce_uprava.isChecked():
            self.akce_uprava.setChecked(False)
        self.model.nastav_filtr(skryte)
        self._obnov_strom(obnov_platformy)
        r = self.model.radek_zaznamu(vybrany[0]) if vybrany else -1
        if r >= 0:
            with QSignalBlocker(self.tabulka.selectionModel()):
                self.tabulka.selectRow(r)
        else:
            self._vybrany = None
            self._kotva_pulzu = None
            self.detail.nastav(None)
            self.akce_uprava.setEnabled(False)
            self.osa.vyber = None
            self.osa.update()

    def _obnov_nadpis_obsahu(self):
        programu = sum(1 for _, z in self.model.radky if z.soubor is not None)
        self.nadpis_obsahu.setText(
            tr("OBSAH KAZETY   <span style='font-weight:normal'>{0}</span>").format(
                pocet(programu, "soubor", "soubory", "souborů"))
        )

    def _obnov_strom(self, obnov_platformy=True):
        if obnov_platformy:
            self._obnov_platformy()
        self._obnov_nadpis_obsahu()
        self.strom.clear()
        for s in self.kazeta.strany:
            zaznamy = [z for z in s.zaznamy if self.model.viditelny(z)]
            if not zaznamy:
                continue
            it = QTreeWidgetItem([tr("Strana {0}").format(s.cislo), pocet(len(zaznamy), "položka", "položky", "položek")])
            it.setData(0, Qt.ItemDataRole.UserRole, ("strana", s.cislo))
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
            self.strom.addTopLevelItem(it)
            for z in zaznamy:
                text, barva = STAVY.get(z.stav, (z.stav, "#8A93A3"))
                pod = QTreeWidgetItem([f"{cas_text(z.cas_od)}  {tr_data(z.nazev)}", text])
                pod.setForeground(1, QColor(barva))
                pod.setIcon(0, ikony.ikona(ikony.klic_zaznamu(z)))
                pod.setData(0, Qt.ItemDataRole.UserRole, ("zaznam", z))
                it.addChild(pod)
                if z.soubor:
                    for b in z.soubor.bloky:
                        bl = QTreeWidgetItem(
                            [
                                f"{b.typ} {'' if b.cislo is None else b.cislo}".strip(),
                                "✓" + (tr(" opraveno") if b.oprava else "") if b.ok else tr("✗ chyba"),
                            ]
                        )
                        bl.setForeground(1, QColor("#2EA866" if b.ok and not b.oprava else
                                                   "#D08A10" if b.ok else "#E04848"))
                        bl.setData(0, Qt.ItemDataRole.UserRole, ("blok", z, b))
                        pod.addChild(bl)
            it.setExpanded(True)

    # ------------------------------------------------------------ výběr
    def _vyber_zaznam(self, z: Zaznam, z_tabulky: bool = False, blok=None):
        if not self.model.viditelny(z):
            return
        self.detail.nastav(z, blok)
        self._vybrany = (z, blok)
        # pulzy: místo chyby (kde se čtení zastavilo), jinak začátek vybraného bloku / programu
        vadne = [b for b in (z.soubor.bloky if z.soubor else []) if not b.ok]
        if blok is not None:
            self._kotva_pulzu = blok.konec if not blok.ok else blok.zacatek + min(0.5, (blok.konec - blok.zacatek) / 2)
        elif vadne:
            self._kotva_pulzu = vadne[0].konec
        else:
            self._kotva_pulzu = None
        if not self.akce_uprava.isChecked():
            self.akce_uprava.setEnabled(bool(not isinstance(blok, Nosna) and z.soubor
                                             and any(not b.ok for b in z.soubor.bloky)))
        strana = next((s.cislo for s in self.kazeta.strany if z in s.zaznamy), None)
        if strana is not None and strana != self.strana.currentData():
            self.strana.setCurrentIndex(self.strana.findData(strana))
        if blok is not None:
            self.osa.ukaz(blok.zacatek, blok.konec)
        elif z.cas_od is not None and z.cas_do is not None:
            self.osa.ukaz(z.cas_od, z.cas_do)
        if not z_tabulky:
            r = self.model.radek_zaznamu(z)
            if r >= 0:
                # Program v tabulce se označí bez opětovného výběru celého
                # programu, který by přepsal právě zvolený blok nebo IBG.
                with QSignalBlocker(self.tabulka.selectionModel()):
                    self.tabulka.selectRow(r)
                self.tabulka.scrollTo(self.model.index(r, 0))

    def _vybran_radek(self, aktualni, _):
        if aktualni.isValid():
            self._vyber_zaznam(self.model.radky[aktualni.row()][1], z_tabulky=True)

    def _klik_ve_stromu(self, it, _):
        d = it.data(0, Qt.ItemDataRole.UserRole)
        if not d:
            return
        if d[0] == "zaznam":
            self._vyber_zaznam(d[1])
        elif d[0] == "blok":
            self._vyber_zaznam(d[1], blok=d[2])
        elif d[0] == "strana":
            self.strana.setCurrentIndex(self.strana.findData(d[1]))
            self.osa.cele()

    def _klik_na_ose(self, t: float):
        s = next((s for s in self.kazeta.strany if s.cislo == self.strana.currentData()), None)
        if not s:
            return
        for z in s.zaznamy:
            if z.soubor:
                for b in bloky_pro_zobrazeni(z.soubor):
                    if isinstance(b, Nosna) and b.zacatek <= t < b.konec:
                        self._vyber_zaznam(z, blok=b)
                        return
        z = next((z for z in s.zaznamy if z.cas_od is not None and z.cas_do is not None
                  and z.cas_od - 0.5 <= t <= z.cas_do + 0.5), None)
        if z:
            self._vyber_zaznam(z)

    def _strana_zaznamu(self, z: Zaznam) -> int | None:
        return next((s.cislo for s in self.kazeta.strany if z in s.zaznamy), None)

    def nabidka_stromu(self, it, vybrane: list[Zaznam] | None = None) -> QMenu:
        """Pravé tlačítko v Obsahu kazety: záznam (nebo víc vybraných) označit jako šum / hudbu / řeč / tón,
        ruční označení zrušit; na straně označit celou stranu (programy zůstanou). `vybrane` = záznamy
        vybrané ve stromu; bez nich se vezmou z výběru stromu."""
        d = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        if d and d[0] == "strana":
            return self._nabidka_strany(d[1])
        if not d or d[0] != "zaznam":
            m = QMenu(self)
            a = m.addAction(tr("Označit lze záznam (nerozpoznaný úsek, zvuk nebo program)"))
            a.setEnabled(False)
            return m
        if vybrane is None:
            vybrane = self._vybrane_ve_stromu()
        return self.nabidka_zaznamu(vybrane if d[1] in vybrane else [d[1]])

    def nabidka_zaznamu(self, zaznamy: list[Zaznam]) -> QMenu:
        """Nabídka označení pro jeden nebo víc záznamů (strom i tabulka Obsah pásky)."""
        m = QMenu(self)
        lze = [(self._strana_zaznamu(z), z) for z in zaznamy]
        lze = [(c, z) for c, z in lze if z.cas_od is not None and z.cas_do is not None and c in self.vysledky]
        if not lze:
            a = m.addAction(tr("Označit jde jen u načtené nahrávky strany"))
            a.setEnabled(False)
            return m
        if len(lze) == 1:
            c, z = lze[0]
            if z.rucni_usek:
                druh = z.nazev.strip("()")
                m.addAction(tr("Zrušit označení „{0}“").format(tr(druh)),
                            lambda: self._oznac_usek(z.cas_od, z.cas_do, "", c))
                return m
            m.addSection(f"{cas_text(z.cas_od)} – {cas_text(z.cas_do)}  {tr_data(z.nazev)}")
            for druh in DRUHY_ZVUKU:
                m.addAction(tr("Označit jako: {0}").format(tr(druh)),
                            lambda d=druh: self._oznac_usek(z.cas_od, z.cas_do, d, c, z.soubor))
            m.addSeparator()
            m.addAction(tr("Smazat úsek (Delete)"), lambda: self._oznac_usek(z.cas_od, z.cas_do, SMAZANO, c, z.soubor))
            return m
        useky = [(c, z.cas_od, z.cas_do, z.soubor) for c, z in lze]
        m.addSection(tr("Vybrané záznamy: {0}").format(len(useky)))
        for druh in DRUHY_ZVUKU:
            m.addAction(tr("Označit vybrané jako: {0}").format(tr(druh)),
                        lambda d=druh: self._oznac_useky(useky, d))
        m.addSeparator()
        m.addAction(tr("Smazat vybrané (Delete)"), lambda: self._oznac_useky(useky, SMAZANO))
        rucni = [(c, z.cas_od, z.cas_do) for c, z in lze if z.rucni_usek]
        if rucni:
            m.addAction(tr("Zrušit označení vybraných ({0})").format(len(rucni)),
                        lambda: self._oznac_useky(rucni, ""))
        return m

    def _nabidka_strany(self, cislo: int) -> QMenu:
        """Celá strana najednou: všechno kromě rozpoznaných programů označit jako šum / hudbu / řeč / tón."""
        m = QMenu(self)
        s = next((s for s in self.kazeta.strany if s.cislo == cislo), None)
        if s is None or cislo not in self.vysledky:
            a = m.addAction(tr("Označit jde jen u načtené nahrávky strany"))
            a.setEnabled(False)
            return m
        konec = max([s.delka] + [z.cas_do for z in s.zaznamy if z.cas_do is not None])
        m.addSection(tr("Strana {0} – celá strana (programy zůstanou)").format(cislo))
        for druh in DRUHY_ZVUKU:
            m.addAction(tr("Označit celou stranu jako: {0}").format(tr(druh)),
                        lambda d=druh: self._oznac_useky([(cislo, 0.0, konec)], d))
        if s.rucni_useky:
            m.addSeparator()
            m.addAction(tr("Zrušit všechna označení strany"),
                        lambda: self._oznac_useky([(cislo, 0.0, konec)], ""))
        return m

    def _vybrane_ve_stromu(self) -> list[Zaznam]:
        return [x.data(0, Qt.ItemDataRole.UserRole)[1] for x in self.strom.selectedItems()
                if (x.data(0, Qt.ItemDataRole.UserRole) or ("",))[0] == "zaznam"]

    def _vybrane_v_tabulce(self) -> list[Zaznam]:
        return [self.model.radky[i.row()][1] for i in self.tabulka.selectionModel().selectedRows()]

    def smaz_vybrane(self, zaznamy: list[Zaznam]):
        """Delete: vybrané úseky smazat (ruční označení „smazáno“ – analýza je vynechá, na ose jde vrátit)."""
        useky = [(self._strana_zaznamu(z), z.cas_od, z.cas_do, z.soubor) for z in zaznamy
                 if z.cas_od is not None and z.cas_do is not None]
        useky = [u for u in useky if u[0] in self.vysledky]
        if useky:
            self._oznac_useky(useky, SMAZANO)

    def _nabidka_tabulky(self, pos):
        idx = self.tabulka.indexAt(pos)
        if not idx.isValid():
            return
        radky = sorted({i.row() for i in self.tabulka.selectionModel().selectedRows()})
        if idx.row() not in radky:
            radky = [idx.row()]
        m = self.nabidka_zaznamu([self.model.radky[r][1] for r in radky])
        m.exec(self.tabulka.viewport().mapToGlobal(pos))

    def _oznac_usek(self, od: float, do: float, druh: str, strana: int | None = None, program=None):
        """Ručně označený úsek (šum, hudba, řeč) z časové osy nebo Obsahu kazety: hned se promítne do obsahu
        a analýza ho příště vynechá; prázdný druh = zrušit označení. Bez `strana` = strana na časové ose."""
        if strana is None:
            if self.osa.v is None:
                return
            strana = self.osa.v.strana.cislo
        self._oznac_useky([(strana, od, do, program)], druh)

    def _oznac_useky(self, useky: list[tuple], druh: str):
        """Označí (nebo zruší) víc úseků najednou – [(strana, od, do[, program])]; `program` = řádek programu
        (označí se právě ten, jiné programy zůstanou). Obsah se přepočítá jednou za stranu."""
        useky = [tuple(u) + (None,) * (4 - len(u)) for u in useky]
        hotove = []
        for cislo in dict.fromkeys(u[0] for u in useky):
            v = self.vysledky.get(cislo)
            if v is None:
                continue
            for c, od, do, program in useky:
                if c == cislo:
                    oznac_usek_vysledku(v, od, do, druh, program)
                    hotove.append((c, od, do))
            uplatni_rucni_useky(v)
        if not hotove:
            return
        self.osa.vyber = None
        self.model.obnov()
        self._obnov_strom()
        self.detail.nastav(None)
        self.prehled.nastav(self.vysledky)
        self._zmena_pohledu(self.osa.od, self.osa.do)
        self.osa.update()
        if hasattr(self, "pruvodce"):
            self.pruvodce.obnov()
        if druh == SMAZANO:
            self._zapis(tr("Smazáno úseků: {0} (analýza je vynechá; na časové ose jde smazání zrušit).").format(
                len(hotove)))
        elif len(hotove) == 1:
            c, od, do = hotove[0]
            if druh:
                self._zapis(tr("Strana {0}: úsek {1} – {2} označen jako {3} (analýza ho vynechá).").format(
                    c, cas_text(od), cas_text(do), tr(druh)))
            else:
                self._zapis(tr("Strana {0}: označení úseku {1} – {2} zrušeno; program v něm najde až nová "
                               "analýza strany.").format(c, cas_text(od), cas_text(do)))
        elif druh:
            self._zapis(tr("Označeno úseků: {0} jako {1} (analýza je vynechá).").format(len(hotove), tr(druh)))
        else:
            self._zapis(tr("Zrušeno označení úseků: {0}; programy v nich najde až nová analýza strany.").format(
                len(hotove)))

    # ------------------------------------------------------------ režimy
    def prepni_rezim(self, klic: str):
        if klic not in self.stranky_rezimu:
            klic = "stul"
        self.stack.setCurrentWidget(self.stranky_rezimu[klic])
        self.akce_rezimu[klic].setChecked(True)
        self.zahlavi.nastav_rezim(klic)
        self.dok.setVisible(klic == "stul")
        self.lista.setVisible(klic == "stul")
        self.nastaveni.setValue("rezim", klic)
        if klic == "pruvodce":
            self.pruvodce.obnov()

    # ------------------------------------------------------------ vzhled
    def nastaveni_vzhledu(self, zalozka: str = ""):
        d = DialogNastaveni(vzhled.Nastaveni.nacti(), self, zalozka if isinstance(zalozka, str) else "")
        prijato = d.exec() == QDialog.DialogCode.Accepted
        if prijato:
            d.uloz()
            n = d.vysledek()
            n.uloz()
            self.pouzij_vzhled(n)
        self.karta.obnov_profily()
        self.pruvodce.karta.obnov_profily()
        if prijato and d.vybrany_jazyk() != i18n.jazyk():
            i18n.uloz(d.vybrany_jazyk())
            self._restart_kvuli_jazyku()
        elif d.restart:
            self._restart(tr("Nové umístění nebo importované nastavení se plně projeví po restartu aplikace. "
                             "Restartovat teď?"))

    def _restart_kvuli_jazyku(self):
        """Texty oken se vytvářejí při startu v nastaveném jazyce – nový jazyk vyžaduje restart."""
        self._restart("Jazyk se změní po restartu aplikace. Restartovat teď?\n\n"
                      "The language changes after restarting the application. Restart now?")

    def _restart(self, otazka: str):
        odp = QMessageBox.question(self, "SAKRA", otazka)
        if odp != QMessageBox.StandardButton.Yes or not self.close():
            return
        args = sys.argv[1:] if getattr(sys, "frozen", False) else ["-m", "sakra"] + sys.argv[1:]
        QProcess.startDetached(sys.executable, args)

    def pouzij_vzhled(self, n: vzhled.Nastaveni | None = None):
        app = QApplication.instance()
        n = vzhled.pouzij(app, n, koren=self)
        bez_ramu = n.styl == "navrh" and n.zahlavi
        self.zahlavi.titulek.setVisible(bez_ramu)
        if bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint) != bez_ramu:
            viditelne = self.isVisible()
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, bez_ramu)
            if viditelne:
                self.show()
        self.zahlavi.nazev.setText(self.windowTitle())
        # barvy, které se kreslí v kódu (tabulka, osa, detail, karty průvodce)
        self.model.obnov()
        self._obnov_strom()
        self.osa.update()
        self.detail.nastav(self.detail.z)
        self.pruvodce.jdi(self.pruvodce.krok)

    # ------------------------------------------------------------ ruční úprava signálu
    def _prepni_upravu(self, zapnout: bool):
        if not zapnout:
            self._ukonci_upravu()
            return
        z, blok = self._vybrany or (None, None)
        s = z.soubor if z else None
        od, do = self.osa.od, self.osa.do
        if s and (blok is None or blok.ok or not self._v_pohledu(blok, od, do)):
            # vadný blok, na který se uživatel právě dívá (přiblížil si poškozené místo), jinak první vadný
            vadne = [b for b in s.bloky if not b.ok]
            v_pohledu = [b for b in vadne if self._v_pohledu(b, od, do)]
            if v_pohledu:
                blok = max(v_pohledu, key=lambda b: min(b.konec, do) - max(b.zacatek, od))
            elif blok is None or blok.ok:
                blok = vadne[0] if vadne else None
        strana = next((st.cislo for st in self.kazeta.strany if z in st.zaznamy), None)
        v = self.vysledky.get(strana)
        if blok is None or v is None:
            self.akce_uprava.setChecked(False)
            QMessageBox.information(self, "SAKRA",
                                    tr("Vyberte program s vadným blokem (nahrávka musí být načtená)."))
            return
        # dřív uložená úprava téhož bloku (projekt) – pokračuje se v ní
        zaklad = next((x for x in v.strana.upravy_signalu
                       if min(x.konec, blok.konec) - max(x.zacatek, blok.zacatek) > 0.5 * (x.konec - x.zacatek)
                       and (x.cislo is None or blok.cislo in (None, x.cislo))), None)
        prace = (UpravaSignalu(zaklad.zacatek, zaklad.konec, zaklad.cislo, list(zaklad.pridane), list(zaklad.odebrane))
                 if zaklad else UpravaSignalu(blok.zacatek, blok.konec, blok.cislo))
        self.uprava = {"z": z, "s": s, "b": blok, "puvodni_blok": blok, "puvodni_pulzy": v.pulzy, "v": v,
                       "zaklad": zaklad, "u": prace}
        self.osa.rezim_upravy = True
        self.osa.pridane = set(prace.pridane)
        if self._v_pohledu(blok, od, do) and do - od < blok.konec - blok.zacatek + 1.0:
            self.osa.vyber = (blok.zacatek, blok.konec)     # přiblížení na poškozené místo zůstává
            self.osa.update()
        else:
            self.osa.ukaz(blok.zacatek, blok.konec)
        self.panel_upravy.show()
        cislo = f" {blok.cislo}" if blok.cislo is not None else ""
        self._stav_upravy(
            tr(
                "Úprava bloku{0}: přibližte kolečkem na jednotlivé vzorky, levé tlačítko přidá přechod "
                "přes nulu, pravé odebere nejbližší."
            ).format(cislo),
            "",
        )

    @staticmethod
    def _v_pohledu(blok, od: float, do: float) -> bool:
        """Střed zobrazeného úseku leží v bloku (uživatel si blok přiblížil)."""
        return blok.zacatek <= (od + do) / 2 <= blok.konec

    def _stav_upravy(self, text: str, barva: str):
        self.stav_upravy.setText(tr("<span style='color:{0}'>{1}</span>").format(barva, text) if barva else text)
        self.statusBar().showMessage(re.sub(r"<[^>]+>", "", text), 6000)

    def _uprava_signalu(self, t: float, odebrat: bool):
        u = self.uprava
        if u is None:
            return
        v = u["v"]
        if self.osa.vzorku_na_pixel() > 2:
            self._stav_upravy(tr("Přibližte víc – kolečkem myši až na jednotlivé vzorky."), "#D08A10")
            return
        p = v.pulzy
        vzorek = int(round(t * p.rate))
        if odebrat:
            if not len(p.hrany):
                return
            i = int(np.argmin(np.abs(p.hrany - vzorek)))
            if abs(int(p.hrany[i]) - vzorek) / max(self.osa.vzorku_na_pixel(), 1e-9) > 8:
                self._stav_upravy(tr("V místě kliknutí není přechod (pravé tlačítko odebírá nejbližší přechod)."),
                                  "#D08A10")
                return
            hr = int(p.hrany[i])
            v.pulzy = odeber_hranu(p, i)
            self.osa.pridane.discard(hr)
            if hr in u["u"].pridane:            # odebrán přidaný přechod – jako by nebyl
                u["u"].pridane.remove(hr)
            else:
                u["u"].odebrane.append(hr)
        else:
            x = vzorek                          # přesně tam, kam uživatel klikl (bez přichycení)
            if x in set(p.hrany[max(0, np.searchsorted(p.hrany, x) - 1):np.searchsorted(p.hrany, x) + 1].tolist()):
                return
            v.pulzy = vloz_hranu(p, x)
            if x in u["u"].odebrane:            # vrácen odebraný původní přechod
                u["u"].odebrane.remove(x)
            else:
                u["u"].pridane.append(x)
                self.osa.pridane.add(x)
        self._zkontroluj_blok()

    def _zkontroluj_blok(self):
        """Po každé úpravě znovu dekóduje blok a ukáže, jestli už sedí kontrolní součet."""
        u = self.uprava
        s, z = u["s"], u["z"]
        nb = znovu_dekoduj_blok(u["v"], s, u["puvodni_blok"])
        zmeny = tr("přidáno {0}, odebráno {1} přechodů").format(len(u["u"].pridane), len(u["u"].odebrane))
        if nb is None:
            self._stav_upravy(tr("✗ Blok se z upraveného signálu nepodařilo přečíst ({0}).").format(zmeny),
                              "#E04848")
        else:
            if u["u"].pridane or u["u"].odebrane:
                nb.oprava = popis_upravy(u["u"], nb.ok)     # data česky; i neúplná úprava je vidět
            self._nahrad_blok(nb)
            cislo = f" {nb.cislo}" if nb.cislo is not None else ""
            if nb.ok:
                self._stav_upravy(tr("<b>✓ Kontrolní součet bloku{0} sedí</b> – blok opraven ({1}).")
                                  .format(cislo, zmeny), "#2EA866")
            else:
                nezname = len(nb.chybne_bajty)
                self._stav_upravy(
                    tr("<b>✗ Součet bloku{0} nesedí</b> · chybných nebo neznámých bajtů: {1} · {2}").format(
                        cislo, nezname, zmeny
                    ),
                    "#E04848",
                )
        self.osa.update()
        self._zmena_pohledu(self.osa.od, self.osa.do)      # pulzy a histogram z upraveného signálu

    def _nahrad_blok(self, nb):
        u = self.uprava
        s, z = u["s"], u["z"]
        i = next((k for k, b in enumerate(s.bloky) if b is u["b"]), None)
        if i is None:
            return
        s.bloky[i] = nb
        u["b"] = nb
        pl = podle_id(s.platforma)
        if pl is not None and hasattr(pl, "dokonci"):
            pl.dokonci(s)
        obnov_navrhy(z)
        r = self.model.radek_zaznamu(z)
        if r >= 0:
            self.model.dataChanged.emit(self.model.index(r, 0), self.model.index(r, len(SLOUPCE) - 1))
        self.detail.nastav(z)

    def _vrat_upravy(self):
        u = self.uprava
        if u is None:
            return
        u["v"].pulzy = u["puvodni_pulzy"]
        self._nahrad_blok(u["puvodni_blok"])
        z = u["zaklad"]
        u["u"] = (UpravaSignalu(z.zacatek, z.konec, z.cislo, list(z.pridane), list(z.odebrane)) if z
                  else UpravaSignalu(u["puvodni_blok"].zacatek, u["puvodni_blok"].konec, u["puvodni_blok"].cislo))
        self.osa.pridane = set(u["u"].pridane)
        self.osa.update()
        self._stav_upravy(tr("Úpravy vráceny – blok je ve stavu před touto úpravou."), "")
        self._zmena_pohledu(self.osa.od, self.osa.do)

    def _uprava_zmenena(self) -> bool:
        """Rozdělaná úprava se liší od uloženého stavu (projektu)."""
        u = self.uprava
        if u is None:
            return False
        z = u["zaklad"]
        return (sorted(u["u"].pridane), sorted(u["u"].odebrane)) != \
            ((sorted(z.pridane), sorted(z.odebrane)) if z else ([], []))

    def _dotaz_upravy(self) -> str:
        """'ulozit' / 'zahodit' / 'zrusit' – rozdělaná ruční úprava před odchodem z kazety nebo strany."""
        u = self.uprava
        b = u["b"]
        cislo = f" {b.cislo}" if b.cislo is not None else ""
        stav = tr("součet sedí") if b.ok else tr("součet zatím nesedí")
        m = QMessageBox(QMessageBox.Icon.Question, "SAKRA",
                        tr("Rozdělaná ruční úprava bloku{0} programu „{1}“ ({2}, +{3}/−{4} přechodů). "
                           "Uložit ji, nebo zahodit?").format(cislo, u["z"].nazev, stav, len(u["u"].pridane),
                                                             len(u["u"].odebrane)),
                        QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                        | QMessageBox.StandardButton.Cancel, self)
        m.setDefaultButton(QMessageBox.StandardButton.Save)
        odp = m.exec()
        return {QMessageBox.StandardButton.Save: "ulozit",
                QMessageBox.StandardButton.Discard: "zahodit"}.get(QMessageBox.StandardButton(odp), "zrusit")

    def _potvrd_upravu(self) -> bool:
        """Před otevřením jiné kazety, projektu, nahrávek, novou analýzou, přepnutím strany a zavřením:
        rozdělanou ruční úpravu uložit, nebo zahodit. False = uživatel to zrušil (zůstat v úpravě)."""
        if self.uprava is None:
            return True
        if not self._uprava_zmenena():
            self._ukonci_upravu()
            return True
        odp = self._dotaz_upravy()
        if odp == "zrusit":
            return False
        self._ukonci_upravu(ulozit=odp == "ulozit")
        return True

    def _ukonci_upravu(self, ulozit: bool = True):
        """Konec ruční úpravy. `ulozit`: úprava zůstane v datech a v projektu (i když součet ještě nesedí),
        jinak se blok vrátí do stavu před úpravou."""
        u = self.uprava
        if u is not None and not ulozit:
            if self._uprava_zmenena():
                self._vrat_upravy()
                self._zapis(tr("Ruční úprava zahozena – blok je ve stavu před úpravou."))
        elif u is not None:
            strana = u["v"].strana
            if u["zaklad"] is not None and u["zaklad"] in strana.upravy_signalu:
                strana.upravy_signalu.remove(u["zaklad"])
            if u["u"].pridane or u["u"].odebrane:
                strana.upravy_signalu.append(u["u"])
            if self._uprava_zmenena():
                if u["b"].ok:
                    self._zapis(tr("Ruční úprava: {0} – {1}.").format(u['z'].nazev, u['b'].oprava))
                else:
                    self._zapis(tr("Ruční úprava uložena: {0} – součet bloku zatím nesedí (+{1}/−{2} přechodů); "
                                   "v úpravě jde pokračovat i po otevření projektu.").format(
                        u['z'].nazev, len(u["u"].pridane), len(u["u"].odebrane)))
        self.uprava = None
        self.osa.rezim_upravy = False
        self.osa.pridane = set()
        self.panel_upravy.hide()
        if self.akce_uprava.isChecked():
            self.akce_uprava.blockSignals(True)
            self.akce_uprava.setChecked(False)
            self.akce_uprava.blockSignals(False)
        self.osa.update()

    # ------------------------------------------------------------ přehrávání
    def prehraj(self, strana: int, od: float, do: float):
        v = self.vysledky.get(strana)
        if v is None:
            QMessageBox.information(self, "SAKRA", tr("Nahrávka této strany není načtená."))
            return
        if Prehravac.dostupny() is None:
            QMessageBox.information(
                self,
                "SAKRA",
                tr("Pro přehrávání chybí přehrávač (v Linuxu pw-play, paplay nebo aplay "
                   "z balíčku alsa-utils)."),
            )
            return
        if self.prehravac.prehraj(v.nahravka.vzorky, v.nahravka.rate, od, do):
            self._strana_prehravani = strana
            self.casovac_prehravani.start()
            return True
        return False

    def prehraj_vyber(self):
        cislo = self.strana.currentData()
        if cislo is not None:
            self.prehraj(cislo, *self.osa.viditelny_usek())

    def zastav_prehravani(self):
        self.prehravac.stop()
        self.casovac_prehravani.stop()
        self.osa.prehravani = None
        self.osa.update()
        self.prehravani_skoncilo.emit()

    def _kurzor_prehravani(self):
        t = self.prehravac.pozice()
        self.osa.prehravani = t if self._strana_prehravani == self.strana.currentData() else None
        if t is None:
            self.casovac_prehravani.stop()
            self.prehravani_skoncilo.emit()
        self.osa.update()

    # ------------------------------------------------------------ práce na pozadí
    def _spust(self, popis: str, fn, po, prubeh=None):
        if self.ukol and self.ukol.isRunning():
            QMessageBox.information(self, "SAKRA", tr("Počkejte, až doběhne předchozí úloha."))
            return
        self._zapis(popis)
        self.prubeh.setValue(0)
        self.prubeh.show()
        self.ukol = Ukol(fn, self)
        self.ukol.prubeh.connect(lambda x, t: (self.prubeh.setValue(int(x * 1000)),
                                               self.statusBar().showMessage(t)))
        if prubeh is not None:
            self.ukol.prubeh.connect(prubeh)
        self.ukol.hotovo.connect(lambda r: (self.prubeh.hide(), po(r)))
        self.ukol.chyba.connect(self._chyba)
        self.ukol.start()

    def _chyba(self, text: str):
        self.prubeh.hide()
        self._zapis("CHYBA:\n" + text)
        QMessageBox.critical(self, tr("SAKRA – chyba"), text.strip().splitlines()[-1])

    # ------------------------------------------------------------ soubory
    def nova(self):
        """Zavřít rozdělanou kazetu a začít novou (i uprostřed průvodce; běžící analýza se zahodí)."""
        if not self._potvrd_upravu():
            return False
        self.vysledky = {}
        self.cesta_projektu = None
        self._nastav_kazetu(self._nova_kazeta())
        if hasattr(self, "pruvodce"):
            self.pruvodce.reset()

    def nahraj_z_magnetofonu(self):
        """Strany kazety ze zvukového vstupu do WAV; nahrané se otevřou jako obvykle."""
        from .nahravani import DialogNahravani
        d = DialogNahravani(self.kazeta.inventar.cislo, self._slozka(), self)
        if d.exec() == QDialog.DialogCode.Accepted and d.hotove:
            self._pamatuj(str(d.hotove[0]))
            self.otevri_nahravky([str(c) for c in d.hotove], zeptat=True)

    def otevri_nahravky(self, cesty=None, zeptat: bool | None = None):
        """`zeptat`: u nové kazety se zeptat na platformu (výchozí: jen při výběru souborů v dialogu)."""
        if zeptat is None:
            zeptat = not cesty
        if not self._potvrd_upravu():
            return
        if not cesty:
            cesty, _ = QFileDialog.getOpenFileNames(self, tr("Nahrávky stran kazety"), self._slozka(), FILTR_ZVUK)
        if not cesty:
            return
        self._pamatuj(cesty[0])
        if hasattr(self, "pruvodce") and self.pruvodce.v_popredi():
            # v průvodci: nová kazeta s vybranými nahrávkami, dál se pokračuje kroky průvodce
            self.nova()
            self.pruvodce.pridej_soubory([Path(c) for c in cesty])
            return
        obsazene = {s.cislo for s in self.kazeta.strany if s.nahravka}
        if zeptat and not obsazene:        # nová kazeta: pro jaký počítač je? (ruční volba = rychlejší zpracování)
            d = DialogPlatformy(self.kazeta.platforma, self)
            if d.exec() != QDialog.DialogCode.Accepted:
                return
            self.nastav_platformu(d.hodnota())
        nahravky: dict[int, Path] = {}
        for c in cesty:
            n = cislo_strany(c, 0)
            if not n:
                n = 1
                while n in obsazene or n in nahravky:
                    n += 1
            nahravky[n] = Path(c)
        self.analyzuj(nahravky)

    def analyzuj(self, nahravky: dict[int, Path], dale=None, prubeh=None):
        kazeta = self.kazeta

        def po(vysledky):
            if self.kazeta is not kazeta:      # mezitím Nová kazeta / jiný projekt – výsledek nepatří sem
                self._zapis(tr("Analýza zavřené kazety doběhla – výsledek se zahazuje."))
                return
            ostatni = {k: v for k, v in self.vysledky.items() if k not in vysledky}
            vloz_vysledky(self.kazeta, vysledky, ostatni)
            self.vysledky.update(vysledky)
            self._nastav_kazetu(self.kazeta)
            for c, v in sorted(vysledky.items()):
                n = len(v.soubory)
                ok = sum(1 for s in v.soubory if s.ok)
                self._zapis(
                    tr("Strana {0}: {1} – programů: {2}, v pořádku: {3}, nerozpoznaných úseků: {4}.").format(
                        c, Path(v.strana.nahravka).name, n, ok, len(v.strana.zaznamy) - n
                    )
                )
            from ..jadro import analyza
            for chyba in analyza.CHYBY_DEKODERU:
                self._zapis(tr("Varování – dekodér selhal (strana se zpracovala bez něj): {0}").format(chyba))
            analyza.CHYBY_DEKODERU.clear()
            if vysledky:
                self.strana.setCurrentIndex(self.strana.findData(min(vysledky)))
            if dale:
                dale()

        volby = {s.cislo: (s.volba_kanalu, s.polarita, s.posun_kanalu) for s in self.kazeta.strany}
        platforma = self.kazeta.platforma
        rucni = {s.cislo: list(s.rucni_useky) for s in self.kazeta.strany}
        ekvalizace = self.kazeta.ekvalizace
        self._spust(tr("Analyzuji ") + ", ".join(p.name for p in nahravky.values()),
                    lambda pr: analyzuj_strany(nahravky, pr, volby, platforma, rucni, ekvalizace), po, prubeh)

    def otevri_projekt(self, cesta=None):
        if not self._potvrd_upravu():
            return
        if not cesta:
            cesta, _ = QFileDialog.getOpenFileName(self, tr("Otevřít projekt"), self._slozka(),
                                                   tr("Projekt SAKRA (*{0})").format(PRIPONA))
        if not cesta:
            return
        self._pamatuj(cesta)
        try:
            k = otevri(Path(cesta))
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "SAKRA", tr("Projekt nejde otevřít:\n{0}").format(e))
            return
        self.vysledky = {}
        self.cesta_projektu = Path(cesta)
        self._nastav_kazetu(k)
        self._zapis(tr("Otevřen projekt {0}").format(cesta))
        nahravky = {s.cislo: Path(s.nahravka) for s in k.strany if s.nahravka and Path(s.nahravka).exists()}
        if hasattr(self, "pruvodce"):
            self.pruvodce.nacti_kazetu(nahravky)
        if nahravky:          # znovu načíst nahrávky kvůli časové ose (ruční údaje zůstanou)
            self.analyzuj(nahravky, dale=self.pruvodce.oznac_analyzovano if hasattr(self, "pruvodce") else None)

    def uloz_projekt(self):
        cesta = self.cesta_projektu
        if cesta is None:
            navrh = str(Path(self._slozka()) / ((self.kazeta.inventar.cislo or "kazeta") + PRIPONA))
            c, _ = QFileDialog.getSaveFileName(
                self, tr("Uložit projekt"), navrh, tr("Projekt SAKRA (*{0})").format(PRIPONA)
            )
            if not c:
                return
            cesta = Path(c if c.endswith(PRIPONA) else c + PRIPONA)
        uloz(self.kazeta, cesta)
        self.cesta_projektu = cesta
        self._titulek()
        self._zapis(tr("Projekt uložen: {0}").format(cesta))

    def nacti_excel(self):
        c, _ = QFileDialog.getOpenFileName(self, tr("Načíst metadata z Excelu"), self._slozka(), tr("Excel (*.xlsx)"))
        if not c:
            return
        stara = {s.cislo: s for s in self.kazeta.strany}
        k = excel.importuj(Path(c), Kazeta())
        # strany s nahrávkou: zachovat výsledky dekódování, převzít ruční údaje z tabulky
        for s in k.strany:
            if s.cislo in stara and stara[s.cislo].nahravka:
                nova = stara[s.cislo]
                prenes_rucni(s, nova)
                k.strany[k.strany.index(s)] = nova
        for c_, s in stara.items():
            if c_ not in {x.cislo for x in k.strany}:
                k.strany.append(s)
        k.strany.sort(key=lambda s: s.cislo)
        if not k.digitalizace.vzorkovani:
            k.digitalizace.vzorkovani = self.kazeta.digitalizace.vzorkovani
            k.digitalizace.format = self.kazeta.digitalizace.format
        self._nastav_kazetu(k)
        self._zapis(tr("Načtena metadata z {0}").format(c))

    def uloz_excel(self):
        navrh = str(Path(self._slozka()) / ((self.kazeta.inventar.cislo or "kazeta") + ".xlsx"))
        c, _ = QFileDialog.getSaveFileName(self, tr("Uložit Excel"), navrh, tr("Excel (*.xlsx)"))
        if c:
            excel.exportuj(self.kazeta, Path(c))
            self._zapis(tr("Excel uložen: {0}").format(c))

    def export_balicku(self, kam: Path | None = None, kopirovat_zdroj: bool = True, cisty_wav: bool = False,
                       dale=None, snimky: bool = True, sbalit_7z: bool = False):
        if not self.kazeta.inventar.cislo:
            QMessageBox.information(self, "SAKRA", tr("Vyplňte nejdřív inventární číslo (záložka Kazeta)."))
            self.zalozky.setCurrentIndex(1)
            return
        if kam is None:
            volby = self._volby_exportu()
            if volby is None:
                return
            kam, kopirovat_zdroj, cisty_wav, snimky = volby

        def po(d):
            self._zapis(tr("Balíček hotov: {0}").format(d))
            self.detail.nastav(self.detail.z)
            if dale:
                dale(d)
        self._spust(tr("Vytvářím archivní balíček…"),
                    lambda pr: exportuj_balicek(self.kazeta, Path(kam), self.vysledky, pr,
                                                kopirovat_zdroj=kopirovat_zdroj, cisty_wav=cisty_wav,
                                                snimky=snimky, sbalit_7z=sbalit_7z), po)

    def _volby_exportu(self):
        d = QDialog(self)
        d.setWindowTitle(tr("Archivní balíček"))
        lay = QVBoxLayout(d)
        r = QHBoxLayout()
        r.addWidget(QLabel(tr("Složka archivu:")))
        kam = QLineEdit(self.nastaveni.value("archiv", self._slozka()))
        kam.setMinimumWidth(380)
        r.addWidget(kam, 1)
        b = QPushButton("Vybrat…")
        b.clicked.connect(lambda: kam.setText(QFileDialog.getExistingDirectory(d, tr("Složka archivu"), kam.text())
                                              or kam.text()))
        r.addWidget(b)
        lay.addLayout(r)
        zdroj = QCheckBox(tr("Přiložit původní nahrávky stran"))
        zdroj.setChecked(True)
        cisty = QCheckBox(tr("Clean WAV programů (čistý signál z přečtených dat, mono 22,05 kHz)"))
        cisty.setToolTip(tr(TIP_CISTY))
        snimky = QCheckBox(tr("Snímky z emulátoru: nahrávací obrazovka a obrazovka po spuštění (ZX Spectrum)"))
        snimky.setChecked(True)
        lay.addWidget(zdroj)
        lay.addWidget(cisty)
        lay.addWidget(snimky)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        if d.exec() != QDialog.DialogCode.Accepted or not kam.text():
            return None
        nastaveni.zapamatuj_slozku("archiv", kam.text())
        return Path(kam.text()), zdroj.isChecked(), cisty.isChecked(), snimky.isChecked()

    def emuluj(self, z: Zaznam):
        """Spustí program v emulátoru na pozadí; náhled pak ukáže nahrávací obrazovku a obrazovku po spuštění."""
        pl = podle_id(z.soubor.platforma) if z.soubor else None
        if pl is None or not hasattr(pl, "snimky"):
            return

        def hotovo(r):
            self._zapis(tr("Emulátor: {0} – {1}.").format(z.nazev, r['zpusob']))
            if self.detail.z is z:
                self.detail.nastav(z)
        self._spust(tr("Spouštím {0} v emulátoru…").format(z.nazev), lambda pr: pl.snimky(z.soubor), hotovo)

    def _uloz_program(self, z: Zaznam):
        kam = QFileDialog.getExistingDirectory(self, tr("Kam uložit {0}").format(z.nazev), self._slozka())
        if not kam or z.soubor is None:
            return
        pl = podle_id(z.soubor.platforma)
        soubory = pl.zapis(z.soubor, Path(kam) / bezpecne_jmeno(z.nazev)) if pl else []
        self._zapis(tr("Uloženo: ") + ", ".join(p.name for p in soubory))

    def o_aplikaci(self):
        from .o_aplikaci import DialogOAplikaci
        DialogOAplikaci(self, self.otevri_navod).exec()

    def otevri_navod(self):
        if not NAVOD.exists():
            QMessageBox.warning(self, tr("Návod"), tr("Návod nebyl nalezen:\n{0}").format(NAVOD))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(NAVOD)))

    # ------------------------------------------------------------ pomocné
    @staticmethod
    def _nova_kazeta() -> Kazeta:
        k = Kazeta()
        nastaveni.pouzij_vychozi_profil(k)          # výchozí profil pracoviště předvyplní digitalizaci
        return k

    def _slozka(self) -> str:
        return self.nastaveni.value("slozka", str(Path.home()))

    def _pamatuj(self, cesta: str):
        nastaveni.zapamatuj_slozku("slozka", Path(cesta).parent)

    def closeEvent(self, e):
        if not self._potvrd_upravu():
            e.ignore()
            return
        self.nastaveni.setValue("okno/geometrie", self.saveGeometry())
        self.prehravac.stop()
        if self.davky.bezi():
            self.davky.pozastav()
            self.davky.vlakno.wait(30000)
        if self.ukol and self.ukol.isRunning():
            self.ukol.wait(10000)
        super().closeEvent(e)
