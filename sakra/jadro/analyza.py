"""Celý postup zpracování: nahrávka → pulzy → úseky → platforma → dekódování → záznamy."""
from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..platformy import VSECHNY, Kontext, dekodery, podle_id
from ..platformy.zx import sluc_programy
from . import audio, mezipamet, otacky
from . import ekvalizace as ekv
from .model import SMAZANO, Ekvalizace, Kazeta, RucniUsek, Soubor, Strana, UpravaSignalu, Zaznam
from .pulzy import Pulzy, Usek, najdi_pulzy, odeber_hranu, rozdel_na_useky, vloz_hranu

PRAH_SKORE = 0.55          # od jakého skóre histogramu se zkusí dekodér platformy
MIN_NEROZPOZNANO_S = 0.5   # kratší nerozpoznané úseky (lupnutí) se ignorují
SLOUCIT_MEZERU_S = 2.0     # nerozpoznané úseky blíž než tohle se spojí
DELKY_KAZET = [5, 6, 10, 12, 15, 20, 23, 30, 45, 60]   # minut na stranu


@dataclass
class Oblast:
    """Barevný úsek časové osy."""
    zacatek: float
    konec: float
    platforma: str | None       # id platformy nebo None = nerozpoznáno
    nazev: str = ""
    rucni: bool = False         # ručně označený úsek (nazev = druh: šum, hudba, řeč)


@dataclass
class VysledekStrany:
    strana: Strana
    nahravka: audio.Nahravka
    pulzy: Pulzy
    useky: list[Usek]
    soubory: list[Soubor] = field(default_factory=list)
    oblasti: list[Oblast] = field(default_factory=list)


def _je_audio(h: np.ndarray) -> bool:
    """Data mají délky pulzů soustředěné do několika hodnot; řeč a hudba ne."""
    celkem = h.sum()
    if not celkem:
        return True
    return float(np.sort(h)[-8:].sum() / celkem) < 0.55


KANALY = {"auto": None, "levy": 0, "pravy": 1, "soucet": audio.SOUCET}
CHYBY_DEKODERU: list[str] = []      # výjimky dekodérů (strana se přesto zpracuje bez nich) – pro protokol
POLARITY = ("auto", "normalni", "obracena")


def _hodnoceni(v: "VysledekStrany") -> tuple[int, int]:
    """Čím víc dobrých bloků a míň vadných, tím líp (pro výběr polarity)."""
    bloky = [b for s in v.soubory for b in s.bloky]
    return sum(b.ok for b in bloky), -sum(not b.ok for b in bloky)


def analyzuj_stranu(cesta: str | Path, cislo: int, prubeh=None, kanal: int | None = None,
                    volba_kanalu: str = "auto", polarita: str = "auto", platforma: str = "",
                    rucni_useky: list[RucniUsek] | None = None, posun_us: float | None = None,
                    ekvalizace: Ekvalizace | None = None) -> VysledekStrany:
    """`volba_kanalu` auto/levy/pravy (nebo přímo `kanal`), `polarita` auto/normalni/obracena.
    `platforma`: počítač, pro který je kazeta (POCITACE) – zkusí se jen jeho dekodéry;
    prázdná = automaticky všechny. `rucni_useky`: ručně označený šum/hudba/řeč – dekodéry je vynechají.
    `posun_us`: u kanálu „soucet“ posun P proti L (None = změřit).
    `ekvalizace`: úprava signálu před analýzou (už dopočítaná – ekvalizace.ucinna); None = bez úprav.
    Auto polarita: čte se normálně; zůstane-li vadný blok (nebo se nenajde nic), zkusí se i obrácený signál
    a ponechá se lepší výsledek."""
    pr = prubeh or (lambda x, t="": None)
    k = mezipamet.klic(cesta, cislo, kanal=kanal, volba_kanalu=volba_kanalu, polarita=polarita,
                       platforma=platforma, rucni_useky=rucni_useky,
                       posun_us=posun_us if volba_kanalu == "soucet" else None, ekvalizace=ekv.klic(ekvalizace))
    v = mezipamet.nacti(k)
    if v is not None:                       # stejná nahrávka a volby: hotový výsledek z mezipaměti
        otacky.doplnit(v.strana)            # i kalibrace z dálkového ovládání přidaná až po analýze
        pr(1.0, "Načteno z uložené analýzy")
        return v
    v = _analyzuj_stranu(cesta, cislo, pr, kanal, volba_kanalu, polarita, platforma, rucni_useky, posun_us,
                         ekvalizace)
    otacky.doplnit(v.strana)
    mezipamet.uloz(k, v)
    return v


