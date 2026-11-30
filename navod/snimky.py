"""Snímky obrazovky pro návod: aplikace běží bez okna (offscreen) nad testovacími nahrávkami.

Spuštění z kořene projektu:  python navod/snimky.py                  (česky do navod/obrazky – pro návod)
                             python navod/snimky.py --jazyk en --kam docs/screenshots   (pro README)
Potřebuje skills/testdata/RH07860_v1 (ZX Spectrum), HH08518 (2)_44kHz.wav (Ondra) a pro ladění hlavy
skills/testdata/HH09529 (1).wav a HH09613 (se šroubky).wav (stereo); nastavení uživatele nemění.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
KOREN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOREN))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OBRAZKY = Path(__file__).resolve().parent / "obrazky"
RH = KOREN / "skills" / "testdata" / "RH07860_v1" / "RH07860"
HH = KOREN / "HH08518 (2)_44kHz.wav"
TESTDATA = KOREN / "skills" / "testdata"
SIRKA, VYSKA = 1360, 860


def main() -> None:
    global OBRAZKY
    ap = argparse.ArgumentParser(description="Snímky obrazovky SAKRA")
    ap.add_argument("--jazyk", choices=("cs", "en"), default="cs")
    ap.add_argument("--kam", help="složka pro snímky (výchozí navod/obrazky)")
    arg = ap.parse_args()
    if arg.kam:
        OBRAZKY = Path(arg.kam).resolve()
    from sakra import i18n
    i18n.nastav(arg.jazyk)                        # před načtením oken (texty modulů se vyhodnotí při importu)
    tmp = Path(tempfile.mkdtemp(prefix="sakra-navod-"))
    for f in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):     # nastavení uživatele zůstane netknuté
        QSettings.setPath(f, QSettings.Scope.UserScope, str(tmp / "nastaveni"))
    os.environ["SAKRA_NASTAVENI"] = str(tmp / "nastaveni" / "sakra.ini")
    app = QApplication.instance() or QApplication(["sakra"])
    from sakra.gui import vzhled
    from sakra.gui.aplikace import _preklad_qt, ikona
    from sakra.gui.okno import HlavniOkno
    from sakra.gui.zahlavi import DialogNastaveni
    app.setWindowIcon(ikona())
    _preklad_qt(app)                              # tlačítka Qt (Storno…) v jazyce aplikace
    n = vzhled.Nastaveni("svetle", "navrh", False)
    vzhled.pouzij(app, n)
    OBRAZKY.mkdir(parents=True, exist_ok=True)

    def cekej(podminka, limit=300):
        konec = time.time() + limit
        while not podminka() and time.time() < konec:
            app.processEvents()
            time.sleep(0.02)
        for _ in range(30):
            app.processEvents()

    def uloz(w, jmeno):
        cekej(lambda: True)
        w.grab().save(str(OBRAZKY / f"{jmeno}.png"))
        print("  ", jmeno)

    ikona().pixmap(256, 256).save(str(OBRAZKY / "ikona.png"))

    # ---------------------------------------------------------------- průvodce
    o = HlavniOkno()
    o.pouzij_vzhled(n)
    o.resize(SIRKA, VYSKA)
    o.show()
    o.prepni_rezim("pruvodce")
    p = o.pruvodce
    p.pridej_soubory([RH / "RH07860 (A).wav", RH / "RH07860 (B).wav"])
    uloz(o, "pruvodce1")
    from sakra.gui.vyber_platformy import DialogPlatformy
    dp = DialogPlatformy("ZX Spectrum")            # dotaz při otevření nové kazety
    dp.show()
    uloz(dp, "platforma")
    dp.close()
    p.jdi(1)
    uloz(o, "pruvodce2")
    p.jdi(2)
    cekej(lambda: p._analyzovano is not None)
    uloz(o, "pruvodce3")
    p.jdi(3)
    uloz(o, "pruvodce4")
    p.jdi(4)
    uloz(o, "pruvodce5")
    p.jdi(5)
    p.kam.setText(str(Path.home() / "Archiv"))
    uloz(o, "pruvodce6")

    # ---------------------------------------------------------------- pracovní stůl
    o.prepni_rezim("stul")
    from sakra.platformy.zx import snimky_programu
    radek = next(i for i, (_, z) in enumerate(o.model.radky) if z.soubor is not None)
    snimky_programu(o.model.radky[radek][1].soubor)          # obrazovka po spuštění v detailu
    o.tabulka.selectRow(radek)
    uloz(o.detail, "detail")
    o.osa._nastav_rozsah(8.5, 16.5)
    uloz(o.osa, "osa")
    o.osa._nastav_rozsah(15.200, 15.215)
    uloz(o.osa, "osa_vzorky")
    o.zalozky.setCurrentIndex(1)
    uloz(o.zalozky, "karta")
    o.zalozky.setCurrentIndex(0)
    o.close()

    # ---------------------------------------------------------------- pracovní stůl s vadným blokem (Ondra)
    o = HlavniOkno()
    o.pouzij_vzhled(n)
    o.resize(SIRKA, VYSKA)
    o.show()
    o.prepni_rezim("stul")
    o.otevri_nahravky([str(HH)])
    cekej(lambda: not (o.ukol and o.ukol.isRunning()))
    radek = next(i for i, (_, z) in enumerate(o.model.radky)
                 if z.soubor is not None and any(not b.ok for b in z.soubor.bloky))
    o.tabulka.selectRow(radek)
    uloz(o, "stul")
    w = o.pulzy.parentWidget().parentWidget()                      # řádek Pulzy + Histogram délek
    uloz(w, "pulzy")
    o.close()

    # ---------------------------------------------------------------- ruční úprava (blok s výpadkem přechodu)
    sys.path.insert(0, str(KOREN))
    import numpy as np

    from sakra.jadro.analyza import analyzuj_stranu
    from testy.signal import pulzy_tesla, signal_z_pulzu, soubor_tesla, uloz_wav
    pulzy = pulzy_tesla(soubor_tesla(b"KORAB", np.random.default_rng(6).integers(0, 256, 700, np.uint8).tobytes()),
                        44100)
    uloz_wav(tmp / "cista.wav", signal_z_pulzu(pulzy, 44100), 44100)
    b3 = next(b for b in analyzuj_stranu(tmp / "cista.wav", 1).soubory[0].bloky if b.cislo == 3)
    konce = np.cumsum([int(x) for x in pulzy])
    k = int(np.searchsorted(konce, (b3.zacatek + 0.6 * (b3.konec - b3.zacatek)) * 44100))
    t = konce[k] / 44100
    uloz_wav(tmp / "HH00077 (1).wav", signal_z_pulzu(pulzy[:k] + [pulzy[k] + pulzy[k + 1]] + pulzy[k + 2:], 44100),
             44100)
    o = HlavniOkno()
    o.pouzij_vzhled(n)
    o.resize(SIRKA, VYSKA)
    o.show()
    o.prepni_rezim("stul")
    o.otevri_nahravky([str(tmp / "HH00077 (1).wav")])
    cekej(lambda: not (o.ukol and o.ukol.isRunning()))
    o.tabulka.selectRow(0)
    o.akce_uprava.setChecked(True)
    o.osa._nastav_rozsah(t - 0.004, t + 0.004)
    uloz(o, "uprava_pred")
    o._uprava_signalu(t, False)
    uloz(o, "uprava_po")
    o.akce_uprava.setChecked(False)
    o.close()

    # ---------------------------------------------------------------- dávky
    o = HlavniOkno()
    o.pouzij_vzhled(n)
    o.resize(SIRKA, VYSKA)
    o.show()
    o.prepni_rezim("davky")
    d = o.davky
    d.vystup.setText(str(tmp / "archiv"))
    d.auto_export.setChecked(False)
    d.pridej([RH / "RH07860 (A).wav", RH / "RH07860 (B).wav", HH])
    d.spust()
    cekej(lambda: not d.bezi(), 900)
    d.vystup.setText(str(Path.home() / "Archiv"))   # na snímku obvyklá cesta místo dočasné složky
    d.tabulka.selectRow(1)
    uloz(o, "davky")
    o.close()

    # ---------------------------------------------------------------- nahrávání a ladění hlavy
    # skutečné digitalizace „přehrané“ do dialogu místo zvukové karty: HH09529 má posunuté kanály
    # (šikmá hlava), „seřízeno“ = tytéž data s vyrovnaným posunem, HH09613 má jednu stopu prázdnou
    import threading

    import soundfile as sf

    from sakra.gui.nahravani import DialogNahravani
    from sakra.jadro.ladeni import posun_kanalu

    def zvuk(soubor, od_s, sekund=8):
        rate = sf.info(str(soubor)).samplerate
        x, rate = sf.read(str(soubor), start=int(od_s * rate), frames=int(sekund * rate), always_2d=True)
        return (x / max(1e-9, abs(x).max()) * 0.7 * 2 ** 31).astype("int32"), rate

    def ladeni(x, rate, inv, jmeno):
        class Prehravac:
            def __init__(self, vstup, r, kanaly, pri_datech):
                self.cb, self.bezi = pri_datech, False

            def start(self):
                self.bezi = True
                threading.Thread(target=self._hraj, daemon=True).start()

            def _hraj(self):
                for i in range(0, len(x) - 4800, 4800):
                    if not self.bezi:
                        return
                    self.cb(x[i:i + 4800])
                    time.sleep(0.1)

            def stop(self):
                self.bezi = False
        slozka = str(Path.home() / ("Nahravky" if arg.jazyk == "cs" else "Recordings"))
        dn = DialogNahravani(inv, slozka, zdroj=Prehravac)
        dn.slozka.setText(slozka)
        dn.vzorkovani.setCurrentIndex(dn.vzorkovani.findData(rate))
        dn.vstup.setItemText(0, "Line-in (USB zvuková karta)" if arg.jazyk == "cs" else "Line-in (USB sound card)")
        dn.resize(620, dn.sizeHint().height())
        dn.show()
        dn.sledovat.setChecked(True)
        konec = time.time() + 3.0
        cekej(lambda: time.time() > konec)
        uloz(dn, jmeno)
        dn.sledovat.setChecked(False)
        dn.close()

    x, rate = zvuk(TESTDATA / "HH09529 (1).wav", 118)
    ladeni(x, rate, "HH09529", "ladeni_spatne")
    posun, _ = posun_kanalu(x[:, 0], x[:, 1], rate)
    x[:, 1] = np.roll(x[:, 1], -int(round(posun * 1e-6 * rate)))
    ladeni(x, rate, "HH09529", "ladeni_serizeno")
    x, rate = zvuk(TESTDATA / "HH09613 (se šroubky).wav", 60)
    ladeni(x, rate, "HH09613", "ladeni_mono")

    # ---------------------------------------------------------------- dálkové ovládání magnetofonu (simulátor)
    from sakra.jadro import magnetofon as mgf
    slozka = str(Path.home() / ("Nahravky" if arg.jazyk == "cs" else "Recordings"))
    dn = DialogNahravani("HH08518", slozka, zdroj=lambda *a: None,
                         porty=[("COM5", "COM5 – Raspberry Pi Pico (SAKRA-MGF)")],
                         otevri_mgf=lambda p: mgf.Magnetofon(mgf.SimulovanyMagnetofon(poloha_m=12.0)))
    dn.slozka.setText(slozka)
    dn.vstup.setItemText(0, "Line-in (USB zvuková karta)" if arg.jazyk == "cs" else "Line-in (USB sound card)")
    dn.skupina_mgf.setChecked(True)
    dn.pripojit.setChecked(True)
    dn.resize(620, dn.sizeHint().height())
    dn.show()
    cekej(lambda: dn.mgf.id != "")
    dn.mgf.posli("PLAY")
    konec = time.time() + 1.5
    cekej(lambda: time.time() > konec)
    uloz(dn.skupina_mgf, "magnetofon")
    dn.pripojit.setChecked(False)
    dn.skupina_mgf.setChecked(False)
    dn.close()

    # ---------------------------------------------------------------- stereo: obě stopy (HH09529, posun −114 µs)
    o = HlavniOkno()
    o.pouzij_vzhled(n)
    o.resize(SIRKA, VYSKA)
    o.show()
    o.prepni_rezim("stul")
    o.otevri_nahravky([str(TESTDATA / "HH09529 (1).wav")])
    cekej(lambda: not (o.ukol and o.ukol.isRunning()))
    radek = next(i for i, (_, z) in enumerate(o.model.radky) if z.soubor is not None)
    o.tabulka.selectRow(radek)
    b = o.model.radky[radek][1].soubor.bloky[0]
    o.volba_zobrazeni.setCurrentIndex(o.volba_zobrazeni.findData("obe"))
    t0 = b.zacatek + 0.3 * (b.konec - b.zacatek)
    o.osa._nastav_rozsah(t0, t0 + 0.004)
    uloz(o.osa, "stereo_obe")
    o.close()

    # ---------------------------------------------------------------- o aplikaci
    from sakra.gui.o_aplikaci import DialogOAplikaci
    da = DialogOAplikaci(None, lambda: None)
    da.show()
    uloz(da, "o_aplikaci")
    da.close()

    # ---------------------------------------------------------------- nastavení
    from sakra import nastaveni
    nastaveni.uloz_profily({
        "Pracoviště 1": {"tape_deck": "Tesla", "tape_deck_model": "B 115", "sound_card": "Focusrite Scarlett 2i2",
                         "di_box": "", "autor": "Jan Novák"},
        "Dílna – Sony": {"tape_deck": "Sony", "tape_deck_model": "TC-K611S", "sound_card": "RME Babyface",
                         "di_box": "Behringer DI400P", "autor": "Jan Novák"}}, "Pracoviště 1")
    nastaveni.nastaveni().setValue("archiv", "D:/Archiv/SAKRA")              # ukázkové cesty (ne z tohoto stroje)
    nastaveni.nastaveni().setValue("slozka", "D:/Digitalizace/Kazety")
    nastaveni.nastaveni().setValue("nahravani/slozka", "D:/Digitalizace/Kazety")
    from unittest import mock
    for zalozka, jmeno in (("", "nastaveni"), ("profily", "nastaveni_profily"), ("slozky", "nastaveni_slozky"),
                           ("data", "nastaveni_data")):
        with mock.patch.object(nastaveni, "umisteni",
                               lambda: ("system", "\\HKEY_CURRENT_USER\\Software\\HerniArchiv\\SAKRA")):
            dn = DialogNastaveni(n, zalozka=zalozka)
        dn.resize(720, 520)
        dn.show()
        uloz(dn, jmeno)
        dn.close()
    print("Snímky:", OBRAZKY)
    os._exit(0)                                   # bez úklidu Qt (offscreen občas spadne při ukončení)


if __name__ == "__main__":
    main()
