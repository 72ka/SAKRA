"""Dialog „Ekvalizace kazety“: úprava signálu před analýzou (ořez frekvencí, brum sítě, vlastní křivka)
s grafem kmitočtové odezvy přes spektrum nahrávky."""
from __future__ import annotations

import dataclasses

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..jadro import ekvalizace as ekv
from ..jadro.model import Ekvalizace
from ..i18n import tr

F_MIN, F_MAX = 20.0, 20000.0
DB_MIN, DB_MAX = -60.0, 20.0


def popis_rezimu() -> list[tuple[str, str]]:
    return [("vypnuto", tr("Vypnuto")), ("doporucena", tr("Doporučená pro platformu")), ("vlastni", tr("Vlastní"))]


class GrafEkvalizace(QWidget):
    """Kmitočtová odezva (barevně) přes průměrné spektrum nahrávky (šedě); osa x logaritmicky 20 Hz – 20 kHz."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(520, 220)
        self.spektrum: tuple[np.ndarray, np.ndarray] | None = None
        self.ek: Ekvalizace | None = None
        self.rate = 48000

    def nastav(self, ek: Ekvalizace | None, spektrum=None, rate: int | None = None):
        self.ek = ek
        if spektrum is not None:
            self.spektrum = spektrum
        if rate:
            self.rate = rate
        self.update()

    def _x(self, f, r: QRectF):
        return r.left() + (np.log10(np.clip(f, F_MIN, F_MAX)) - np.log10(F_MIN)) / np.log10(F_MAX / F_MIN) * r.width()

    def _y(self, db, r: QRectF):
        return r.top() + (DB_MAX - np.clip(db, DB_MIN, DB_MAX)) / (DB_MAX - DB_MIN) * r.height()

    def _cara(self, f, db, r) -> QPainterPath:
        cesta = QPainterPath()
        xs, ys = self._x(f, r), self._y(db, r)
        cesta.moveTo(QPointF(float(xs[0]), float(ys[0])))
        for x, y in zip(xs[1:], ys[1:]):
            cesta.lineTo(QPointF(float(x), float(y)))
        return cesta

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        text = pal.color(pal.ColorRole.WindowText)
        r = QRectF(self.rect()).adjusted(44, 8, -10, -22)
        p.fillRect(r, pal.color(pal.ColorRole.Base))
        mrizka = QColor(text)
        mrizka.setAlpha(45)
        p.setPen(QPen(mrizka, 1))
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
            x = float(self._x(f, r))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for db in range(int(DB_MIN), int(DB_MAX) + 1, 20):
            y = float(self._y(db, r))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        p.setPen(text)
        for f, t in ((50, "50"), (100, "100"), (200, "200"), (500, "500"), (1000, "1k"), (2000, "2k"),
                     (5000, "5k"), (10000, "10k"), (20000, "20k")):
            x = float(self._x(f, r))
            p.drawText(QRectF(x - 20, r.bottom() + 3, 40, 16), Qt.AlignmentFlag.AlignHCenter, t)
        for db in range(int(DB_MIN), int(DB_MAX) + 1, 20):
            y = float(self._y(db, r))
            p.drawText(QRectF(0, y - 8, 40, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{db:+d}" if db else "0 dB")
        if self.spektrum is not None:
            f, db = self.spektrum
            vyber = (f >= F_MIN) & (f <= F_MAX)
            f, db = f[vyber], db[vyber]
            if len(f):
                # řídké body na log ose: maximum v každém sloupci (špičky brumu zůstanou vidět)
                sl = np.clip(self._x(f, r) - r.left(), 0, r.width() - 1).astype(int)
                m = np.full(int(r.width()), -np.inf)
                np.maximum.at(m, sl, db)
                ok = np.isfinite(m)
                xs = np.flatnonzero(ok)
                fx = F_MIN * (F_MAX / F_MIN) ** (xs / r.width())
                spektrum_db = m[ok]
                puvodni = QColor(text)
                puvodni.setAlpha(55 if self.ek is not None else 120)
                p.setPen(QPen(puvodni, 1))
                p.drawPath(self._cara(fx, spektrum_db, r))
                if self.ek is not None:
                    upravene = QColor(text)
                    upravene.setAlpha(150)
                    p.setPen(QPen(upravene, 1))
                    p.drawPath(self._cara(fx, spektrum_db + 20 * np.log10(
                        np.maximum(ekv.odezva(self.ek, fx, self.rate), 1e-6)), r))
        if self.ek is not None:
            f = F_MIN * (F_MAX / F_MIN) ** np.linspace(0, 1, 1200)
            f = np.union1d(f, np.concatenate([k * self.ek.sit_hz + np.linspace(-6, 6, 25)
                                              for k in range(1, int(self.ek.nasobku) + 1)]) if self.ek.brum else f)
            db = 20 * np.log10(np.maximum(ekv.odezva(self.ek, f, self.rate), 1e-6))
            p.setPen(QPen(QColor("#2E7DD7"), 2))
            p.drawPath(self._cara(f, db, r))
        # legenda
        polozky = [(QColor("#2E7DD7"), 2, tr("ekvalizace"))] if self.ek is not None else []
        if self.spektrum is not None:
            c = QColor(text)
            c.setAlpha(55 if self.ek is not None else 120)
            polozky.append((c, 1, tr("spektrum nahrávky")))
            if self.ek is not None:
                c = QColor(text)
                c.setAlpha(150)
                polozky.append((c, 1, tr("po úpravě")))
        y = r.top() + 6
        if polozky:
            podklad = pal.color(pal.ColorRole.Base)
            podklad.setAlpha(220)
            p.fillRect(QRectF(r.right() - 156, y - 3, 154, 16 * len(polozky) + 6), podklad)
        for barva, sirka, popisek in polozky:
            p.setPen(QPen(barva, sirka))
            p.drawLine(QPointF(r.right() - 150, y + 7), QPointF(r.right() - 128, y + 7))
            p.setPen(text)
            p.drawText(QRectF(r.right() - 122, y, 120, 16), Qt.AlignmentFlag.AlignVCenter, popisek)
            y += 16
        p.end()


class DialogEkvalizace(QDialog):
    def __init__(self, ek: Ekvalizace, pocitac: str = "", spektrum=None, rate: int = 48000, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Ekvalizace kazety"))
        self.pocitac = pocitac
        self.rate = rate
        self._vlastni = dataclasses.replace(ek, body=[list(b) for b in ek.body])
        if ek.rezim != "vlastni" and not (ek.dolni_hz or ek.horni_hz or ek.brum or ek.body):
            self._vlastni = dataclasses.replace(ekv.doporucena(pocitac), rezim="vlastni")
        lay = QVBoxLayout(self)
        uvod = QLabel(tr("Úprava signálu před analýzou pro všechny strany kazety: ořez frekvencí, které záznam "
                         "nepotřebuje, potlačení brumu sítě a vlastní korekce (např. zvýraznění výšek u opotřebené "
                         "pásky). Archivní kopie nahrávky a WAV programů zůstávají neupravené."))
        uvod.setWordWrap(True)
        lay.addWidget(uvod)
        self.rezim = QComboBox()
        for k, t in popis_rezimu():
            self.rezim.addItem(t, k)
        self.rezim.setCurrentIndex(max(0, self.rezim.findData(ek.rezim)))
        form = QFormLayout()
        form.addRow(tr("Ekvalizace:"), self.rezim)
        self.dolni = QSpinBox()
        self.dolni.setRange(0, 5000)
        self.dolni.setSingleStep(10)
        self.dolni.setSuffix(" Hz")
        self.dolni.setSpecialValueText(tr("bez ořezu"))
        self.horni = QSpinBox()
        self.horni.setRange(0, 24000)
        self.horni.setSingleStep(500)
        self.horni.setSuffix(" Hz")
        self.horni.setSpecialValueText(tr("bez ořezu"))
        form.addRow(tr("Ořez pod:"), self.dolni)
        form.addRow(tr("Ořez nad:"), self.horni)
        brum = QHBoxLayout()
        self.brum = QCheckBox(tr("Potlačit brum sítě"))
        self.sit = QComboBox()
        self.sit.addItem("50 Hz", 50.0)
        self.sit.addItem("60 Hz", 60.0)
        self.nasobku = QSpinBox()
        self.nasobku.setRange(1, 10)
        self.nasobku.setPrefix(tr("násobků: "))
        brum.addWidget(self.brum)
        brum.addWidget(self.sit)
        brum.addWidget(self.nasobku)
        brum.addStretch(1)
        form.addRow("", brum)
        lay.addLayout(form)
        lay.addWidget(QLabel(tr("Vlastní křivka (mezi body plynule, mimo ně zůstává hodnota krajního bodu):")))
        self.body = QTableWidget(0, 2)
        self.body.setHorizontalHeaderLabels([tr("Kmitočet (Hz)"), tr("Zesílení (dB)")])
        self.body.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.body.verticalHeader().setVisible(False)
        self.body.setMaximumHeight(130)
        lay.addWidget(self.body)
        tl = QHBoxLayout()
        self.pridat = QPushButton(tr("Přidat bod"))
        self.odebrat = QPushButton(tr("Odebrat bod"))
        self.prevzit = QPushButton(tr("Převzít doporučené"))
        self.prevzit.setToolTip(tr("Nastaví hodnoty doporučené pro platformu kazety – pak je jde upravit"))
        for b in (self.pridat, self.odebrat):
            tl.addWidget(b)
        tl.addStretch(1)
        tl.addWidget(self.prevzit)
        lay.addLayout(tl)
        self.graf = GrafEkvalizace()
        self.graf.nastav(None, spektrum, rate)
        lay.addWidget(self.graf, 1)
        self.poznamka = QLabel()
        self.poznamka.setWordWrap(True)
        lay.addWidget(self.poznamka)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.rezim.currentIndexChanged.connect(lambda _: self._zobraz())
        for w in (self.dolni, self.horni, self.nasobku):
            w.valueChanged.connect(lambda _: self._z_ovladacu())
        self.brum.toggled.connect(lambda _: self._z_ovladacu())
        self.sit.currentIndexChanged.connect(lambda _: self._z_ovladacu())
        self.body.itemChanged.connect(lambda _: self._z_ovladacu())
        self.pridat.clicked.connect(self._pridej_bod)
        self.odebrat.clicked.connect(self._odeber_bod)
        self.prevzit.clicked.connect(self._prevezmi)
        self._plnim = False
        self._zobraz()

    # ------------------------------------------------------------ stav ovládacích prvků
    def _ukazovana(self) -> Ekvalizace | None:
        rezim = self.rezim.currentData()
        if rezim == "doporucena":
            return dataclasses.replace(ekv.doporucena(self.pocitac), sit_hz=self._vlastni.sit_hz or 50.0)
        if rezim == "vlastni":
            return self._vlastni
        return None

    def _zobraz(self):
        ek = self._ukazovana()
        vlastni = self.rezim.currentData() == "vlastni"
        self._plnim = True
        zdroj = ek or Ekvalizace()
        self.dolni.setValue(int(zdroj.dolni_hz))
        self.horni.setValue(int(zdroj.horni_hz))
        self.brum.setChecked(zdroj.brum)
        self.sit.setCurrentIndex(max(0, self.sit.findData(float(zdroj.sit_hz or 50.0))))
        self.nasobku.setValue(int(zdroj.nasobku or 3))
        self.body.setRowCount(0)
        for f, g in zdroj.body:
            self._radek(f, g)
        self._plnim = False
        for w in (self.dolni, self.horni, self.brum, self.nasobku, self.body, self.pridat, self.odebrat):
            w.setEnabled(vlastni)
        self.sit.setEnabled(ek is not None)
        self.prevzit.setEnabled(vlastni)
        self.graf.nastav(ek)
        if self.rezim.currentData() == "doporucena":
            kde = self.pocitac or tr("neurčená platforma")
            self.poznamka.setText(tr("Doporučené pro {0}: {1}").format(kde, ekv.popis(ek)))
        elif ek is None:
            self.poznamka.setText(tr("Analýza čte nahrávku bez úprav."))
        else:
            self.poznamka.setText(ekv.popis(ek) or tr("Žádná úprava není nastavená."))

    def _radek(self, f, g):
        i = self.body.rowCount()
        self.body.insertRow(i)
        self.body.setItem(i, 0, QTableWidgetItem(f"{float(f):g}"))
        self.body.setItem(i, 1, QTableWidgetItem(f"{float(g):g}"))

    def _z_ovladacu(self):
        if self._plnim:
            return
        if self.rezim.currentData() != "vlastni":
            # síť jde zvolit i u doporučené (50 / 60 Hz podle země)
            self._vlastni.sit_hz = float(self.sit.currentData())
            self.graf.nastav(self._ukazovana())
            return
        body = []
        for i in range(self.body.rowCount()):
            try:
                f = float(self.body.item(i, 0).text().replace(",", "."))
                g = float(self.body.item(i, 1).text().replace(",", "."))
            except (AttributeError, ValueError):
                continue
            if f > 0:
                body.append([f, g])
        self._vlastni = Ekvalizace("vlastni", float(self.dolni.value()), float(self.horni.value()),
                                   self.brum.isChecked(), float(self.sit.currentData()), self.nasobku.value(),
                                   sorted(body))
        self.graf.nastav(self._vlastni)
        self.poznamka.setText(ekv.popis(self._vlastni) or tr("Žádná úprava není nastavená."))

    def _pridej_bod(self):
        self._radek(3000, 3)
        self._z_ovladacu()

    def _odeber_bod(self):
        i = self.body.currentRow()
        if i < 0:
            i = self.body.rowCount() - 1
        if i >= 0:
            self.body.removeRow(i)
            self._z_ovladacu()

    def _prevezmi(self):
        self._vlastni = dataclasses.replace(ekv.doporucena(self.pocitac), rezim="vlastni",
                                            sit_hz=float(self.sit.currentData()))
        self._zobraz()

    def hodnota(self) -> Ekvalizace:
        rezim = self.rezim.currentData()
        e = dataclasses.replace(self._vlastni, rezim=rezim)
        e.body = [list(b) for b in e.body]
        return e