def _analyzuj_stranu(cesta, cislo: int, pr, kanal, volba_kanalu: str, polarita: str, platforma: str,
                     rucni_useky, posun_us: float | None = None, ekvalizace: Ekvalizace | None = None
                     ) -> VysledekStrany:
    pr(0.0, "Načítám nahrávku")
    if kanal is None:
        kanal = KANALY.get(volba_kanalu)
    nahr = audio.nacti(cesta, kanal=kanal, prubeh=lambda x: pr((0.2 if ekvalizace else 0.25) * x, "Načítám nahrávku"),
                       posun_us=posun_us)
    if ekvalizace is not None:
        nahr.vzorky = ekv.aplikuj(nahr.vzorky, nahr.rate, ekvalizace,
                                  prubeh=lambda x: pr(0.2 + 0.05 * x, "Ekvalizace"))
    if nahr.kanaly == 1:
        volba_kanalu = "auto"
    obracena = polarita == "obracena"
    if obracena:
        nahr.vzorky = -nahr.vzorky
        nahr.obracena = True
    rucni = list(rucni_useky or [])
    v = _analyzuj_nahravku(nahr, cesta, cislo, lambda x, t="": pr(x if polarita != "auto" else 0.8 * x, t), platforma,
                           rucni)
    if polarita == "auto" and (any(not b.ok for s in v.soubory for b in s.bloky)
                               or (not v.soubory and any(z.nerozpoznano and z.typ != "Audio"
                                                         for z in v.strana.zaznamy))):
        obr = dataclasses.replace(nahr, vzorky=-nahr.vzorky, obracena=True)
        v2 = _analyzuj_nahravku(obr, cesta, cislo, lambda x, t="": pr(0.8 + 0.2 * x, "Obrácená polarita: " + t),
                                platforma, rucni)
        if _hodnoceni(v2) > _hodnoceni(v):
            v = v2
            obracena = True
    v.strana.volba_kanalu = volba_kanalu
    v.strana.posun_kanalu = posun_us if volba_kanalu == "soucet" else None
    v.strana.polarita = polarita
    v.strana.signal["polarita_obracena"] = obracena
    if ekvalizace is not None:
        v.strana.signal["ekvalizace"] = ekv.popis(ekvalizace)
    if nahr.kanaly > 1:                      # stereo: jak spolu stopy souhlasí (průhlednost volby kanálu)
        v.strana.signal["posun_kanalu_us"] = None if nahr.posun_us is None else round(nahr.posun_us, 1)
        v.strana.signal["korelace_kanalu"] = None if nahr.korelace is None else round(nahr.korelace, 3)
        if nahr.kanal == audio.SOUCET:
            v.strana.signal["posun_souctu_us"] = round(nahr.posun_souctu_us, 1)
    return v


def _analyzuj_nahravku(nahr, cesta, cislo: int, pr, platforma: str = "",
                       rucni: list[RucniUsek] | None = None) -> "VysledekStrany":
    pr(0.25, "Hledám pulzy")
    p = najdi_pulzy(nahr.vzorky, nahr.rate)
    vsechny_useky = rozdel_na_useky(p)
    useky = bez_rucnich(vsechny_useky, p, rucni or [])
    ktx = Kontext(nahr, p, cislo)
    soubory: list[Soubor] = []
    vybrane = dekodery(platforma)
    for i, pl in enumerate(vybrane):
        pr(0.3 + 0.6 * i / len(vybrane), f"Dekóduji: {pl.nazev}")
        kand = [u for u in useky if pl.skore(u, p.rate) >= PRAH_SKORE]
        if kand:
            try:
                soubory += [s for s in pl.dekoduj(ktx, kand) if any(b.ok for b in s.bloky)]
            except Exception as e:  # noqa: BLE001 – chyba jednoho dekodéru nesmí shodit celou stranu
                import traceback
                CHYBY_DEKODERU.append(f"{pl.nazev}: {type(e).__name__}: {e}")
                traceback.print_exc()
    soubory = _vyres_prekryvy(soubory)
    soubory = sluc_programy(soubory)        # Spectrum: zavaděč + další bloky = jeden program
    soubory = _vyres_prekryvy(soubory)      # programy se nesmí překrývat ani po sloučení
    soubory.sort(key=lambda s: s.zacatek)
    pr(0.92, "Sestavuji obsah")

    strana = Strana(cislo, str(Path(cesta)), nahr.delka, nahr.vzorkovani_popis, nahr.format_popis, nahr.kanal)
    oblasti = [Oblast(s.zacatek, s.konec, s.platforma, s.nazev) for s in soubory]
    nerozpoznane = _nerozpoznane(useky, soubory)
    oblasti += [Oblast(a, b, None, "audio" if audio_ else "") for a, b, audio_ in nerozpoznane]
    oblasti.sort(key=lambda o: o.zacatek)

    zaznamy = [_zaznam_ze_souboru(s) for s in soubory]
    zaznamy += [Zaznam(cas_od=round(a, 2), cas_do=round(b, 2), typ="Audio" if aud else "Data", platforma="" if aud else "?",
                       nazev="(zvukový záznam)" if aud else "(nerozpoznáno)", nerozpoznano=True)
                for a, b, aud in nerozpoznane]
    zaznamy.sort(key=lambda z: z.cas_od or 0)
    strana.zaznamy = zaznamy
    konec_signalu = max((u.konec for u in useky), default=0.0)
    strana.signal = {"useku": len(useky), "konec_signalu": round(konec_signalu, 2),
                     "rychlost": _median([s.info.get("rychlost") for s in soubory]),
                     "kanalu": nahr.kanaly, "polarita_obracena": False}
    strana.rucni_useky = list(rucni or [])
    v = VysledekStrany(strana, nahr, p, vsechny_useky, soubory, oblasti)
    if strana.rucni_useky:
        uplatni_rucni_useky(v)
    pr(1.0, "Hotovo")
    return v


