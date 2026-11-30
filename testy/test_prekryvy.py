"""Záznamy na straně se nepřekrývají: programy navzájem, nerozpoznané úseky s programy ani ruční označení
s programy, které zůstaly. Označení „roztaženého“ programu nepřepíše dobré programy uvnitř."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sakra.jadro.analyza import (VysledekStrany, _nerozpoznane, _vyres_prekryvy, analyzuj_stranu,
                                 oznac_usek_vysledku, uplatni_rucni_useky)
from sakra.jadro.model import Blok, RucniUsek, Soubor, Strana
from sakra.jadro.pulzy import Usek
from testy.signal import pulzy_tesla, signal_z_pulzu, soubor_tesla, uloz_wav

RATE = 44100


def program(nazev, *casy, ok=True, platforma="ondra-tesla"):
    """Soubor s bloky na zadaných časech [(od, do), …]."""
    return Soubor(platforma, nazev, nazev, "BASIC",
                  [Blok(a, b, "data", i, bytes(100), ok) for i, (a, b) in enumerate(casy)])


def prekryvy(zaznamy):
    z = [x for x in zaznamy if x.cas_od is not None]
    return [(a.nazev, b.nazev) for i, a in enumerate(z) for b in z[i + 1:]
            if a.cas_od < b.cas_do - 0.01 and b.cas_od < a.cas_do - 0.01]


class Prekryvy(unittest.TestCase):
    def test_programy_stejne_platformy(self):
        dobre = [program("A", (10, 20)), program("B", (30, 40))]
        roztazeny = program("DIVNY", (5, 6), (45, 46), ok=True)          # dva bloky daleko od sebe přes A i B
        out = _vyres_prekryvy(dobre + [roztazeny])
        self.assertEqual([s.nazev for s in out], ["A", "B"])
        kopie = program("A2", (10.1, 20.1))                              # totéž místo podruhé
        self.assertEqual(len(_vyres_prekryvy([dobre[0], kopie])), 1)
        tesne = [program("X", (10, 20)), program("Y", (20.2, 30))]       # dotek (doznění) není překryv
        self.assertEqual(len(_vyres_prekryvy(tesne)), 2)
        # krátký útržek jiné platformy v pauze mezi bloky (HH09588): program nepenalizuje a sám zmizí
        velky = Soubor("sapi1-mikos", "TISK", "TISK", "Binární",
                       [Blok(a, a + 2.0, "data", i, bytes(275), True) for i, a in enumerate((10.0, 12.6, 14.0))])
        utrzek = Soubor("zx-turbo", "U", "", "Bez hlavičky", [Blok(12.1, 12.7, "data", None, bytes(40), True)])
        self.assertEqual([s.nazev for s in _vyres_prekryvy([velky, utrzek])], ["TISK"])

    def test_nerozpoznany_se_orizne(self):
        h = np.zeros(300, np.int64)
        useky = [Usek(0, 1, 0.0, 60.0, h)]                               # souvislý signál přes celý program
        out = _nerozpoznane(useky, [program("A", (20, 30))])
        self.assertEqual([(a, b) for a, b, _ in out], [(0.0, 19.0), (30.5, 60.0)])

    def test_oznaceni_roztazeneho_programu(self):
        a, b = program("A", (10, 20)), program("B", (30, 40))
        divny = program("DIVNY", (5, 6), (45, 46))
        v = VysledekStrany(Strana(1), None, None, [], [a, divny, b])
        oznac_usek_vysledku(v, divny.zacatek, divny.konec, "šum", divny)  # klik na řádek DIVNY
        for r in v.strana.rucni_useky:                                   # A ani B se nedotkne
            for s in (a, b):
                self.assertFalse(r.zacatek < s.konec and s.zacatek < r.konec, (r, s.nazev))
        v = VysledekStrany(Strana(1), None, None, [], [a, b])
        oznac_usek_vysledku(v, 12, 15, "šum")                            # výběr uvnitř A: označí se A
        self.assertEqual([(r.zacatek, r.konec) for r in v.strana.rucni_useky], [(10, 20)])

    def test_smazani_utrzku_u_programu(self):
        """Útržky těsně u jiného programu (v jeho zaváděcím tónu nebo doznění) a těsně u sebe jdou smazat
        – i hromadně (Delete na 25 vybraných řádcích), a dobré programy zůstanou."""
        from sakra.jadro.analyza import _zaznam_ze_souboru
        from sakra.jadro.model import SMAZANO
        from sakra.jadro.pulzy import Pulzy
        dobre = [program("C", (10, 20)), program("F", (40, 50))]
        utrzky = [program("A", (9.3, 9.6)), program("B", (20.2, 20.4))]          # v rezervě C
        utrzky += [program(f"U{i}", (25 + 0.6 * i, 25.3 + 0.6 * i)) for i in range(23)]   # 0,3 s od sebe
        v = VysledekStrany(Strana(1), None, Pulzy(44100, np.zeros(0, np.int64), np.zeros(0, np.int8)), [],
                           sorted(dobre + utrzky, key=lambda s: s.zacatek))
        v.strana.zaznamy = [_zaznam_ze_souboru(s) for s in v.soubory]
        for z in [z for z in v.strana.zaznamy if z.nazev not in ("C", "F")]:   # jako okno._oznac_useky
            oznac_usek_vysledku(v, z.cas_od, z.cas_do, SMAZANO, z.soubor)
        uplatni_rucni_useky(v)
        self.assertEqual([s.nazev for s in v.soubory], ["C", "F"])
        self.assertEqual([z.nazev for z in v.strana.zaznamy], ["C", "F"])
        for r in v.strana.rucni_useky:                                   # dobré programy nezasažené
            for s in dobre:
                self.assertFalse(r.zacatek < s.konec and s.zacatek < r.konec, (r, s.nazev))

    def test_souvisly_signal_bez_prekryvu(self):
        """Program a šum bez ticha mezi nimi (jeden úsek signálu): nerozpoznaná část nesmí přes program;
        označení šumu program nepřepíše a stará ruční označení přes program se oříznou."""
        tmp = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(21)
        p = signal_z_pulzu(pulzy_tesla(soubor_tesla(b"PROGRAM", rng.integers(0, 256, 300, np.uint8).tobytes()),
                                       RATE), RATE)
        sum_ = lambda n: rng.normal(0, 0.3, RATE * n).astype(np.float32)      # noqa: E731
        uloz_wav(tmp / "HH00098 (1).wav", np.concatenate([sum_(6), p, sum_(6)]), RATE)
        v = analyzuj_stranu(tmp / "HH00098 (1).wav", 1)
        z = v.strana.zaznamy
        self.assertIn("PROGRAM", [x.nazev for x in z])
        self.assertEqual(prekryvy(z), [])
        for x in [x for x in z if x.nerozpoznano]:
            oznac_usek_vysledku(v, x.cas_od, x.cas_do, "šum")
        uplatni_rucni_useky(v)
        self.assertIn("PROGRAM", [x.nazev for x in v.strana.zaznamy])
        self.assertEqual(prekryvy(v.strana.zaznamy), [])
        prog = next(s for s in v.soubory if s.nazev == "PROGRAM")
        v.strana.rucni_useky.append(RucniUsek(prog.konec - 1, prog.konec + 3, "hudba"))    # starý projekt
        uplatni_rucni_useky(v)
        self.assertIn("PROGRAM", [x.nazev for x in v.strana.zaznamy])
        self.assertEqual(prekryvy(v.strana.zaznamy), [])


if __name__ == "__main__":
    unittest.main()
