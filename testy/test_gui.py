"""Kouřový test GUI (bez obrazovky: QT_QPA_PLATFORM=offscreen)."""
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    from sakra.gui.okno import HlavniOkno
    QT = True
except ImportError:          # např. chybí systémové knihovny Qt
    QT = False

from testy.signal import pulzy_tesla, signal_z_pulzu, soubor_tesla, uloz_wav

APP = None


@unittest.skipUnless(QT, "PySide6 není k dispozici")
class Gui(unittest.TestCase):
    def test_nahravka_tabulka_detail(self):
        global APP
        APP = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        uloz_wav(tmp / "HH00001 (1).wav",
                 signal_z_pulzu(pulzy_tesla(soubor_tesla(b"KORAB", b"\xf6\xf6\xf6\x42" + bytes(600)), 44100), 44100),
                 44100)
        o = HlavniOkno()
        o.show()
        o.otevri_nahravky([str(tmp / "HH00001 (1).wav")])
        konec = time.time() + 60
        while o.ukol and o.ukol.isRunning() and time.time() < konec:
            APP.processEvents()
            time.sleep(0.01)
        for _ in range(20):
            APP.processEvents()
        self.assertEqual(o.model.rowCount(), 1)
        self.assertEqual(o.model.radky[0][1].nazev, "KORAB")
        self.assertEqual(o.windowTitle(), "SAKRA — HH00001")
        o.tabulka.selectRow(0)
        APP.processEvents()
        self.assertIn("KORAB", o.detail.text.toPlainText())
        self.assertIsNotNone(o.osa.vyber)
        self.assertFalse(o.grab().isNull())
        o.close()

    def _cekej(self, podminka, limit=90):
        konec = time.time() + limit
        while not podminka() and time.time() < konec:
            APP.processEvents()
            time.sleep(0.01)
        for _ in range(10):
            APP.processEvents()

    def test_pruvodce(self):
        global APP
        APP = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "HH00002 (1).wav"
        uloz_wav(wav, signal_z_pulzu(pulzy_tesla(soubor_tesla(b"RAKETA", b"\xf6\xf6\xf6\x42" + bytes(500)), 44100),
                                     44100), 44100)
        o = HlavniOkno()
        o.show()
        o.prepni_rezim("pruvodce")
        p = o.pruvodce
        self.assertFalse(p.dale.isEnabled())
        p.pridej_soubory([wav])
        self.assertEqual(p.inv.text(), "HH00002")
        p.jdi(1)
        p.jdi(2)                                     # spustí analýzu
        self._cekej(lambda: p._analyzovano is not None)
        self.assertEqual(o.model.rowCount(), 1)
        self.assertTrue(p.dale.isEnabled())
        for k in (3, 4, 5):
            p.jdi(k)
        self.assertEqual(p.krok, 5)
        p.kam.setText(str(tmp / "archiv"))
        p.volba_zdroj.setChecked(False)
        self.assertTrue(p.volba_7z.isChecked())             # výchozí: jeden soubor 7z
        p.volba_7z.setChecked(False)
        p._uloz()
        self._cekej(lambda: p._balicek is not None)
        self.assertTrue((tmp / "archiv" / "HH00002" / "metadata_HH00002.xlsx").exists())
        self.assertTrue((tmp / "archiv" / "HH00002" / "SIDE_1" / "RAKETA" / "RAKETA.csw").exists())
        # znovu jako 7z: jeden soubor se stejnou složkou uvnitř, složka zmizí
        import py7zr
        p._balicek = None
        p.volba_7z.setChecked(True)
        p._uloz()
        self._cekej(lambda: p._balicek is not None)
        self.assertEqual(p._balicek, tmp / "archiv" / "HH00002.7z")
        self.assertEqual(sorted(x.name for x in (tmp / "archiv").iterdir()), ["HH00002.7z"])
        with py7zr.SevenZipFile(p._balicek) as z:
            jmena = z.getnames()
        self.assertIn("HH00002/REPORT/report_HH00002.json", jmena)
        self.assertIn("HH00002/REPORT/SHA1SUMS", jmena)
        self.assertIn("HH00002/SIDE_1/RAKETA/RAKETA.csw", jmena)
        o.close()

    def test_volba_platformy(self):
        """Průvodce: volba počítače kazety se propíše do kazety i do lišty pracovního stolu a změní podpis analýzy;
        jen dekodéry zvoleného počítače – Ondra se při volbě ZX Spectrum nenajde."""
        global APP
        APP = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "HH00005 (1).wav"
        uloz_wav(wav, signal_z_pulzu(pulzy_tesla(soubor_tesla(b"RAKETA", b"\xf6\xf6\xf6\x42" + bytes(500)), 44100),
                                     44100), 44100)
        o = HlavniOkno()
        o.show()
        o.prepni_rezim("pruvodce")
        p = o.pruvodce
        p.pridej_soubory([wav])
        podpis = p._podpis()
        p.vyber_platformy.tlacitka["ZX Spectrum"].click()
        self.assertEqual(o.kazeta.platforma, "ZX Spectrum")
        self.assertEqual(o.volba_platformy.currentData(), "ZX Spectrum")
        self.assertNotEqual(p._podpis(), podpis)
        p.jdi(2)
        self._cekej(lambda: p._analyzovano is not None)
        self.assertFalse([z for s in o.kazeta.strany for z in s.zaznamy if z.soubor is not None])
        p.vyber_platformy.tlacitka["Ondra SPO 186"].click()
        p.jdi(2)
        self._cekej(lambda: p._analyzovano == p._podpis())
        self.assertEqual([z.soubor.platforma for s in o.kazeta.strany for z in s.zaznamy if z.soubor is not None],
                         ["ondra-tesla"])
        o.nova()                                     # nová kazeta = zase automaticky
        self.assertEqual((o.kazeta.platforma, o.volba_platformy.currentData(), p.vyber_platformy.hodnota()),
                         ("", "", ""))
        o.close()

    def test_inventarni_cislo_pri_ulozeni(self):
        """Bez inventárního čísla nejde uložit; doplnit jde v kroku 2 i přímo v posledním kroku, varování pak zmizí
        a číslo je ve všech polích (krok 1, 2, 6 a karta pracovního stolu)."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        global APP
        APP = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "kazeta strana 1.wav"                    # v názvu není inventární číslo
        uloz_wav(wav, signal_z_pulzu(pulzy_tesla(soubor_tesla(b"RAKETA", b"\xf6\xf6\xf6\x42" + bytes(500)), 44100),
                                     44100), 44100)
        o = HlavniOkno()
        o.show()
        o.prepni_rezim("pruvodce")
        p = o.pruvodce
        p.pridej_soubory([wav])
        p.jdi(1)
        p.jdi(2)
        self._cekej(lambda: p._analyzovano == p._podpis())
        for k in (3, 4, 5):
            p.jdi(k)
        self.assertFalse(p.ulozit.isEnabled())
        self.assertIn("inventární číslo", p.vysledek.text())
        # doplnění v kroku 2 a návrat
        p.jdi(1)
        QTest.keyClicks(p.karta.cislo, "HH01234")
        p.jdi(5)
        self.assertTrue(p.ulozit.isEnabled())
        self.assertEqual(p.vysledek.text(), "")
        self.assertEqual({p.inv.text(), p.inv_ulozeni.text(), o.karta.cislo.text(), o.kazeta.inventar.cislo},
                         {"HH01234"})
        # smazání a doplnění přímo v posledním kroku
        p.inv_ulozeni.selectAll()
        QTest.keyClick(p.inv_ulozeni, Qt.Key.Key_Backspace)
        self.assertFalse(p.ulozit.isEnabled())
        QTest.keyClicks(p.inv_ulozeni, "HH05555")
        self.assertTrue(p.ulozit.isEnabled())
        self.assertEqual(p.vysledek.text(), "")
        self.assertEqual((o.kazeta.inventar.cislo, p.karta.cislo.text(), p.inv.text()), ("HH05555",) * 3)
        o.close()

    def test_stul_rozvrzeni(self):
        """Pracovní stůl: přehled kazety, pulzy, histogram délek a mřížka bloků (zelená = bez chyby)."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from sakra.gui.stul_panely import CHYBA, OK, MrizkaBloku
        tmp = Path(tempfile.mkdtemp())
        pulzy = pulzy_tesla(soubor_tesla(b"KORAB", np.random.default_rng(6).integers(0, 256, 700, np.uint8).tobytes()),
                            44100)
        k = len(pulzy) // 2
        uloz_wav(tmp / "HH00078 (1).wav", signal_z_pulzu(pulzy[:k] + [pulzy[k] + pulzy[k + 1]] + pulzy[k + 2:], 44100),
                 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00078 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        self.assertEqual([c for c, _ in o.prehled.strany], [1])
        self.assertEqual(len(o.prehled._obalky[1]), 1)                 # mono: jedna stopa
        o.tabulka.selectRow(0)
        APP.processEvents()
        z = o.model.radky[0][1]
        bloky = z.soubor.bloky
        self.assertEqual(o.detail.mrizka.bloky, bloky)
        self.assertEqual([MrizkaBloku.barva(b) for b in bloky], [OK if b.ok else CHYBA for b in bloky])
        self.assertIn(CHYBA, [MrizkaBloku.barva(b) for b in bloky])
        self.assertEqual(o.prehled.vyber[0], 1)                     # rámeček v přehledu = zobrazený úsek
        self.assertEqual(o.prehled.vyber[1:], (o.osa.od, o.osa.do))
        vadny = next(b for b in bloky if not b.ok)
        self.assertAlmostEqual(o.pulzy.t, vadny.konec)              # pulzy ukazují místo chyby
        self.assertIn(vadny.konec, o.pulzy.chyby)
        self.assertTrue(o.histogram.vrcholy())                      # Tesla: dvě délky půlvln
        o.osa.mys.emit(1.0)
        self.assertEqual(o.pulzy.t, 1.0)
        o.detail.mrizka.vybran.emit(bloky[0])                       # klik na blok v mřížce -> výběr na ose
        self.assertEqual(o.osa.vyber, (bloky[0].zacatek, bloky[0].konec))
        o._klik_v_prehledu(1, 0.2)
        self.assertFalse(o.grab().isNull())
        o.close()

    def test_kanal_polarita(self):
        """Výběr kanálu a polarity nad průběhem strany: změna = nová analýza strany, volba se zapamatuje."""
        global APP
        APP = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        uloz_wav(tmp / "HH00079 (1).wav",
                 signal_z_pulzu(pulzy_tesla(soubor_tesla(b"POL", bytes(300)), 44100), 44100), 44100)
        o = HlavniOkno()
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00079 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        self.assertFalse(o.volba_kanalu.isEnabled())                  # mono
        self.assertEqual(o.volba_kanalu.itemText(0), "Mono")
        self.assertEqual(o.volba_polarity.itemText(0), "Auto")
        self.assertNotIn("obrácená", o.info_strany.text())
        o.volba_polarity.setCurrentIndex(o.volba_polarity.findData("obracena"))
        o._zmena_volby()
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        s = o.kazeta.strany[0]
        self.assertEqual(s.polarita, "obracena")
        self.assertTrue(s.signal["polarita_obracena"])
        self.assertEqual(o.volba_polarity.currentData(), "obracena")
        self.assertIn("obrácená polarita", o.info_strany.text())
        self.assertEqual(o.model.radky[0][1].nazev, "POL")
        o.close()

    def test_zadna_data(self):
        """Nerozpoznaný úsek jde v tabulce i v průvodci označit jako „žádná data“."""
        global APP
        APP = QApplication.instance() or QApplication([])
        from sakra.gui.obsah import SLOUPCE
        from sakra.jadro.model import ZADNA_DATA, Kazeta, Strana, Zaznam
        o = HlavniOkno()
        k = Kazeta()
        s = Strana(1)
        z = Zaznam(cas_od=1.0, cas_do=5.0, typ="Data", platforma="?", nazev="(nerozpoznáno)", nerozpoznano=True)
        s.zaznamy.append(z)
        k.strany.append(s)
        o._nastav_kazetu(k)
        sl = [p for _, p in SLOUPCE].index("platforma")
        o.model.setData(o.model.index(0, sl), ZADNA_DATA)
        self.assertEqual((z.typ, z.stav), ("Audio", "žádná data"))
        self.assertEqual(o.model.data(o.model.index(0, 1)), "♪ žádná data")
        o.pruvodce._rucni_platforma(z, "(neznámá)")
        self.assertEqual((z.typ, z.platforma, z.stav), ("Data", "?", "nerozpoznáno"))
        o.close()

    def test_poslech_prepinac(self):
        """Tlačítko Poslechnout v průvodci během přehrávání zastaví poslech."""
        global APP
        APP = QApplication.instance() or QApplication([])
        o = HlavniOkno()
        p = o.pruvodce
        hraje = []
        o.prehraj = lambda s, a, b: (hraje.append((s, a, b)), o.casovac_prehravani.stop())[0] is None
        o.prehravac.stop = lambda: None
        b1 = p._tlacitko_poslechu(1, 10.0, 100.0)
        b2 = p._tlacitko_poslechu(1, 50.0, 55.0)
        b1.click()
        self.assertEqual(hraje, [(1, 10.0, 30.0)])                  # nejvýš 20 s
        self.assertEqual(b1.text(), p.ZASTAVIT)
        b1.click()                                                  # zastavit
        self.assertEqual(b1.text(), p.POSLECH)
        self.assertEqual(len(hraje), 1)
        b1.click()
        b2.click()                                                  # jiný úsek: první se vrátí
        self.assertEqual((b1.text(), b2.text()), (p.POSLECH, p.ZASTAVIT))
        o.prehravani_skoncilo.emit()                                # dohrálo samo
        self.assertEqual(b2.text(), p.POSLECH)
        o.close()

    def test_davky(self):
        global APP
        APP = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        for jm, strana in (("HH00010", 1), ("HH00010", 2), ("HH00011", 1)):
            uloz_wav(tmp / f"{jm} ({strana}).wav",
                     signal_z_pulzu(pulzy_tesla(soubor_tesla(f"P{strana}{jm[-1]}".encode(), bytes(300)), 44100),
                                    44100), 44100)
        o = HlavniOkno()
        o.show()
        o.prepni_rezim("davky")
        d = o.davky
        d.vystup.setText(str(tmp / "archiv"))
        d.zdroj.setChecked(False)
        d.pridej(sorted(tmp.glob("*.wav")))
        self.assertEqual([(x.inv, sorted(x.nahravky)) for x in d.polozky], [("HH00010", [1, 2]), ("HH00011", [1])])
        d.spust()
        self._cekej(lambda: not d.bezi())
        self.assertEqual([x.stav for x in d.polozky], ["hotovo", "hotovo"])
        self.assertTrue((tmp / "archiv" / "HH00010" / "metadata_HH00010.xlsx").exists())
        self.assertTrue((tmp / "archiv" / "projekty" / "HH00011.sakra").exists())
        o.close()

    def test_davky_hromadne_akce_a_ulozeni(self):
        """Tester: v Dávkách vybrat víc kazet a použít akci na všechny, odebrat kazety, restartovat celou
        dávku, uložit a načíst ji."""
        global APP
        APP = QApplication.instance() or QApplication([])
        from PySide6.QtCore import QItemSelectionModel
        from sakra.gui.davky import Polozka
        tmp = Path(tempfile.mkdtemp())
        o = HlavniOkno()
        o.show()
        o.prepni_rezim("davky")
        d = o.davky
        d.vystup.setText(str(tmp / "archiv"))
        stavy = ["kontrola", "kontrola", "chyba", "hotovo", "kontrola"]
        d.polozky = [Polozka(f"HH0020{i}", {1: tmp / f"HH0020{i} (1).wav"}, stav=s, souboru=2,
                             projekt=tmp / f"HH0020{i}.sakra", vysledek=["x"]) for i, s in enumerate(stavy)]
        d.obnov()

        def vyber(*radky):
            d.tabulka.clearSelection()
            for r in radky:
                d.tabulka.selectionModel().select(d.tabulka.model().index(r, 0), QItemSelectionModel.SelectionFlag.Select
                                                  | QItemSelectionModel.SelectionFlag.Rows)
            APP.processEvents()

        vyber(0, 1, 2)
        self.assertEqual(d.schvalit.text(), "Schválit (3)")
        d.schvalit.click()                                              # kontrola -> hotovo, chyba zůstane
        self.assertEqual([p.stav for p in d.polozky], ["hotovo", "hotovo", "chyba", "hotovo", "kontrola"])
        vyber(2, 3)
        d.znovu.click()
        self.assertEqual([p.stav for p in d.polozky][2:4], ["fronta", "fronta"])
        self.assertEqual((d.polozky[3].vysledek, d.polozky[3].souboru), ([], 0))
        vyber(0, 4)
        d.odebrat.click()
        self.assertEqual([p.inv for p in d.polozky], ["HH00201", "HH00202", "HH00203"])
        vyber(0)
        from PySide6.QtGui import QShortcut
        d.tabulka.findChildren(QShortcut)[0].activated.emit()           # Delete
        self.assertEqual([p.inv for p in d.polozky], ["HH00202", "HH00203"])
        d.cisty.setChecked(True)
        cesta = d.uloz_davku(tmp / "moje.sakra-davka")
        d.restartuj(zeptat=False)
        self.assertEqual([p.stav for p in d.polozky], ["fronta", "fronta"])
        d.polozky = []
        d.cisty.setChecked(False)
        d.vystup.setText("")
        self.assertTrue(d.nacti_davku(cesta))
        self.assertEqual([(p.inv, p.stav, p.nahravky[1].name) for p in d.polozky],
                         [("HH00202", "fronta", "HH00202 (1).wav"), ("HH00203", "fronta", "HH00203 (1).wav")])
        self.assertEqual((d.vystup.text(), d.cisty.isChecked()), (str(tmp / "archiv"), True))
        o.close()

    def test_nahled_zx(self):
        global APP
        APP = QApplication.instance() or QApplication([])
        import struct
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextDocument
        from sakra.gui.detail import Detail
        from sakra.jadro.analyza import analyzuj_stranu
        from sakra.platformy.zx import pulzy_z_bloku
        from testy.test_zx import basic_radek, blok
        tmp = Path(tempfile.mkdtemp())
        prg = basic_radek(10, b"\xef\"\"\xaa")
        obr = bytes(range(256)) * 27
        bl = [blok(0, bytes([0]) + b"HRA       " + struct.pack("<HHH", len(prg), 10, len(prg))), blok(255, prg),
              blok(0, bytes([3]) + b"obr       " + struct.pack("<HHH", 6912, 16384, 32768)), blok(255, obr)]
        uloz_wav(tmp / "zx.wav", signal_z_pulzu(pulzy_z_bloku(bl), 44100), 44100)
        v = analyzuj_stranu(tmp / "zx.wav", 1)
        d = Detail()
        d.nastav(v.strana.zaznamy[0])
        self.assertIn('10 LOAD "" SCREEN$', d.text.toPlainText())
        img = d.text.loadResource(QTextDocument.ResourceType.ImageResource, QUrl("nahled:0"))
        self.assertEqual((img.width(), img.height()), (256, 192))

    def test_vzhled(self):
        global APP
        APP = QApplication.instance() or QApplication([])
        from PySide6.QtCore import Qt
        from sakra.gui import vzhled
        from sakra.gui.zahlavi import DialogNastaveni
        o = HlavniOkno()
        o.show()
        for barvy in ("svetle", "tmave", "system"):
            for styl in ("navrh", "klasicky"):
                for zahlavi in (False, True):
                    n = vzhled.Nastaveni(barvy, styl, zahlavi)
                    o.pouzij_vzhled(n)
                    APP.processEvents()
                    bez_ramu = styl == "navrh" and zahlavi
                    self.assertEqual(bool(o.windowFlags() & Qt.WindowType.FramelessWindowHint), bez_ramu)
                    self.assertEqual(o.zahlavi.titulek.isVisibleTo(o), bez_ramu)
                    if barvy == "tmave":
                        self.assertLess(APP.palette().window().color().lightness(), 80)
                    self.assertFalse(o.grab().isNull())
        d = DialogNastaveni(vzhled.Nastaveni("tmave", "navrh", True))
        self.assertEqual(d.vysledek(), vzhled.Nastaveni("tmave", "navrh", True))
        d.klasicky.setChecked(True)
        self.assertEqual(d.vysledek(), vzhled.Nastaveni("tmave", "klasicky", False))
        vzhled.pouzij(APP, vzhled.Nastaveni("svetle", "navrh", False))
        o.close()

    def test_tmavy_system_az_po_startu(self):
        """Systém hlásí tmavý režim až po zobrazení okna (Windows, Linux s portálem): aplikace se
        přepne sama, bez návštěvy Nastavení."""
        global APP
        APP = QApplication.instance() or QApplication([])
        from unittest import mock
        from sakra.gui import vzhled
        system = {"tmavy": False}
        aktivni = {"ano": True}
        with mock.patch.object(vzhled, "_system_tmave", lambda app: system["tmavy"]), \
                mock.patch.object(vzhled.Nastaveni, "nacti",
                                  classmethod(lambda cls: cls("system" if aktivni["ano"] else "svetle", "navrh"))):
            vzhled.pouzij(APP)
            o = HlavniOkno()
            o.pouzij_vzhled()
            o.show()
            self.assertFalse(vzhled.je_tmave())
            system["tmavy"] = True
            vzhled.hlidej_system(APP, o.pouzij_vzhled)
            for _ in range(20):
                APP.processEvents()
            self.assertTrue(vzhled.je_tmave())
            self.assertLess(APP.palette().window().color().lightness(), 80)
            aktivni["ano"] = False
        vzhled.pouzij(APP, vzhled.Nastaveni("svetle", "navrh", False))
        o.close()

    def test_rucni_uprava(self):
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from sakra.jadro.analyza import analyzuj_stranu
        tmp = Path(tempfile.mkdtemp())
        pulzy = pulzy_tesla(soubor_tesla(b"KORAB", np.random.default_rng(6).integers(0, 256, 700, np.uint8).tobytes()),
                            44100)
        uloz_wav(tmp / "cista.wav", signal_z_pulzu(pulzy, 44100), 44100)
        b3 = next(b for b in analyzuj_stranu(tmp / "cista.wav", 1).soubory[0].bloky if b.cislo == 3)
        konce = np.cumsum([int(n) for n in pulzy])
        k = int(np.searchsorted(konce, (b3.zacatek + 0.6 * (b3.konec - b3.zacatek)) * 44100))
        t_prechodu = konce[k] / 44100
        poskozene = pulzy[:k] + [pulzy[k] + pulzy[k + 1]] + pulzy[k + 2:]      # výpadek: chybí jeden přechod
        uloz_wav(tmp / "HH00077 (1).wav", signal_z_pulzu(poskozene, 44100), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00077 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        z = o.model.radky[0][1]
        self.assertEqual(z.stav, "chyba")
        o.tabulka.selectRow(0)
        APP.processEvents()
        self.assertTrue(o.akce_uprava.isEnabled())
        o.akce_uprava.setChecked(True)
        self.assertIsNotNone(o.uprava)
        o._uprava_signalu(t_prechodu, False)                    # málo přiblíženo -> jen upozornění
        self.assertIn("Přibližte", o.stav_upravy.text())
        o.osa._nastav_rozsah(t_prechodu - 0.003, t_prechodu + 0.003)
        o._uprava_signalu(t_prechodu, False)
        self.assertIn("sedí", o.stav_upravy.text())
        self.assertEqual(z.stav, "opraveno")
        self.assertIn("ruční úprava", o.detail.text.toPlainText())
        o._uprava_signalu(t_prechodu + 0.0005, False)           # přechod navíc -> zase chyba
        self.assertIn("nesedí", o.stav_upravy.text())
        o._uprava_signalu(t_prechodu + 0.0005, True)            # odebrat ho -> zase v pořádku
        self.assertIn("sedí", o.stav_upravy.text())
        o.akce_uprava.setChecked(False)
        self.assertEqual(z.stav, "opraveno")
        self.assertFalse(o.osa.rezim_upravy)
        o.close()


    def test_rucni_uprava_po_prepnuti_kazety(self):
        """Tester: oprava na jedné kazetě (zelený pruh), pak z Dávek otevřít jinou – pruh zmizí, tlačítko
        se odmáčkne a ruční úprava na nové kazetě funguje (klik přidá přechod, nevybere blok)."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from sakra.jadro.analyza import analyzuj_stranu
        from sakra.jadro.model import Kazeta
        from sakra.projekt import uloz, zpracuj
        tmp = Path(tempfile.mkdtemp())
        pulzy = pulzy_tesla(soubor_tesla(b"KORAB", np.random.default_rng(6).integers(0, 256, 700, np.uint8).tobytes()),
                            44100)
        uloz_wav(tmp / "cista.wav", signal_z_pulzu(pulzy, 44100), 44100)
        b3 = next(b for b in analyzuj_stranu(tmp / "cista.wav", 1).soubory[0].bloky if b.cislo == 3)
        konce = np.cumsum([int(n) for n in pulzy])
        k = int(np.searchsorted(konce, (b3.zacatek + 0.6 * (b3.konec - b3.zacatek)) * 44100))
        t_prechodu = konce[k] / 44100
        poskozene = pulzy[:k] + [pulzy[k] + pulzy[k + 1]] + pulzy[k + 2:]
        for inv in ("HH00081", "HH00082"):
            uloz_wav(tmp / f"{inv} (1).wav", signal_z_pulzu(poskozene, 44100), 44100)
        kb = Kazeta()
        zpracuj(kb, {1: tmp / "HH00082 (1).wav"})
        uloz(kb, tmp / "HH00082.sakra")
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")

        def oprav():
            z = o.model.radky[0][1]
            o._vyber_zaznam(z, z_tabulky=True)
            o.akce_uprava.setChecked(True)
            o.osa._nastav_rozsah(t_prechodu - 0.003, t_prechodu + 0.003)
            o._uprava_signalu(t_prechodu, False)
            return z

        o.otevri_nahravky([str(tmp / "HH00081 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        self.assertEqual(oprav().stav, "opraveno")
        self.assertIn("sedí", o.stav_upravy.text())                     # zelený pruh, bez „Hotovo“
        o.prepni_rezim("davky")
        o.prepni_rezim("stul")                                          # Dávky -> otevřít jinou kazetu
        dotazy = []
        o._dotaz_upravy = lambda: dotazy.append(1) or "zrusit"          # rozdělaná úprava: Zrušit
        stara = o.kazeta
        o.otevri_projekt(str(tmp / "HH00082.sakra"))
        self.assertEqual((len(dotazy), o.kazeta is stara), (1, True))   # zůstává v úpravě, nic se neotevřelo
        self.assertIsNotNone(o.uprava)
        o._dotaz_upravy = lambda: dotazy.append(1) or "ulozit"
        o.otevri_projekt(str(tmp / "HH00082.sakra"))
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        self.assertEqual(len(dotazy), 2)
        self.assertEqual(len(stara.strany[0].upravy_signalu), 1)       # úprava zůstala uložená ve staré kazetě
        self.assertIsNone(o.uprava)
        self.assertTrue(o.panel_upravy.isHidden())
        self.assertFalse(o.akce_uprava.isChecked())
        self.assertEqual(o.model.radky[0][1].stav, "chyba")
        z = oprav()                                                     # ruční úprava na nové kazetě
        self.assertIs(o.uprava["v"], o.vysledky[1])
        self.assertIn("sedí", o.stav_upravy.text())
        self.assertEqual(z.stav, "opraveno")
        o.akce_uprava.setChecked(False)
        o.close()

    def test_rucni_uprava_ulozena_bez_opravy(self):
        """Tester: uložit i úpravu, po které součet ještě nesedí. Dva chybějící přechody v bloku: jeden
        doplnit, Hotovo, uložit projekt, otevřít ho znovu (nová analýza) – úprava se uplatní a dá se
        v ní pokračovat; po doplnění druhého je blok opravený a i to přežije nové otevření."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from sakra.jadro.analyza import analyzuj_stranu
        tmp = Path(tempfile.mkdtemp())
        pulzy = pulzy_tesla(soubor_tesla(b"KORAB", np.random.default_rng(6).integers(0, 256, 700, np.uint8).tobytes()),
                            44100)
        uloz_wav(tmp / "cista.wav", signal_z_pulzu(pulzy, 44100), 44100)
        b3 = next(b for b in analyzuj_stranu(tmp / "cista.wav", 1).soubory[0].bloky if b.cislo == 3)
        konce = np.cumsum([int(n) for n in pulzy])
        ks = [int(np.searchsorted(konce, (b3.zacatek + f * (b3.konec - b3.zacatek)) * 44100)) for f in (0.3, 0.7)]
        casy = [konce[k] / 44100 for k in ks]
        poskozene = list(pulzy)
        for k in sorted(ks, reverse=True):                               # dva výpadky (chybí přechod)
            poskozene = poskozene[:k] + [poskozene[k] + poskozene[k + 1]] + poskozene[k + 2:]
        uloz_wav(tmp / "HH00079 (1).wav", signal_z_pulzu(poskozene, 44100), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")

        def doplnit(t):
            z = o.model.radky[0][1]
            o._vyber_zaznam(z, z_tabulky=True)
            o.akce_uprava.setChecked(True)
            o.osa._nastav_rozsah(t - 0.003, t + 0.003)
            o._uprava_signalu(t, False)
            return z

        def znovu_otevrit():
            o.uloz_projekt() if o.cesta_projektu else None
            o.otevri_projekt(str(tmp / "HH00079.sakra"))
            self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))

        o.otevri_nahravky([str(tmp / "HH00079 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        z = doplnit(casy[0])
        self.assertIn("nesedí", o.stav_upravy.text())
        o.akce_uprava.setChecked(False)                                  # Hotovo – součet zatím nesedí
        self.assertEqual(z.stav, "chyba")
        self.assertIn("součet nesedí", z.soubor.bloky[2].oprava)
        o.cesta_projektu = tmp / "HH00079.sakra"
        znovu_otevrit()
        z = o.model.radky[0][1]
        b = z.soubor.bloky[2]                                            # blok 3 (číslo nejde přečíst)
        self.assertEqual((z.stav, b.oprava), ("chyba", "ruční úprava signálu (+1/−0 přechodů, součet nesedí)"))
        z = doplnit(casy[1])                                             # pokračování v uložené úpravě
        self.assertIn("sedí", o.stav_upravy.text())
        self.assertEqual(z.stav, "opraveno")
        o.akce_uprava.setChecked(False)
        znovu_otevrit()
        z = o.model.radky[0][1]
        self.assertEqual(z.stav, "opraveno")
        self.assertIn("+2/−0", z.soubor.bloky[2].oprava)
        o.close()

    def test_rucni_uprava_zachova_priblizeni(self):
        """Uživatel si přiblíží poškozené místo a pak zapne ruční úpravu: pohled zůstane."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from sakra.jadro.analyza import analyzuj_stranu
        tmp = Path(tempfile.mkdtemp())
        pulzy = pulzy_tesla(soubor_tesla(b"KORAB", np.random.default_rng(6).integers(0, 256, 700, np.uint8).tobytes()),
                            44100)
        uloz_wav(tmp / "cista.wav", signal_z_pulzu(pulzy, 44100), 44100)
        b3 = next(b for b in analyzuj_stranu(tmp / "cista.wav", 1).soubory[0].bloky if b.cislo == 3)
        konce = np.cumsum([int(n) for n in pulzy])
        k = int(np.searchsorted(konce, (b3.zacatek + 0.6 * (b3.konec - b3.zacatek)) * 44100))
        t_prechodu = konce[k] / 44100
        poskozene = pulzy[:k] + [pulzy[k] + pulzy[k + 1]] + pulzy[k + 2:]
        uloz_wav(tmp / "HH00078 (1).wav", signal_z_pulzu(poskozene, 44100), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00078 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        o.tabulka.selectRow(0)
        APP.processEvents()
        o.osa._nastav_rozsah(t_prechodu - 0.003, t_prechodu + 0.003)     # přiblížení na poškozené místo
        pohled = (o.osa.od, o.osa.do)
        o.akce_uprava.setChecked(True)
        APP.processEvents()
        self.assertEqual((o.osa.od, o.osa.do), pohled)
        self.assertLessEqual(o.uprava["b"].zacatek, t_prechodu)
        self.assertGreaterEqual(o.uprava["b"].konec, t_prechodu)
        o._uprava_signalu(t_prechodu, False)                             # oprava hned, bez hledání
        self.assertIn("sedí", o.stav_upravy.text())
        o.akce_uprava.setChecked(False)
        o.close()


    @staticmethod
    def _polozky(strom):
        out = []
        for i in range(strom.topLevelItemCount()):
            it = strom.topLevelItem(i)
            out += [it.child(j) for j in range(it.childCount())]
        return out

    def test_oznaceni_z_obsahu_kazety(self):
        """Pravé tlačítko na záznamu v Obsahu kazety: označit jako řeč (program zůstane), pak zrušit."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from PySide6.QtCore import Qt
        tmp = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(7)
        hluk = rng.normal(0, 0.3, 44100 * 3).astype(np.float32)             # řeč/šum před programem
        a = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"PROGRAM", rng.integers(0, 256, 300, np.uint8).tobytes()),
                                       44100), 44100)
        uloz_wav(tmp / "HH00093 (1).wav", np.concatenate([np.zeros(22050, np.float32), hluk,
                                                         np.zeros(44100, np.float32), a]), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00093 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        nerozp = [it for it in self._polozky(o.strom)
                  if it.data(0, Qt.ItemDataRole.UserRole)[1].nerozpoznano]
        self.assertTrue(nerozp)
        nabidka = o.nabidka_stromu(nerozp[0])
        next(a for a in nabidka.actions() if "řeč" in a.text() or "speech" in a.text()).trigger()
        APP.processEvents()
        nazvy = [z.nazev for _, z in o.model.radky]
        self.assertIn("(řeč)", nazvy)
        self.assertIn("PROGRAM", nazvy)
        rec = next(it for it in self._polozky(o.strom) if it.data(0, Qt.ItemDataRole.UserRole)[1].rucni_usek)
        next(a for a in o.nabidka_stromu(rec).actions() if a.isEnabled()).trigger()
        APP.processEvents()
        self.assertEqual(o.kazeta.strany[0].rucni_useky, [])
        self.assertIn("PROGRAM", [z.nazev for _, z in o.model.radky])
        o.close()

    def test_pruvodce_nova_kazeta_a_otevreni(self):
        """V průvodci jde rozdělanou kazetu zavřít (Nová kazeta), otevřít jinou nahrávku i projekt;
        analýza zavřené kazety se zahodí."""
        global APP
        APP = QApplication.instance() or QApplication([])
        from sakra.projekt import uloz
        tmp = Path(tempfile.mkdtemp())
        for inv, jm in (("HH00095", b"PRVNI"), ("HH00096", b"DRUHA")):
            uloz_wav(tmp / f"{inv} (1).wav", signal_z_pulzu(pulzy_tesla(soubor_tesla(jm, bytes(300)), 44100), 44100),
                     44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("pruvodce")
        p = o.pruvodce
        p.pridej_soubory([tmp / "HH00095 (1).wav"])
        p.jdi(1)
        p.jdi(2)                                                   # spustí analýzu
        self.assertTrue(o.ukol and o.ukol.isRunning())
        o.nova()                                                   # zavřít uprostřed analýzy
        self.assertEqual((p.krok, p.soubory, o.kazeta.inventar.cislo), (0, [], ""))
        self._cekej(lambda: not o.ukol.isRunning())
        APP.processEvents()
        self.assertEqual(o.kazeta.strany, [])                      # výsledek staré kazety se zahodil
        self.assertEqual(p.krok, 0)
        # Otevřít nahrávku v průvodci = nová kazeta s touto nahrávkou
        p.pridej_soubory([tmp / "HH00095 (1).wav"])
        o.otevri_nahravky([str(tmp / "HH00096 (1).wav")])
        self.assertEqual(p.soubory, [tmp / "HH00096 (1).wav"])
        self.assertEqual(o.kazeta.inventar.cislo, "HH00096")
        p.jdi(1)
        p.jdi(2)
        self._cekej(lambda: p._analyzovano is not None)
        self.assertIn("DRUHA", [z.nazev for _, z in o.model.radky])
        o.kazeta.inventar.cislo = "HH00777"
        uloz(o.kazeta, tmp / "projekt.sakra")
        o.nova()
        o.otevri_projekt(str(tmp / "projekt.sakra"))               # projekt v průvodci
        self.assertEqual(p.soubory, [tmp / "HH00096 (1).wav"])
        self.assertEqual(o.kazeta.inventar.cislo, "HH00777")
        self._cekej(lambda: p._analyzovano is not None)
        p.jdi(1)
        p.jdi(2)
        self.assertFalse(o.ukol.isRunning())                       # analýzu z otevření neopakuje
        self.assertEqual(p.krok, 2)
        o.close()

    def test_smazani_a_zavadeci_ton_v_tabulce(self):
        """Tabulka Obsah pásky: pravé tlačítko nabídne označení (i zaváděcí tón) a smazání; Delete smaže
        vybraný úsek bez řádku, na časové ose jde smazání zrušit; krátký vadný program jde označit jako tón."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        tmp = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(13)
        ticho = np.zeros(44100, np.float32)
        a = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"PROGRAM", rng.integers(0, 256, 300, np.uint8).tobytes()),
                                       44100), 44100)
        uloz_wav(tmp / "HH00097 (1).wav", np.concatenate([ticho, rng.normal(0, 0.3, 44100).astype(np.float32),
                                                         ticho, a, ticho]), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00097 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        radek = next(i for i, (_, z) in enumerate(o.model.radky) if z.nerozpoznano)
        program = next(z for _, z in o.model.radky if z.nazev == "PROGRAM")
        texty = [a.text() for a in o.nabidka_zaznamu([o.model.radky[radek][1]]).actions()]
        self.assertTrue(any("zaváděcí tón" in t or "lead tone" in t for t in texty), texty)
        self.assertTrue(any("Smazat" in t or "Delete" in t for t in texty), texty)
        o.zalozky.setCurrentIndex(0)
        from PySide6.QtCore import QItemSelectionModel
        o.tabulka.selectionModel().select(o.model.index(radek, 0), QItemSelectionModel.SelectionFlag.ClearAndSelect
                                          | QItemSelectionModel.SelectionFlag.Rows)
        from PySide6.QtGui import QKeySequence, QShortcut
        zkratky = [z for z in o.tabulka.findChildren(QShortcut) if z.key() == QKeySequence(QKeySequence.StandardKey.Delete)]
        self.assertTrue(zkratky)                                    # Delete v tabulce (offscreen okno není
        zkratky[0].activated.emit()                                 # aktivní, proto signál přímo)
        APP.processEvents()
        self.assertEqual([z.nazev for _, z in o.model.radky], ["PROGRAM"])
        self.assertEqual([r.druh for r in o.kazeta.strany[0].rucni_useky], ["smazáno"])
        r = o.kazeta.strany[0].rucni_useky[0]
        o.strana.setCurrentIndex(o.strana.findData(1))
        nab = o.osa.sestav_nabidku((r.zacatek + r.konec) / 2)        # na ose: zrušit smazání
        next(a for a in nab.actions() if "„" in a.text()).trigger()
        APP.processEvents()
        self.assertTrue(any(z.nerozpoznano for _, z in o.model.radky))
        # program (např. kratičký vadný) jako zaváděcí tón
        next(a for a in o.nabidka_zaznamu([program]).actions()
             if "zaváděcí tón" in a.text() or "lead tone" in a.text()).trigger()
        APP.processEvents()
        nazvy = [z.nazev for _, z in o.model.radky]
        self.assertIn("(zaváděcí tón)", nazvy)
        self.assertNotIn("PROGRAM", nazvy)
        o.close()

    def test_oznaceni_vic_useku_a_strany(self):
        """Obsah kazety: víc vybraných nerozpoznaných úseků najednou jako šum, pak celá strana jako hudba –
        program zůstane; zrušení všech označení strany."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from PySide6.QtCore import Qt
        tmp = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(11)
        hluk = lambda: rng.normal(0, 0.3, 44100 * 2).astype(np.float32)         # noqa: E731
        ticho = np.zeros(44100, np.float32)
        a = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"PROGRAM", rng.integers(0, 256, 300, np.uint8).tobytes()),
                                       44100), 44100)
        uloz_wav(tmp / "HH00094 (1).wav", np.concatenate([ticho, hluk(), ticho, hluk(), ticho, a, ticho, hluk(),
                                                         ticho]), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00094 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        nerozp = [it for it in self._polozky(o.strom) if it.data(0, Qt.ItemDataRole.UserRole)[1].nerozpoznano]
        self.assertGreaterEqual(len(nerozp), 2, [it.text(0) for it in self._polozky(o.strom)])
        for it in nerozp:
            it.setSelected(True)
        nabidka = o.nabidka_stromu(nerozp[0])
        next(a for a in nabidka.actions() if "vybrané" in a.text() and "šum" in a.text()
             or "selected" in a.text() and "noise" in a.text()).trigger()
        APP.processEvents()
        nazvy = [z.nazev for _, z in o.model.radky]
        self.assertGreaterEqual(nazvy.count("(šum)"), 2, nazvy)
        self.assertIn("PROGRAM", nazvy)
        o.analyzuj({1: tmp / "HH00094 (1).wav"})                  # průvodce: všechny nerozpoznané jako šum
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        o.kazeta.strany[0].rucni_useky = []
        from sakra.jadro.analyza import uplatni_rucni_useky
        uplatni_rucni_useky(o.vysledky[1])
        o.model.obnov()
        o.pruvodce._na_kontrolu()                                 # krok Kontrola
        from PySide6.QtWidgets import QPushButton
        lay = o.pruvodce.problemy
        tl = next(b for i in range(lay.count()) if lay.itemAt(i).widget()
                  for b in lay.itemAt(i).widget().findChildren(QPushButton)
                  if "jako šum" in b.text() or "as noise" in b.text())
        tl.click()
        APP.processEvents()
        self.assertFalse(any(z.nerozpoznano and z.typ != "Audio" for _, z in o.model.radky))
        self.assertIn("PROGRAM", [z.nazev for _, z in o.model.radky])
        strana = o.strom.topLevelItem(0)
        next(a for a in o.nabidka_stromu(strana).actions() if "hudba" in a.text() or "music" in a.text()).trigger()
        APP.processEvents()
        nazvy = [z.nazev for _, z in o.model.radky]
        self.assertIn("PROGRAM", nazvy)
        self.assertFalse(any(z.nerozpoznano and z.typ != "Audio" for _, z in o.model.radky), nazvy)
        self.assertEqual({r.druh for r in o.kazeta.strany[0].rucni_useky}, {"hudba"})
        zrus = next(a for a in o.nabidka_stromu(o.strom.topLevelItem(0)).actions()
                    if "Zrušit" in a.text() or "Remove" in a.text())
        zrus.trigger()
        APP.processEvents()
        self.assertEqual(o.kazeta.strany[0].rucni_useky, [])
        self.assertIn("PROGRAM", [z.nazev for _, z in o.model.radky])
        o.close()

    def test_rucni_oznaceni_useku(self):
        """Shift + tažení vybere úsek, pravé tlačítko ho označí jako hudbu: program zmizí z obsahu,
        přibude řádek (hudba) a nová analýza strany označení zachová."""
        global APP
        APP = QApplication.instance() or QApplication([])
        import numpy as np
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        tmp = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(5)
        a = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"PRVNI", rng.integers(0, 256, 300, np.uint8).tobytes()),
                                       44100), 44100)
        b = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"DRUHY", rng.integers(0, 256, 300, np.uint8).tobytes()),
                                       44100), 44100)
        uloz_wav(tmp / "HH00091 (1).wav", np.concatenate([a, b]), 44100)
        o = HlavniOkno()
        o.resize(1400, 900)
        o.show()
        o.prepni_rezim("stul")
        o.otevri_nahravky([str(tmp / "HH00091 (1).wav")])
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        nazvy = lambda: [z.nazev for _, z in o.model.radky]      # noqa: E731
        self.assertIn("DRUHY", nazvy())
        druhy = next(z for _, z in o.model.radky if z.nazev == "DRUHY")
        osa = o.osa
        osa.cele()
        APP.processEvents()
        x0 = int(osa._x(druhy.cas_od - 0.3))
        x1 = int(osa._x(min(druhy.cas_do + 0.3, osa.delka - 0.01)))
        y = osa.height() // 2
        QTest.mousePress(osa, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(x0, y))
        QTest.mouseMove(osa, QPoint(x1, y))
        QTest.mouseRelease(osa, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, QPoint(x1, y))
        self.assertIsNotNone(osa.vyber)
        self.assertLess(osa.vyber[0], druhy.cas_od)
        self.assertGreater(osa.vyber[1], druhy.cas_do - 0.1)
        nabidka = osa.sestav_nabidku(osa.vyber[0] + 0.1)         # pravé tlačítko
        polozka = next(a for a in nabidka.actions() if "hudba" in a.text() or "music" in a.text())
        polozka.trigger()
        APP.processEvents()
        self.assertNotIn("DRUHY", nazvy())
        self.assertIn("(hudba)", nazvy())
        self.assertTrue(any(ob.rucni for ob in osa.v.oblasti))
        self.assertFalse(o.grab().isNull())
        o.analyzuj({1: tmp / "HH00091 (1).wav"})                  # Analyzovat znovu: označení zůstává
        self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
        self.assertNotIn("DRUHY", nazvy())
        self.assertIn("(hudba)", nazvy())
        self.assertIn("PRVNI", nazvy())
        # Obsah kazety: pravé tlačítko na řádku (hudba) -> zrušit, na nerozpoznaném úseku -> označit
        polozka_hudby = next(it for it in self._polozky(o.strom) if "(hudba)" in it.text(0)
                             or "(music)" in it.text(0))
        nabidka = o.nabidka_stromu(polozka_hudby)
        self.assertTrue(any("„" in a.text() or "“" in a.text() for a in nabidka.actions()))
        nabidka = o.nabidka_stromu(o.strom.topLevelItem(0))                  # strana: celá strana najednou
        self.assertTrue(any("celou stranu" in a.text() or "whole side" in a.text() for a in nabidka.actions()))
        r = o.kazeta.strany[0].rucni_useky[0]
        nabidka = osa.sestav_nabidku((r.zacatek + r.konec) / 2)    # pravé tlačítko nad označeným úsekem
        next(a for a in nabidka.actions() if "„" in a.text() or "“" in a.text()).trigger()
        APP.processEvents()
        self.assertNotIn("(hudba)", nazvy())
        self.assertEqual(o.kazeta.strany[0].rucni_useky, [])
        o.close()


    def test_sord_ibg_jen_na_ose(self):
        from PySide6.QtCore import Qt
        from sakra.i18n import tr
        from sakra.jadro.model import Nosna
        from sakra.platformy import bloky_pro_zobrazeni
        from testy.test_sord import program, pulzy
        global APP
        APP = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "HH00092 (1).wav"
            bb = program(bytes(range(16)), b"PRVNI")
            bb[1] = bb[1][:-1] + bytes([bb[1][-1] ^ 1])
            uloz_wav(wav, signal_z_pulzu(pulzy(bb + program(b"DRUHY", b"DRUHY")), 44100), 44100)
            o = HlavniOkno()
            try:
                o.resize(1400, 900)
                o.show()
                o.prepni_rezim("stul")
                o.otevri_nahravky([str(wav)])
                self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
                self.assertEqual(len(o.model.radky), 2)
                o.tabulka.selectRow(1)
                prvni = o.strom.topLevelItem(0).child(0)
                self.assertEqual(prvni.childCount(), 2)
                self.assertEqual([prvni.child(i).data(0, Qt.ItemDataRole.UserRole)[2].typ for i in range(2)],
                                 ["H", "D"])
                z = o.model.radky[0][1]
                ibg = next(b for b in bloky_pro_zobrazeni(z.soubor) if isinstance(b, Nosna))
                o._klik_na_ose((ibg.zacatek + ibg.konec) / 2)
                z, ibg = o._vybrany
                self.assertIsInstance(ibg, Nosna)
                self.assertEqual(o.osa.vyber, (ibg.zacatek, ibg.konec))
                self.assertEqual(z.nazev, "PRVNI")
                self.assertEqual(len(z.soubor.bloky), 2)
                self.assertEqual(o.detail.mrizka.bloky, z.soubor.bloky)
                self.assertNotIn("IBG", o.detail.nadpis_bloku.text())
                self.assertEqual(o.detail.text.toPlainText().count("IBG"), 1)  # jen popis právě vybrané nosné
                self.assertIn(tr("Nosná log. 1 – bez datových bajtů a kontrolního součtu."),
                              o.detail.text.toPlainText())
                self.assertNotIn(tr("Začátek dat"), o.detail.text.toPlainText())
                self.assertFalse(o.akce_uprava.isEnabled())
                dalsi = o.detail.mrizka.bloky[1]
                o.detail.mrizka.vybran.emit(dalsi)
                self.assertEqual(o.osa.vyber, (dalsi.zacatek, dalsi.konec))
                self.assertNotIn("IBG", o.detail.text.toPlainText())
                o._klik_na_ose((ibg.zacatek + ibg.konec) / 2)
                self.assertEqual(o.osa.vyber, (ibg.zacatek, ibg.konec))
                self.assertIsInstance(o._vybrany[1], Nosna)
                APP.processEvents()
                self.assertFalse(o.grab().isNull())
            finally:
                o.close()


    def test_sord_bajty_bity_zoom_a_vypnuti(self):
        from testy.test_sord import program, pulzy
        global APP
        APP = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "HH00093 (1).wav"
            uloz_wav(wav, signal_z_pulzu(pulzy(program(b"\xa5\x00\xff")), 44100), 44100)
            o = HlavniOkno()
            try:
                o.resize(1400, 900)
                o.show()
                o.prepni_rezim("stul")
                o.otevri_nahravky([str(wav)])
                self._cekej(lambda: not (o.ukol and o.ukol.isRunning()))
                z = o.model.radky[0][1]
                s = z.soubor
                b = s.bloky[1]
                self.assertEqual(b.data[2], 0xA5)
                osa = o.osa
                osa.cele()
                self.assertEqual(list(osa.viditelne_bajty()), [])
                h = b.hranice_bitu[2]
                osa._nastav_rozsah(h[0] - .001, h[-1] + .001)
                videt = list(osa.viditelne_bajty())
                self.assertTrue(any(blok is b and i == 2 and hranice == h for blok, i, hranice in videt))
                self.assertTrue(o.akce_bajty.isChecked())
                self.assertFalse(osa.grab().isNull())
                pred = [(bb.data, bb.ok) for bb in s.bloky]
                o.akce_bajty.trigger()
                self.assertFalse(osa.bajty_viditelne)
                self.assertEqual(list(osa.viditelne_bajty()), [])
                o.akce_bajty.trigger()
                self.assertEqual(list(osa.viditelne_bajty()), videt)
                self.assertEqual([(bb.data, bb.ok) for bb in s.bloky], pred)
                # Ve starém projektu nejsou pozice bitů; nedoplňovat falešnou mřížku.
                for bb in s.bloky:
                    bb.hranice_bitu = []
                self.assertEqual(list(osa.viditelne_bajty()), [])
            finally:
                o.close()


if __name__ == "__main__":
    unittest.main()