# ---- ručně označené úseky (šum, hudba, řeč) ----

def _bez(a: float, b: float, rucni: list[RucniUsek]) -> list[tuple[float, float]]:
    """Úsek a..b bez ručně označených úseků (zbylé kusy)."""
    kusy = [(a, b)]
    for r in sorted(rucni, key=lambda r: r.zacatek):
        nove = []
        for x, y in kusy:
            if r.konec <= x or r.zacatek >= y:
                nove.append((x, y))
                continue
            if r.zacatek > x:
                nove.append((x, r.zacatek))
            if r.konec < y:
                nove.append((r.konec, y))
        kusy = nove
    return kusy


def _prekryti(a: float, b: float, rucni: list[RucniUsek]) -> float:
    return sum(max(0.0, min(b, r.konec) - max(a, r.zacatek)) for r in rucni)


def bez_rucnich(useky: list[Usek], p: Pulzy, rucni: list[RucniUsek]) -> list[Usek]:
    """Úseky pulzů bez ručně označených míst (dekodéry je pak nevidí); částečně zasažené se oříznou."""
    if not rucni:
        return useky
    casy = p.hrany / p.rate
    out = []
    for u in useky:
        for a, b in _bez(u.zacatek, u.konec, rucni):
            i0 = max(u.i0, int(np.searchsorted(casy, a)))
            i1 = min(u.i1, int(np.searchsorted(casy, b, side="right")) - 1)
            if i1 - i0 >= 2:
                out.append(Usek(i0, i1, float(casy[i0]), float(casy[i1]), u.histogram))
    return out


def uplatni_rucni_useky(v: VysledekStrany) -> None:
    """Promítne strana.rucni_useky do výsledku bez nové analýzy: programy ležící hlavně v označeném
    úseku zmizí, nerozpoznané úseky se spočítají znovu bez označených míst a každý označený úsek dostane
    vlastní řádek (typ Audio). Řádky s ručně vyplněnými údaji se zachovají (párují se podle času).
    Program v místě, kde se označení zrušilo, najde až nová analýza strany."""
    rucni: list[RucniUsek] = []
    for r in v.strana.rucni_useky:             # navzájem se nepřekrývají – pozdější označení vyhrává
        rucni = [RucniUsek(a, b, x.druh) for x in rucni for a, b in _odecti(x.zacatek, x.konec, [(r.zacatek, r.konec)])
                 if b - a >= 0.05] + [r]
    rucni.sort(key=lambda r: r.zacatek)
    v.soubory = [s for s in v.soubory if _prekryti(s.zacatek, s.konec, rucni) < 0.5 * (s.konec - s.zacatek)]
    nechane = {id(s) for s in v.soubory}
    # ruční úsek nesmí zasahovat do ponechaného programu (starší projekty) – ořízne se
    programy = [(s.zacatek, s.konec) for s in v.soubory]
    rucni = [RucniUsek(a, b, r.druh) for r in rucni for a, b in _odecti(r.zacatek, r.konec, programy) if b - a >= 0.05]
    v.strana.rucni_useky = rucni
    useky = bez_rucnich(v.useky, v.pulzy, rucni)
    nerozpoznane = _nerozpoznane(useky, v.soubory)
    stare = [z for z in v.strana.zaznamy if z.nerozpoznano and not z.rucni_usek]

    def stary(a: float, b: float) -> Zaznam | None:
        z = next((z for z in stare if abs((z.cas_od or 0) - a) < 0.05 and abs((z.cas_do or 0) - b) < 0.05), None)
        if z is not None:
            stare.remove(z)
        return z

    zaznamy = [z for z in v.strana.zaznamy if z.soubor is not None and id(z.soubor) in nechane]
    for a, b, aud in nerozpoznane:
        a, b = round(a, 2), round(b, 2)
        zaznamy.append(stary(a, b) or Zaznam(cas_od=a, cas_do=b, typ="Audio" if aud else "Data",
                                            platforma="" if aud else "?",
                                            nazev="(zvukový záznam)" if aud else "(nerozpoznáno)", nerozpoznano=True))
    puvodni_rucni = [z for z in v.strana.zaznamy if z.rucni_usek]
    for r in rucni:
        if r.druh == SMAZANO:              # smazaný úsek: žádný řádek, jen šrafování na ose (jde vrátit)
            continue
        a, b = round(r.zacatek, 2), round(r.konec, 2)
        z = next((z for z in puvodni_rucni if z.cas_od == a and z.cas_do == b and z.nazev == f"({r.druh})"), None)
        zaznamy.append(z or Zaznam(cas_od=a, cas_do=b, typ="Audio", platforma="", nazev=f"({r.druh})",
                                   nerozpoznano=True, rucni_usek=True))
    zaznamy.sort(key=lambda z: z.cas_od or 0)
    v.strana.zaznamy = zaznamy
    otacky.doplnit(v.strana)
    oblasti = [Oblast(s.zacatek, s.konec, s.platforma, s.nazev) for s in v.soubory]
    oblasti += [Oblast(a, b, None, "audio" if aud else "") for a, b, aud in nerozpoznane]
    oblasti += [Oblast(r.zacatek, r.konec, None, r.druh, rucni=True) for r in rucni]
    oblasti.sort(key=lambda o: o.zacatek)
    v.oblasti = oblasti


