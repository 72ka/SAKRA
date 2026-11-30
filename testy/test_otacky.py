"""Otáčky kazety u záznamů: odhad z času, změřené z pulzů cívky (navíjecí i odvíjecí), tabulka."""
import math
import os
import tempfile
import unittest
from pathlib import Path

from sakra.jadro import otacky
from sakra.jadro.magnetofon import ModelPolohy, soubor_polohy
from sakra.jadro.model import Kazeta, Strana, Zaznam

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
D = 18e-6


def strana(tmp: Path) -> Strana:
    s = Strana(1, str(tmp / "HH00095 (1).wav"), 1700.0, "48 kHz", "16 bit", 0)
    s.zaznamy = [Zaznam(cas_od=10.0, cas_do=60.0, nazev="PRVNI"), Zaznam(cas_od=900.0, cas_do=960.0, nazev="DRUHY")]
    return s


def kalibrace(tmp: Path, civka: str, k: int = 2, start: float = 6.0) -> None:
    """.mgf.json jako z dálkového ovládání: pulzy navíjecí nebo odvíjecí cívky během přehrávání strany."""
    L = 1800 * otacky.V
    r_plna = math.sqrt(otacky.R0 ** 2 + D * L / math.pi)
    m = ModelPolohy()
    for tau in range(0, 1700, 5):
        s = tau * otacky.V
        if civka == "navijeci":
            n = k * (math.sqrt(otacky.R0 ** 2 + D * s / math.pi) - otacky.R0) / D
        else:
            n = k * (r_plna - math.sqrt(otacky.R0 ** 2 + D * (L - s) / math.pi)) / D
        m.pridej(start + tau, int(n))
    m.prizpusob()
    m.uloz(soubor_polohy(tmp / "HH00095 (1).wav"), "test")


class Otacky(unittest.TestCase):
    def test_odhad_z_casu(self):
        self.assertEqual(otacky.pasek(30 * 60), (18e-6, "C-60"))
        self.assertEqual(otacky.pasek(45 * 60)[1], "C-90")
        self.assertAlmostEqual(otacky.z_casu(30 * 60, 18e-6), 766, delta=10)
        s = strana(Path(tempfile.mkdtemp()))
        otacky.doplnit(s)
        self.assertEqual(s.pocitadlo["zdroj"], "odhad z času")
        a, b = s.zaznamy
        self.assertLess(a.otacky_od, a.otacky_do)
        self.assertLess(a.otacky_do, b.otacky_od)
        self.assertEqual(otacky.text(a, s), f"≈{a.otacky_od}")

    def test_zmereno_navijeci_civka(self):
        tmp = Path(tempfile.mkdtemp())
        kalibrace(tmp, "navijeci")
        s = strana(tmp)
        otacky.doplnit(s)
        self.assertEqual((s.pocitadlo["zdroj"], s.pocitadlo["pulzu_na_otacku"]), ("změřeno (pulzy cívky)", 2))
        b = s.zaznamy[1]                                       # 900 s v nahrávce = 894 s od začátku pásky
        self.assertAlmostEqual(b.otacky_od, otacky.z_casu(894, D), delta=2)
        self.assertEqual(otacky.text(b, s), str(b.otacky_od))

    def test_zmereno_odvijeci_civka(self):
        tmp = Path(tempfile.mkdtemp())
        kalibrace(tmp, "odvijeci")
        s = strana(tmp)
        otacky.doplnit(s)
        self.assertEqual(s.pocitadlo["zdroj"], "změřený čas od začátku pásky")
        self.assertAlmostEqual(s.zaznamy[1].otacky_od, otacky.z_casu(894, D), delta=3)

    def test_tabulka(self):
        try:
            from PySide6.QtWidgets import QApplication
            from sakra.gui.obsah import SLOUPCE, ObsahModel
        except ImportError:
            self.skipTest("PySide6 není k dispozici")
        from PySide6.QtCore import Qt
        QApplication.instance() or QApplication([])
        k = Kazeta()
        s = strana(Path(tempfile.mkdtemp()))
        otacky.doplnit(s)
        k.strany = [s]
        model = ObsahModel(k)
        sl = [p for _, p in SLOUPCE].index("_otacky")
        self.assertEqual(sl, [p for _, p in SLOUPCE].index("cas_do") + 1)
        self.assertTrue(model.data(model.index(1, sl)).startswith("≈"))
        self.assertIn("odhad", model.data(model.index(1, sl), Qt.ItemDataRole.ToolTipRole))
        model.setData(model.index(0, [p for _, p in SLOUPCE].index("cas_od")), "05:00.00")   # ruční čas
        self.assertEqual(s.zaznamy[0].otacky_od, round(otacky.z_casu(300, D)))


if __name__ == "__main__":
    unittest.main()
