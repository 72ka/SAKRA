"""Ekvalizace kazety: filtr (ořezy, zářez brumu, zarovnání), doporučení podle platformy, uložení v projektu
a analýza nahrávky s brumem sítě."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sakra.jadro import ekvalizace as ekv
from sakra.jadro.analyza import analyzuj_stranu
from sakra.jadro.model import Ekvalizace, Kazeta, kazeta_do_json, kazeta_z_json
from sakra.platformy import POCITACE, dekodery
from testy.signal import pulzy_tesla, signal_z_pulzu, soubor_tesla, uloz_wav

RATE = 48000


def amplituda(y: np.ndarray, f: float) -> float:
    t = np.arange(len(y)) / RATE
    return 2 * abs(np.sum(y * np.exp(-2j * np.pi * f * t))) / len(y)


class Filtr(unittest.TestCase):
    def setUp(self):
        t = np.arange(3 * RATE) / RATE
        self.x = (8000 * np.sin(2 * np.pi * 50 * t) + 8000 * np.sin(2 * np.pi * 2000 * t)
                  + 4000 * np.sin(2 * np.pi * 15000 * t)).astype(np.int16)

    def pomer(self, ek: Ekvalizace, f: float) -> float:
        """Útlum složky f proti 2 kHz (výsledek se znovu normalizuje, proto poměr)."""
        y = ekv.aplikuj(self.x, RATE, ek)[RATE:2 * RATE].astype(float)
        x = self.x[RATE:2 * RATE].astype(float)
        return (amplituda(y, f) / amplituda(y, 2000)) / (amplituda(x, f) / amplituda(x, 2000))

    def test_zarez_brumu(self):
        self.assertLess(self.pomer(Ekvalizace("vlastni", brum=True, nasobku=3), 50), 0.1)
        self.assertGreater(self.pomer(Ekvalizace("vlastni", brum=True, nasobku=3), 15000), 0.95)

    def test_orezy(self):
        ek = Ekvalizace("vlastni", 300, 8000)
        self.assertLess(self.pomer(ek, 50), 0.01)
        self.assertLess(self.pomer(ek, 15000), 0.1)

    def test_krivka(self):
        ek = Ekvalizace("vlastni", body=[[2000, 0], [10000, 12]])
        self.assertAlmostEqual(20 * np.log10(self.pomer(ek, 15000)), 12, delta=0.5)

    def test_bez_zpozdeni(self):
        """Lineární fáze: impulz zůstane na svém místě i na hranici bloku FFT."""
        for poz in (100, 20000, ekv.BLOK - 300, ekv.BLOK + 5):
            x = np.zeros(ekv.BLOK + 3000)
            x[poz] = 1
            fir = ekv.navrh_fir(Ekvalizace("vlastni", 300, 8000, True), RATE)
            y = np.concatenate([k for _, k in ekv._filtruj(x, fir)])
            self.assertEqual((len(y), int(np.argmax(y))), (len(x), poz))


class Nastaveni(unittest.TestCase):
    def test_doporuceni_platforem(self):
        for pocitac in POCITACE:
            d = ekv.doporucena(pocitac)
            self.assertTrue(d.brum)
            for p in dekodery(pocitac):           # pásmo pokryje všechny varianty počítače
                self.assertLessEqual(d.dolni_hz, p.pasmo[0])
                self.assertGreaterEqual(d.horni_hz, p.pasmo[1])
            self.assertLess(d.dolni_hz, d.horni_hz)
        self.assertEqual((ekv.doporucena("").dolni_hz, ekv.doporucena("").horni_hz), ekv.BEZ_ZAREZU)

    def test_ucinna(self):
        self.assertIsNone(ekv.ucinna(Ekvalizace(), "ZX81"))
        self.assertIsNone(ekv.ucinna(Ekvalizace("vlastni"), "ZX81"))     # nic nastaveno = bez úprav
        u = ekv.ucinna(Ekvalizace("doporucena", sit_hz=60), "ZX81")
        self.assertEqual((u.dolni_hz, u.sit_hz), (100, 60))
        self.assertNotEqual(ekv.klic(u), ekv.klic(ekv.ucinna(Ekvalizace("doporucena"), "ZX81")))

    def test_projekt(self):
        k = Kazeta()
        k.ekvalizace = Ekvalizace("vlastni", 200, 9000, True, 60, 4, [[3000, 3], [8000, 6]])
        k2 = kazeta_z_json(kazeta_do_json(k))
        self.assertEqual(k2.ekvalizace, k.ekvalizace)
        self.assertEqual(kazeta_z_json(kazeta_do_json(Kazeta())).ekvalizace, Ekvalizace())


class Analyza(unittest.TestCase):
    def test_brum_site(self):
        """Silný brum 50 Hz (a 150 Hz) přehluší průchody nulou; doporučená ekvalizace Ondry ho odstraní."""
        tmp = Path(tempfile.mkdtemp())
        x = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"BRUM", bytes(range(256)) * 2), 44100), 44100)
        t = np.arange(len(x)) / 44100
        y = 0.25 * x + 0.6 * np.sin(2 * np.pi * 50 * t) + 0.2 * np.sin(2 * np.pi * 150 * t + 1)
        uloz_wav(tmp / "brum.wav", (0.9 * y / np.abs(y).max()).astype(np.float32), 44100)
        self.assertEqual(analyzuj_stranu(tmp / "brum.wav", 1).soubory, [])
        ek = ekv.ucinna(Ekvalizace("doporucena"), "Ondra SPO 186")
        v = analyzuj_stranu(tmp / "brum.wav", 1, ekvalizace=ek)
        self.assertEqual([(s.nazev, s.stav) for s in v.soubory], [("BRUM", "ok")])
        self.assertEqual(v.strana.signal["ekvalizace"], "ořez pod 300 Hz; ořez nad 10000 Hz; brum 50 Hz ×3")


if __name__ == "__main__":
    unittest.main()