PRED_PROGRAMEM_S, ZA_PROGRAMEM_S = 1.0, 0.5    # rezerva kolem rozpoznaného programu (zaváděcí tón, doznění)


def oznac_usek_vysledku(v: VysledekStrany, od: float, do: float, druh: str, program: Soubor | None = None) -> None:
    """Ruční označení: rozpoznané programy (s rezervou na zaváděcí tón) se z označeného úseku odečtou, takže
    se přeznačí jen dosud nerozpoznaná část – jiný program se nikdy nepřepíše. `program` = označuje se právě
    tento program (klik na jeho řádek); bez něj, leží-li výběr celý na programu, označí se program s největším
    překryvem. Zrušení (druh "") platí pro celý úsek.
    Označuje-li se program, odečtou se ostatní programy jen svým rozsahem (bez rezervy): krátký útržek
    těsně u jiného programu (v jeho zaváděcím tónu) by jinak nešel označit ani smazat."""
    od, do = min(od, do), max(od, do)
    if not druh:
        oznac_usek(v.strana, od, do, "")
        return

    def kusy_bez(od, do, vyjma, rezerva=True):
        pred, za = (PRED_PROGRAMEM_S, ZA_PROGRAMEM_S) if rezerva else (0.0, 0.0)
        jine = [RucniUsek(s.zacatek_signalu - pred, s.konec + za, "") for s in v.soubory if s is not vyjma]
        return [(a, b) for a, b in _bez(od, do, jine) if b - a >= 0.05]

    if program is not None and program in v.soubory:
        kusy = kusy_bez(min(od, program.zacatek_signalu), max(do, program.konec), program, rezerva=False)
    else:
        kusy = kusy_bez(od, do, None)
        if not kusy:                   # výběr leží celý na programu (rezervě): označit ten program
            cil = max(v.soubory, key=lambda s: min(do, s.konec) - max(od, s.zacatek), default=None)
            if cil is not None and min(do, cil.konec) > max(od, cil.zacatek):
                kusy = kusy_bez(cil.zacatek_signalu, cil.konec, cil, rezerva=False)
    for a, b in kusy:
        oznac_usek(v.strana, a, b, druh)


def oznac_usek(strana: Strana, od: float, do: float, druh: str) -> None:
    """Ručně označí úsek od..do jako šum/hudbu/řeč (překryté dřívější označení se ořízne).
    Prázdný druh = zrušit označení v úseku od..do."""
    od, do = min(od, do), max(od, do)
    nove: list[RucniUsek] = []
    for r in strana.rucni_useky:
        for a, b in _bez(r.zacatek, r.konec, [RucniUsek(od, do, "")]):
            if b - a >= 0.05:
                nove.append(RucniUsek(a, b, r.druh))
    if druh:
        nove.append(RucniUsek(od, do, druh))
    strana.rucni_useky = sorted(nove, key=lambda r: r.zacatek)


def _median(h):
    h = [x for x in h if x]
    return round(float(np.median(h)), 3) if h else None


PREKRYV_S = 0.3      # větší překryv dvou programů = čtou totéž místo (nebo je jeden roztažený přes druhý)


