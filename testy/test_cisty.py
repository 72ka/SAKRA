"""Čistý signál (Clean WAV): pro každou platformu se z přečtených dat vytvoří WAV, ten se znovu přečte
a musí dát stejné bloky. Do balíčku jde místo výřezů nahrávky."""
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from sakra.balicek import exportuj
from sakra.jadro.analyza import analyzuj_stranu, doplnit_kazetu
from sakra.jadro.model import Kazeta, Strana
from sakra.platformy import podle_id
from sakra.platformy.zx import pulzy_z_bloku
from testy import signal2 as g
from testy.signal import pulzy_tesla, pulzy_vili, signal_z_pulzu, soubor_tesla, uloz_wav, zaznam_vili
from testy import test_platformy as tp
from testy.test_potas import potas
from testy.test_sms import kcs
from testy.test_sord import program as sord_program, pulzy as sord_pulzy
from testy.test_zx import blok as zx_blok

xor = tp.PWM._xor
nahodna = tp.nahodna


def _pripady():
    """(název, signál nebo pulzy, platforma)"""
    data = nahodna(900)
    cpc_h = (b"DIZZY".ljust(16, b"\0") + bytes([1, 0xFF, 2]) + struct.pack("<HH", 700, 0x4000)
             + bytes([0xFF]) + struct.pack("<HH", 700, 0x4000)).ljust(64, b"\0")
    mz_h = (bytes([1]) + b"SHARPGAME\r".ljust(17, b"\r") + struct.pack("<HHH", 800, 0x1200, 0x1200)).ljust(128, b"\0")
    zavadec = [g.iq_radek(0x7934, 0, b"\x31\x00\x80\xc3\x34\x79"), g.iq_radek(0x7934, 1, b"")]
    return [
        ("zx", pulzy_z_bloku([zx_blok(0, bytes([3]) + b"MANIC     " + struct.pack("<HHH", 900, 32768, 32768)),
                              zx_blok(255, data)], 44100), "zx-rom"),
        ("zx turbo", g.pulzy_pwm([xor(b"\x00\x03" + b"TURBOHRA  " + struct.pack("<HHH", 900, 40000, 32768)),
                                  xor(b"\xff" + data)], 420, 2000, [150, 160], 140, 280), "zx-turbo"),
        ("turbo 2000", g.pulzy_pwm([xor(b"\x00\x04" + b"FRED      " + struct.pack("<HHH", 0x2000, 0x2000, 1500)),
                                    xor(b"\xff" + nahodna(1500))], 600, 600, [100, 100], 147, 293), "atari-t2k"),
        ("cpc", g.pulzy_pwm([g.cpc_zaznam(0x2C, cpc_h), g.cpc_zaznam(0x16, data[:700])], 667, 4096, [333, 333],
                            333, 667, trailer=32), "cpc"),
        ("c64", g.pulzy_c64(g.c64_hlavicka(3, 0x0801, data[:500], b"HRA"), data[:500]), "c64-rom"),
        ("msx", g.pulzy_msx([b"\xd0" * 10 + b"GAME  ", struct.pack("<HHH", 0xC000, 0xC000 + 499, 0xC000)
                             + data[:500]]), "msx"),
        ("acorn", g.pulzy_acorn([g.acorn_blok(b"ELITE", i, data[i * 256:(i + 1) * 256], i == 2)
                                 for i in range(3)]), "acorn"),
        ("oric", g.pulzy_oric(g.oric_tap(0x80, 0x0500, data[:400], b"ZORGON")), "oric"),
        ("atari", g.signal_atari(g.atari_zaznamy(b"\xff\xff\x00\x20\x7f\x21" + data[:300])), "atari-rom"),
        ("sharp", g.pulzy_mz(mz_h, data[:800]), "sharp-mz"),
        ("zx81", g.pulzy_zx81(b"\x38\x2a\x37", g.zx81_p(600)), "zx81"),
        ("zx81 fast", g.pulzy_zx81_fast(g.zx81_p(600)), "zx81"),
        ("pmd", g.pulzy_pmd([g.pmd_hlavicka(1, "P", 0x0000, data[:700], b"HRA"), g.pmd_telo(data[:700])]), "pmd85"),
        ("mato", g.pulzy_mato(3, b"MATO", b"\x10" + data[:500]), "mato"),
        ("iq151", g.pulzy_iq151(zavadec, [(0xEC00, data[:300], 0x0000), (0x0300, data[:600], 0x0300)]), "iq151"),
        ("iq151 data", g.pulzy_iq151_soubor(b"GR16/1.DIT", b"Text IQ 151\r" * 40), "iq151"),
        ("ondra", pulzy_tesla(soubor_tesla(b"KORAB", data[:600])), "ondra-tesla"),
        ("vili", pulzy_vili(zaznam_vili(b"HRA", data)), "ondra-vili"),
        ("potas", potas(b"PROG\x00" + data[:400]), "potas"),
        ("sms", kcs(bytes([0xEB, 0x11, 0x76, 0x83]) + data[:200]), "sms-vuvt"),
        ("sord m5", sord_pulzy(sord_program(data[:600])), "sord-m5"),
    ]


