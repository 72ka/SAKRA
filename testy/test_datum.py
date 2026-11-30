"""Navrhované datum digitalizace = čas změny souboru nahrávky (ne dnešek)."""
import datetime as dt
import os
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from sakra.jadro.model import Kazeta
from sakra.projekt import zpracuj
from testy.signal import pulzy_tesla, signal_z_pulzu, soubor_tesla, uloz_wav

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def nahravka(den: dt.date) -> Path:
    tmp = Path(tempfile.mkdtemp())
    data = np.random.default_rng(1).integers(0, 256, 300, np.uint8).tobytes()
    cesta = tmp / "HH00092 (1).wav"
    uloz_wav(cesta, signal_z_pulzu(pulzy_tesla(soubor_tesla(b"DATUM", data), 44100), 44100), 44100)
    t = time.mktime(den.timetuple()) + 12 * 3600
    os.utime(cesta, (t, t))
    return cesta


def s_chunkem(cesta: Path, id_: bytes, obsah: bytes) -> Path:
    """Vloží do WAV chunk (bext, LIST…) hned za hlavičku RIFF."""
    import struct
    d = cesta.read_bytes()
    chunk = id_ + struct.pack("<I", len(obsah)) + obsah + (b"\0" if len(obsah) % 2 else b"")
    d = d[:12] + chunk + d[12:]
    cesta.write_bytes(d[:4] + struct.pack("<I", len(d) - 8) + d[8:])
    return cesta


class Datum(unittest.TestCase):
    def test_datum_z_casu_zmeny_souboru(self):
        k = Kazeta()
        zpracuj(k, {1: nahravka(dt.date(2023, 5, 17))})
        self.assertEqual(k.digitalizace.datum, dt.date(2023, 5, 17))

    def test_rucni_datum_se_neprepise(self):
        k = Kazeta()
        k.digitalizace.datum = dt.date(2020, 1, 2)
        zpracuj(k, {1: nahravka(dt.date(2023, 5, 17))})
        self.assertEqual(k.digitalizace.datum, dt.date(2020, 1, 2))

    def test_karta_neulozi_dnesek(self):
        try:
            from PySide6.QtWidgets import QApplication
            from sakra.gui.karta import KartaKazety
        except ImportError:
            self.skipTest("PySide6 není k dispozici")
        app = QApplication.instance() or QApplication([])  # noqa: F841
        k = Kazeta()
        karta = KartaKazety()
        karta.nastav(k)
        karta.autor.setText("Tester")
        karta.autor.textEdited.emit("Tester")          # úprava jiného pole před analýzou
        self.assertEqual(k.digitalizace.autor, "Tester")
        self.assertIsNone(k.digitalizace.datum)          # dnešek se jen ukazuje, neuloží se
        zpracuj(k, {1: nahravka(dt.date(2023, 5, 17))})
        self.assertEqual(k.digitalizace.datum, dt.date(2023, 5, 17))
        karta.nastav(k)
        self.assertEqual(karta.datum.date().toPython(), dt.date(2023, 5, 17))
        karta.datum.setDate(karta.datum.date().addDays(1))   # ruční změna se uloží
        self.assertEqual(k.digitalizace.datum, dt.date(2023, 5, 18))


    def test_datum_v_souboru_a_nazvu(self):
        from sakra.jadro.analyza import datum_nahravky, datum_souboru
        c = nahravka(dt.date(2026, 1, 1))                           # čas změny = „dnešek“ po kopírování
        bext = bytearray(602)
        bext[320:338] = b"2024-03-05" + b"10:11:12"
        s_chunkem(c, b"bext", bytes(bext))
        os.utime(c, (time.time(), time.time()))
        self.assertEqual(datum_souboru(c), dt.date(2024, 3, 5))     # BWF (rekordér)
        c = nahravka(dt.date(2026, 1, 1))
        icrd = b"ICRD" + (11).to_bytes(4, "little") + b"2022-11-09\0" + b"\0"
        s_chunkem(c, b"LIST", b"INFO" + icrd)
        self.assertEqual(datum_souboru(c), dt.date(2022, 11, 9))    # RIFF INFO
        c = nahravka(dt.date(2026, 1, 1))
        for jm, den in (("HH08518 2021-06-30 (1).wav", dt.date(2021, 6, 30)),
                        ("210630-101500.wav", dt.date(2021, 6, 30)),
                        ("HH08518 (2)_44kHz.wav", dt.date(2026, 1, 1))):   # inventární číslo není datum
            c = c.rename(c.with_name(jm))
            self.assertEqual(datum_souboru(c), den, jm)
        self.assertEqual(datum_nahravky([c, nahravka(dt.date(2023, 5, 17))]), dt.date(2023, 5, 17))

    def test_pruvodce_navrhne_datum_pred_analyzou(self):
        """Krok Kazeta je před analýzou: datum se navrhne už po přidání nahrávek, ruční se nepřepíše."""
        try:
            from PySide6.QtWidgets import QApplication
            from sakra.gui.okno import HlavniOkno
        except ImportError:
            self.skipTest("PySide6 není k dispozici")
        app = QApplication.instance() or QApplication([])  # noqa: F841
        o = HlavniOkno()
        p = o.pruvodce
        p.pridej_soubory([nahravka(dt.date(2023, 5, 17))])
        self.assertEqual(o.kazeta.digitalizace.datum, dt.date(2023, 5, 17))
        p._na_kazetu()
        self.assertEqual(p.karta.datum.date().toPython(), dt.date(2023, 5, 17))
        p.pridej_soubory([nahravka(dt.date(2022, 1, 3))])           # další strana: nejstarší
        self.assertEqual(o.kazeta.digitalizace.datum, dt.date(2022, 1, 3))
        p._na_kazetu()
        p.karta.datum.setDate(p.karta.datum.date().addDays(10))   # ruční změna
        p.pridej_soubory([nahravka(dt.date(2021, 1, 3))])
        self.assertEqual(o.kazeta.digitalizace.datum, dt.date(2022, 1, 13))
        o.close()


if __name__ == "__main__":
    unittest.main()