def _vyres_prekryvy(soubory: list[Soubor]) -> list[Soubor]:
    """Programy na pásce jdou za sebou – překrývat se nesmí (ani u stejné platformy). Program, mezi jehož bloky
    leží celý jiný program, je roztažený přes cizí místo (bloky z různých konců pásky) a prohrává; jinak
    (totéž místo přečtené dvakrát) zůstane ten s více správnými bloky, pak víc správných bajtů, pak kratší.
    Za překryv se bere přesah nad PREKRYV_S, u krátkého útržku i menší – aspoň polovina jeho délky."""
    def bajtu(s: Soubor) -> int:
        return sum(len(b.data) for b in s.bloky if b.ok)

    def uvnitr(s: Soubor) -> int:
        """Kolik cizích programů leží celých v mezerách mezi bloky programu s (ne na jeho blocích);
        útržek proti s zanedbatelný (falešně přečtený kousek v pauze) se nepočítá."""
        mezery = [(a.konec, b.zacatek) for a, b in zip(s.bloky, s.bloky[1:]) if b.zacatek - a.konec > PREKRYV_S]
        return sum(1 for o in soubory if o is not s and bajtu(o) * 4 >= bajtu(s)
                   and any(x - PREKRYV_S <= o.zacatek and o.konec <= y + PREKRYV_S for x, y in mezery))

    def prekryti(s: Soubor, o: Soubor) -> bool:
        pres = min(s.konec, o.konec) - max(s.zacatek, o.zacatek)
        return pres > min(PREKRYV_S, 0.5 * min(s.konec - s.zacatek, o.konec - o.zacatek))

    def skore(s: Soubor):
        return (-uvnitr(s), sum(b.ok for b in s.bloky), sum(len(b.data) for b in s.bloky if b.ok),
                -(s.konec - s.zacatek))

    out: list[Soubor] = []
    for s in sorted(soubory, key=skore, reverse=True):
        if any(prekryti(s, o) for o in out):
            continue
        out.append(s)
    return sorted(out, key=lambda s: s.zacatek)


def _odecti(a: float, b: float, intervaly) -> list[tuple[float, float]]:
    """Interval a..b bez intervalů [(od, do)] – zbylé kusy."""
    return _bez(a, b, [RucniUsek(x, y, "") for x, y in intervaly])


def _nerozpoznane(useky: list[Usek], soubory: list[Soubor]) -> list[tuple[float, float, bool]]:
    """Úseky signálu, které nepatří žádnému programu. Úsek zasažený programem se ořízne (nikdy nepřesahuje
    do programu ani jeho rezervy); úsek pokrytý programem z víc než 80 % se zahodí (zbytek zaváděcího tónu)."""
    # zacatek_signalu: i synchronizační nosná před prvním blokem (Sord M5) patří k programu
    kryto = [(s.zacatek_signalu - PRED_PROGRAMEM_S, s.konec + ZA_PROGRAMEM_S) for s in soubory]
    kusy: list[tuple[float, float, Usek]] = []
    for u in useky:
        kryte = sum(max(0.0, min(b, u.konec) - max(a, u.zacatek)) for a, b in kryto)
        if kryte > 0.8 * u.delka:
            continue
        kusy += [(x, y, u) for x, y in _odecti(u.zacatek, u.konec, kryto)]
    out: list[list] = []
    for x, y, u in sorted(kusy, key=lambda k: k[0]):
        if out and x - out[-1][1] < SLOUCIT_MEZERU_S and not any(a < x and out[-1][1] < b for a, b in kryto):
            out[-1][1] = max(out[-1][1], y)
            if out[-1][3] is not u:
                out[-1][2] = out[-1][2] + u.histogram
                out[-1][3] = u
        else:
            out.append([x, y, u.histogram.copy(), u])
    return [(a, b, _je_audio(h)) for a, b, h, _ in out if b - a >= MIN_NEROZPOZNANO_S]


def _zaznam_ze_souboru(s: Soubor) -> Zaznam:
    pl = podle_id(s.platforma)
    z = Zaznam(cas_od=round(s.zacatek, 2), cas_do=round(s.konec, 2), typ="Data",
               platforma=pl.nazev if pl else s.platforma, nazev=s.nazev, turbo=pl.turbo(s) if pl else "",
               nazev_bloku=s.nazev_bloku, typ_bloku=s.typ_bloku, soubor=s)
    obnov_navrhy(z)
    return z


def _rozsahy(cisla: list[int]) -> list[str]:
    """[1, 2, 3, 5, 7, 8] -> ["1–3", "5", "7–8"]."""
    out: list[str] = []
    for c in sorted(set(cisla)):
        if out and out[-1][1] == c - 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return [f"{a}–{b}" if b > a else str(a) for a, b in out]