class Cisty(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def _analyzuj(self, signal, rate=44100):
        if not isinstance(signal, np.ndarray):
            signal = signal_z_pulzu(signal, rate)
        uloz_wav(self.tmp / "t.wav", signal, rate)
        return analyzuj_stranu(self.tmp / "t.wav", 1)

    def test_vsechny_platformy_tam_a_zpet(self):
        for nazev, signal, platforma in _pripady():
            with self.subTest(nazev):
                v = self._analyzuj(signal)
                self.assertEqual([s.platforma for s in v.soubory], [platforma])
                s = v.soubory[0]
                sig = podle_id(platforma).cisty_signal(s)
                self.assertIsNotNone(sig)
                rate = sig.zapis(self.tmp / "cisty.wav")
                info = sf.info(str(self.tmp / "cisty.wav"))
                self.assertEqual((info.channels, info.samplerate, info.subtype), (1, rate, "PCM_16"))
                self.assertIn(rate, (22050, 44100))
                v2 = analyzuj_stranu(self.tmp / "cisty.wav", 1)
                self.assertEqual([x.platforma for x in v2.soubory], [platforma])
                s2 = v2.soubory[0]
                self.assertEqual([b.data for b in s2.bloky], [b.data for b in s.bloky])
                self.assertEqual((s2.stav, s2.nazev), (s.stav, s.nazev))

    def test_iq151_skutecny_zavadec(self):
        """Clean WAV programu Komenia nahraje skutečný zavaděč 7934h (kód z kazety, emulace 8080):
        nahrávací obrazovka, návrat do zavaděče, program, skok na start. HEX nezapisuje koncové 4 B bloků."""
        from testy import iq151_zavadec as zav
        obr, prg = nahodna(256, 8), nahodna(300, 9)
        v = self._analyzuj(g.pulzy_iq151(zav.ZAVADEC, [(0xEC00, obr, 0x7934), (0x0300, prg, 0x0300)]))
        s = v.soubory[0]
        self.assertEqual((s.stav, s.info["vstupni_adresa"], s.info["typ_komenia"]), ("ok", "7934", 1))
        sig = podle_id("iq151").cisty_signal(s)
        rate = sig.zapis(self.tmp / "k.wav")
        x, _ = sf.read(str(self.tmp / "k.wav"), dtype="int16")
        mem = bytearray(65536)
        zav.nahraj_zavadec(mem)
        vysledek, skoky = zav.spust(mem, x, rate)
        self.assertEqual((vysledek, [c for _, c in skoky]), ("spuštění", [0x7934, 0x0300]))
        self.assertEqual(bytes(mem[0x0300:0x0300 + 300]), prg)
        ocek = bytearray(obr)
        ocek[0x20] = mem[0xEC20]                    # zavaděč tam ukazuje průběh (poslední přečtený bajt)
        self.assertEqual(bytes(mem[0xEC00:0xEC00 + 256]), bytes(ocek))
        hexy = podle_id("iq151").zapis(s, self.tmp / "k")[0].read_text().splitlines()
        konce = [int(r[3:7], 16) + int(r[1:3], 16) for r in hexy[:-1]]
        self.assertEqual(max(konce), 0xEC00 + 256)  # nic za daty bloku (koncová adresa a skok ne)
        self.assertEqual(hexy[-1], ":00030001FC")

    def test_vzorkovani(self):
        # standardně 22,05 kHz; krátké pulzy (Atari FSK ~94 µs) -> 44,1 kHz
        for nazev, signal, platforma in _pripady():
            if nazev in ("zx", "atari"):
                s = self._analyzuj(signal).soubory[0]
                rate = podle_id(platforma).cisty_signal(s).zapis(self.tmp / "c.wav")
                self.assertEqual(rate, 22050 if nazev == "zx" else 44100, nazev)

    def test_balicek_bez_vyrezu(self):
        """V SIDE_n jsou jen výstupy platformy a čistý WAV – žádné výřezy původní nahrávky."""
        data = nahodna(700)
        pz = pulzy_z_bloku([zx_blok(0, bytes([3]) + b"MANIC     " + struct.pack("<HHH", 700, 32768, 32768)),
                            zx_blok(255, data)], 44100)
        uloz_wav(self.tmp / "T1 (1).wav", signal_z_pulzu(pz, 44100), 44100)
        sig_potas = potas(b"PROG\x00" + data[:300])
        uloz_wav(self.tmp / "T1 (2).wav", sig_potas, 44100)
        for cisty in (False, True):
            with self.subTest(cisty=cisty):
                k = Kazeta()
                k.inventar.cislo = f"T{int(cisty)}"
                k.strany = [Strana(1, str(self.tmp / "T1 (1).wav")), Strana(2, str(self.tmp / "T1 (2).wav"))]
                vys = {i: analyzuj_stranu(self.tmp / f"T1 ({i}).wav", i) for i in (1, 2)}
                doplnit_kazetu(k, list(vys.values()))
                d = exportuj(k, self.tmp / "out", vys, cisty_wav=cisty, snimky=False)
                zx = sorted(p.name for p in (d / "SIDE_1").rglob("*") if p.is_file())
                pot = sorted(p.name for p in (d / "SIDE_2").rglob("*") if p.is_file())
                self.assertEqual(zx, ["MANIC.tap", "MANIC.tzx"] + (["MANIC.wav"] if cisty else []))
                self.assertIn("PROG.wav", pot)            # POTAS nemá formát pro emulátor -> WAV vždy
                self.assertFalse([p for p in d.rglob("*_original.wav")])
                if cisty:
                    self.assertEqual(sf.info(str(next((d / "SIDE_1").rglob("*.wav")))).samplerate, 22050)
                self.assertTrue((d / "T1 (1).wav").exists())   # původní nahrávka celá v kořeni


if __name__ == "__main__":
    unittest.main()
