"""Dálkové ovládání magnetofonu: protokol převodníku, zákaz nahrávání na kazetu, model polohy z pulzů
cívky, automat celé strany a dialog nahrávání – vše nad simulátorem (bez převodníku a magnetofonu)."""
import math
import os
import queue
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from sakra.jadro import magnetofon as m

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class Linka:
    """Náhradní sériová linka: řádky „z převodníku“ se vkládají ručně, odeslané příkazy se pamatují."""
    def __init__(self):
        self.prijate, self.odeslane = queue.Queue(), []

    def write(self, b):
        self.odeslane.append(b.decode().strip())

    def readline(self):
        try:
            return (self.prijate.get(timeout=0.05) + "\n").encode()
        except queue.Empty:
            return b""

    def close(self):
        pass


def cekej(podminka, limit=20, app=None):
    konec = time.time() + limit
    while not podminka() and time.time() < konec:
        if app:
            app.processEvents()
        time.sleep(0.02)
    return podminka()


class Protokol(unittest.TestCase):
    def test_radky_a_zakaz_rec(self):
        linka = Linka()
        mgf = m.Magnetofon(linka)
        self.assertEqual(linka.odeslane, ["ID", "STAV"])
        for r in ("SAKRA-MGF 1 tascam-122mk3 FF,PAUSE,PLAY,REW,RTZ,STOP", "STAV PLAY F 120", "P 125"):
            linka.prijate.put(r)
        self.assertTrue(cekej(lambda: mgf.stav.pulzy == 125, 5))
        self.assertEqual((mgf.id, mgf.stav.rezim, mgf.stav.vpred), ("tascam-122mk3", "PLAY", True))
        self.assertTrue(mgf.umi("RTZ"))
        self.assertFalse(mgf.umi("RPLAY"))
        with self.assertRaises(ValueError):
            mgf.posli("REC")                                   # archivní kazetu nikdy nepřemazat
        mgf.posli("ff")
        self.assertEqual(linka.odeslane[-1], "FF")
        mgf.zavri()

    def test_porty_bez_zarizeni(self):
        self.assertIsInstance(m.porty(), list)


class Poloha(unittest.TestCase):
    def test_model_z_fyziky_civky(self):
        """Pulzy navíjecí cívky C-60 (2 na otáčku): kvadratický model vrací čas s chybou pod 1 s."""
        r0, d, k = 0.011, 18e-6, 2
        model = m.ModelPolohy()
        for t in np.arange(0, 1800, 2.0):
            s = t * m.V_PLAY
            n = int(k * (math.sqrt(r0 ** 2 + s * d / math.pi) - r0) / d)
            model.pridej(t + 7.0, n)                             # nahrávání začalo 7 s před páskou
        self.assertTrue(model.prizpusob())
        for t in (60, 600, 1500):
            n = k * (math.sqrt(r0 ** 2 + t * m.V_PLAY * d / math.pi) - r0) / d
            self.assertAlmostEqual(model.cas(n), t + 7.0, delta=1.0)
            self.assertAlmostEqual(model.pulzy(t + 7.0), n, delta=2.0)
        cesta = Path(tempfile.mkdtemp()) / "HH00099 (1).mgf.json"
        model.uloz(cesta, "simulator")
        self.assertAlmostEqual(m.ModelPolohy.nacti(cesta).cas(500), model.cas(500), places=6)
        self.assertEqual(m.soubor_polohy(Path("x/HH00099 (1).wav")).name, "HH00099 (1).mgf.json")


class Automat(unittest.TestCase):
    def test_cela_strana_se_simulatorem(self):
        sim = m.SimulovanyMagnetofon(delka_m=3.0, zrychleni=30.0, poloha_m=2.0)
        mgf = m.Magnetofon(sim)
        a = m.AutomatStrany(mgf, ticho_s=1.0, dobeh_s=0.1)
        akce = []
        t0 = None
        konec = time.time() + 40
        while a.bezi and time.time() < konec:
            x = a.krok((time.monotonic() - t0) * 30 if t0 else None)
            if x:
                akce.append(x)
                if x == "nahravat":
                    self.assertLess(sim.s, 0.05)                 # převinuto na začátek
                    t0 = time.monotonic()
            time.sleep(0.03)
        mgf.zavri()
        self.assertEqual((akce, a.faze), (["nahravat", "zastavit"], "hotovo"))
        self.assertGreaterEqual(sim.s, sim.L - 0.01)             # dohráno do konce pásky
        self.assertIsNotNone(a.model.koef)
        self.assertNotIn("REC", " ".join(str(x) for x in akce))

    def test_magnetofon_nereaguje(self):
        linka = Linka()
        mgf = m.Magnetofon(linka)
        linka.prijate.put("STAV STOP F 0")
        a = m.AutomatStrany(mgf, previnout=False)
        a.LIMIT_ODEZVY_S = 0.3
        konec = time.time() + 10
        while a.bezi and time.time() < konec:
            if a.krok(0.0) == "chyba":
                break
            time.sleep(0.05)
        mgf.zavri()
        self.assertEqual(a.faze, "chyba")
        self.assertIn("nezačal", a.zprava)
        self.assertEqual(linka.odeslane[-1], "STOP")


class Dialog(unittest.TestCase):
    def test_nahrani_strany_s_ovladanim(self):
        try:
            from PySide6.QtWidgets import QApplication
            from sakra.gui.nahravani import DialogNahravani
        except ImportError:
            self.skipTest("PySide6 není k dispozici")
        from testy.test_nahravani import magnetofon as zvuk, program
        app = QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())

        def otevri(port):
            self.assertEqual(port, m.SIMULATOR)
            return m.Magnetofon(m.SimulovanyMagnetofon(delka_m=3.0, zrychleni=30.0, poloha_m=1.5))
        varovani = []
        with mock.patch("sakra.gui.nahravani.QMessageBox.warning", lambda *a: varovani.append(a[2])):
            d = DialogNahravani("HH00097", str(tmp), zdroj=zvuk(program()), porty=[], otevri_mgf=otevri,
                                volby_automatu={"ticho_s": 1.0, "dobeh_s": 0.1})
            d.slozka.setText(str(tmp))          # složka zapamatovaná z dřívějšího testu by vyhrála
            d.skupina_mgf.setChecked(True)
            d.port.setCurrentIndex(d.port.findData(m.SIMULATOR))
            d.pripojit.setChecked(True)
            self.assertTrue(cekej(lambda: d.mgf is not None and d.mgf.id == "simulator", 5, app), varovani)
            self.assertTrue(d.tlacitka_mgf["PLAY"].isEnabled())
            self.assertNotIn("REC", d.tlacitka_mgf)
            d.auto.setChecked(True)
            d.nahravat.click()
            self.assertTrue(cekej(lambda: d.automat is not None and not d.automat.bezi, 40, app),
                            (d.automat and d.automat.faze, varovani))
            app.processEvents()
        self.assertEqual((d.automat.faze, varovani), ("hotovo", []))
        wav = tmp / "HH00097 (1).wav"
        self.assertTrue(wav.exists())
        self.assertTrue(m.soubor_polohy(wav).exists())
        self.assertEqual(d.hotove, [wav])
        self.assertEqual(d.strana.value(), 2)
        d.reject()
        self.assertIsNone(d.mgf)


if __name__ == "__main__":
    unittest.main()