def popis_stavu(s: Soubor) -> str:
    """Krátký technický popis pro poznámku a protokol."""
    casti = []
    vadne = [b for b in s.bloky if not b.ok]
    if s.chybi:
        casti.append("chybí blok " + ", ".join(map(str, s.chybi)))
    if vadne:
        casti.append("poškozený blok " + ", ".join(str(b.cislo) if b.cislo is not None else f"v {b.zacatek:.1f} s"
                                                   for b in vadne))
    # stejná oprava víc bloků jednou: „bloky 1–8, 10: opakované čtení (…)“
    skupiny: dict[str, list] = {}
    for b in s.bloky:
        if b.oprava:
            skupiny.setdefault(b.oprava, []).append(b)
    opr = []
    for text, bl in skupiny.items():
        cisla = [b.cislo for b in bl if b.cislo is not None]
        kde = _rozsahy(cisla) + [f"v {b.zacatek:.1f} s" for b in bl if b.cislo is None]
        opr.append(f"{'blok' if len(bl) == 1 else 'bloky'} {', '.join(kde)}: {text}")
    if opr:
        casti.append("; ".join(opr))
    if not s.kompletni and not s.chybi and not vadne:
        casti.append("neúplný soubor (chybí hlavička nebo konec)")
    return "; ".join(casti)


def obnov_navrhy(z: Zaznam) -> None:
    """Návrhy hodnot podle dekódování; co už člověk vyplnil, se nepřepisuje."""
    s = z.soubor
    if s is None:
        return
    if not z.funkcni_orig and (not s.ok or s.opraveno):
        z.funkcni_orig = "Audio"
    stav = popis_stavu(s)
    puvodni = [p for p in z.poznamky.split(" | ") if p and not p.startswith("SAKRA:")]
    z.poznamky = " | ".join(puvodni + ([f"SAKRA: {stav}"] if stav else []))


def oprav_kopiemi(vysledky: list[VysledekStrany]) -> None:
    """Oprava poškozených souborů z jiných kopií na téže kazetě (i z druhé strany)."""
    vse = [(v.strana.cislo, s) for v in vysledky for s in v.soubory]
    for pl in VSECHNY:
        pl.sluc_kopie(vse)
    for v in vysledky:
        for z in v.strana.zaznamy:
            if z.soubor is not None:
                obnov_navrhy(z)


# ---- ruční úprava signálu: opakované dekódování jednoho bloku ----

# platforma souboru -> moduly, které ho dekódují (některé platformy jen přeřazují soubory jiného modulu)
DEKODERY = {"sapi1-mikos": ["ondra-tesla"], "acorn": ["msx"], "atari-t2k": ["zx-turbo"], "cpc": ["zx-turbo"],
            "zx-rom": ["zx-rom", "zx-turbo"], "zx-turbo": ["zx-rom", "zx-turbo"]}


class _KontextBezCteni(Kontext):
    """Při ruční úpravě se blok nesmí „opravit“ opakovaným čtením původní nahrávky."""

    def precti_znovu(self, zacatek, konec, rel, stred_us=None):
        return Pulzy(self.pulzy.rate, np.zeros(0, np.int64), np.zeros(0, np.int8))


def znovu_dekoduj_blok(v: VysledekStrany, s: Soubor, b) -> object | None:
    """Dekóduje okolí bloku z (upravených) pulzů strany a vrátí blok na stejném místě, nebo None."""
    p = v.pulzy
    # konec poškozeného bloku bývá zapsaný jen po místo chyby – vezme se celý úsek nahrávky (mezi pauzami)
    od, do = b.zacatek - 1.0, b.konec + 0.5
    for u in v.useky:
        if u.zacatek < b.konec and b.zacatek < u.konec:
            od, do = min(od, u.zacatek - 0.05), max(do, u.konec + 0.05)
    a, c = np.searchsorted(p.hrany, [od * p.rate, do * p.rate])
    kus = Pulzy(p.rate, p.hrany[a:c], p.urovne[a:c], p.posun)
    useky = rozdel_na_useky(kus)
    if not useky:
        return None
    ktx = _KontextBezCteni(v.nahravka, kus, v.strana.cislo)
    kandidati = []
    for pid in DEKODERY.get(s.platforma, [s.platforma]):
        pl = podle_id(pid)
        if pl is None:
            continue
        for f in pl.dekoduj(ktx, useky):
            for nb in f.bloky:
                prekryv = min(nb.konec, b.konec) - max(nb.zacatek, b.zacatek)
                if prekryv > 0.5 * (b.konec - b.zacatek) and (b.cislo is None or nb.cislo in (None, b.cislo)):
                    kandidati.append(nb)
    if not kandidati:
        return None
    return max(kandidati, key=lambda x: (x.ok, -len(x.chybne_bajty), -abs(x.zacatek - b.zacatek)))


def popis_upravy(u: UpravaSignalu, ok: bool) -> str:
    """Text opravy bloku po ruční úpravě (data česky)."""
    return f"ruční úprava signálu (+{len(u.pridane)}/−{len(u.odebrane)} přechodů" + (")" if ok else ", součet nesedí)")


def uprav_pulzy(p: Pulzy, u: UpravaSignalu) -> Pulzy:
    """Přechody úpravy do pulzů: odebrané (původní) pryč, přidané dovnitř. Pořadí nevadí – každá změna
    jen obrátí úrovně za sebou."""
    for x in u.odebrane:
        i = int(np.searchsorted(p.hrany, x))
        if i < len(p.hrany) and int(p.hrany[i]) == x:
            p = odeber_hranu(p, i)
    for x in u.pridane:
        p = vloz_hranu(p, x)
    return p


def blok_upravy(v: VysledekStrany, u: UpravaSignalu):
    """(program, blok) z výsledku strany, ke kterému úprava patří (podle polohy a čísla bloku), nebo None."""
    nejlepsi = None
    for s in v.soubory:
        for b in s.bloky:
            prekryv = min(b.konec, u.konec) - max(b.zacatek, u.zacatek)
            if prekryv > 0.5 * (u.konec - u.zacatek) and (u.cislo is None or b.cislo in (None, u.cislo)):
                if nejlepsi is None or prekryv > nejlepsi[0]:
                    nejlepsi = (prekryv, s, b)
    return nejlepsi[1:] if nejlepsi else None


def uplatni_upravy_signalu(v: VysledekStrany, upravy: list[UpravaSignalu]) -> int:
    """Po nové analýze (např. po otevření projektu) znovu provede uložené ruční úpravy: přechody do pulzů,
    blok se z nich přečte stejně jako při úpravě v aplikaci. Vrací počet bloků, na které se úprava uplatnila."""
    if not upravy:
        return 0
    for u in upravy:
        v.pulzy = uprav_pulzy(v.pulzy, u)
    hotovo = 0
    for u in upravy:
        cil = blok_upravy(v, u)
        if cil is None:
            continue
        s, b = cil
        nb = znovu_dekoduj_blok(v, s, b)
        if nb is None:
            continue
        nb.oprava = popis_upravy(u, nb.ok)
        s.bloky[s.bloky.index(b)] = nb
        pl = podle_id(s.platforma)
        if pl is not None and hasattr(pl, "dokonci"):
            pl.dokonci(s)
        for z in v.strana.zaznamy:
            if z.soubor is s:
                obnov_navrhy(z)
        hotovo += 1
    v.strana.upravy_signalu = [UpravaSignalu(u.zacatek, u.konec, u.cislo, list(u.pridane), list(u.odebrane))
                               for u in upravy]
    return hotovo


def delka_strany_text(vysledky: list[VysledekStrany]) -> str:
    konec = max((v.strana.signal.get("konec_signalu", 0) for v in vysledky), default=0) / 60
    for m in DELKY_KAZET:
        if konec <= m:
            return f"{m} minut"
    return f"{int(np.ceil(konec))} minut"


def doplnit_kazetu(kazeta: Kazeta, vysledky: list[VysledekStrany]) -> None:
    """Vloží výsledky stran do kazety a doplní automatická pole hlavičky."""
    for v in vysledky:
        stara = next((s for s in kazeta.strany if s.cislo == v.strana.cislo), None)
        if stara is not None:
            prenes_rucni(stara, v.strana)
            kazeta.strany.remove(stara)
        kazeta.strany.append(v.strana)
    kazeta.strany.sort(key=lambda s: s.cislo)
    if vysledky:
        n = vysledky[0].nahravka
        if kazeta.digitalizace.datum is None:     # návrh: kdy vznikla nahrávka (ne dnešek)
            kazeta.digitalizace.datum = datum_nahravky([v.strana.nahravka for v in vysledky])
        kazeta.digitalizace.vzorkovani = kazeta.digitalizace.vzorkovani or n.vzorkovani_popis
        kazeta.digitalizace.format = kazeta.digitalizace.format or n.format_popis
        if not kazeta.inventar.delka_strany:
            kazeta.inventar.delka_strany = delka_strany_text(vysledky)


def datum_nahravky(cesty) -> "dt.date | None":
    """Datum digitalizace podle souborů nahrávek (nejstarší strana), None bez souborů. Viz datum_souboru."""
    dny = [d for d in (datum_souboru(c) for c in cesty) if d is not None]
    return min(dny) if dny else None


_DATUM_V_NAZVU = (
    re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"),   # 2025-02-20, 20250220
    re.compile(r"(?<!\d)(\d\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[-_]\d{6}(?!\d)"),             # rekordér: 250220-153012
)


def datum_souboru(cesta) -> "dt.date | None":
    """Kdy nahrávka vznikla: datum zapsané v souboru (BWF bext OriginationDate, RIFF INFO ICRD – zapisují
    ho rekordéry jako Zoom), jinak datum v názvu souboru, jinak čas změny souboru (u Windows i čas
    vytvoření, je-li starší). Kopírování nebo stažení čas změny často přepíše na dnešek – proto až nakonec."""
    import datetime as dt
    try:
        c = Path(cesta)
        st = c.stat()
    except (OSError, TypeError):
        return None
    dnes = dt.date.today()
    platne = lambda d: d if d is not None and dt.date(1980, 1, 1) <= d <= dnes else None   # noqa: E731
    d = platne(_datum_z_riff(c))
    if d:
        return d
    for vzor in _DATUM_V_NAZVU:
        m = vzor.search(c.stem)
        if m:
            r, mes, den = (int(x) for x in m.groups())
            try:
                d = platne(dt.date(r if r > 99 else 2000 + r, mes, den))
            except ValueError:
                d = None
            if d:
                return d
    cas = min([st.st_mtime] + ([st.st_birthtime] if getattr(st, "st_birthtime", None) else []))
    return dt.date.fromtimestamp(cas)


def _datum_z_riff(c: Path) -> "dt.date | None":
    """Datum z hlaviček WAV: bext (BWF) OriginationDate nebo LIST/INFO ICRD; bez čtení zvukových dat."""
    import datetime as dt
    import struct

    def datum(text: bytes):
        m = re.search(rb"((?:19|20)\d\d)[-:/.](\d\d)[-:/.](\d\d)", text)
        if m:
            try:
                return dt.date(*(int(x) for x in m.groups()))
            except ValueError:
                return None
        return None

    try:
        with open(c, "rb") as f:
            hlav = f.read(12)
            if len(hlav) < 12 or hlav[:4] not in (b"RIFF", b"RF64") or hlav[8:12] != b"WAVE":
                return None
            konec = f.seek(0, 2)
            pos = 12
            while pos + 8 <= konec:
                f.seek(pos)
                id_, n = struct.unpack("<4sI", f.read(8))
                if id_ == b"bext" and n >= 330:
                    d = datum(f.read(330)[320:330])
                    if d:
                        return d
                elif id_ == b"LIST" and n <= 1 << 20:
                    obsah = f.read(n)
                    i = obsah.find(b"ICRD")
                    if obsah[:4] == b"INFO" and i >= 0:
                        d = datum(obsah[i + 8:i + 8 + struct.unpack("<I", obsah[i + 4:i + 8])[0]])
                        if d:
                            return d
                elif id_ == b"data" and n == 0xFFFFFFFF:       # RF64 bez ds64 velikosti – dál nečíst
                    return None
                pos += 8 + n + (n & 1)
    except (OSError, struct.error):
        return None
    return None


def _klic_nazvu(s: str) -> str:
    """Název pro porovnání: bez rozsahu adres „<1000-3FFF>“, jen písmena a číslice."""
    s = s.split("<")[0]
    return "".join(c for c in s.upper() if c.isalnum())


def prenes_rucni(stara: Strana, nova: Strana) -> None:
    """Při opakované analýze (nebo po načtení Excelu) zachová ručně vyplněná pole.

    Řádky se párují podle názvu; z více stejných se vezme časově nejbližší (do 60 s).
    """
    volne = list(stara.zaznamy)
    for z in nova.zaznamy:
        if z.nerozpoznano:
            # nerozpoznaný úsek: ruční platforma nebo „žádná data“ podle polohy na pásce
            s = next((s for s in volne if s.nerozpoznano and s.rucni_usek == z.rucni_usek
                      and s.cas_od is not None and z.cas_od is not None
                      and abs(s.cas_od - z.cas_od) < 2.0 and abs((s.cas_do or 0) - (z.cas_do or 0)) < 4.0), None)
            if s is not None:
                volne.remove(s)
                z.typ, z.platforma, z.nazev = s.typ, s.platforma, s.nazev
                for pole in ("obsah", "poznamky", "zvyrazneni"):
                    if getattr(s, pole):
                        setattr(z, pole, getattr(s, pole))
            continue
        k = _klic_nazvu(z.nazev)
        kandidati = [s for s in volne if k and (_klic_nazvu(s.nazev) == k or _klic_nazvu(s.nazev_bloku) == k
                                                 or (_klic_nazvu(s.nazev).startswith(k) and len(k) >= 6))]
        if z.cas_od is not None:
            kandidati = [s for s in kandidati if s.cas_od is None or abs(s.cas_od - z.cas_od) < 60]
            kandidati.sort(key=lambda s: abs((s.cas_od if s.cas_od is not None else 1e9) - z.cas_od))
        if not kandidati:
            continue
        s = kandidati[0]
        volne.remove(s)
        for pole in ("obsah", "funkcni_orig", "funkcni_edit", "turbo", "zvyrazneni"):
            if getattr(s, pole):
                setattr(z, pole, getattr(s, pole))
        rucni = [p for p in s.poznamky.split(" | ") if p and not p.startswith("SAKRA:")]
        if rucni:
            z.poznamky = " | ".join(rucni + [p for p in z.poznamky.split(" | ") if p.startswith("SAKRA:")])
        if s.nazev:
            z.nazev = s.nazev
