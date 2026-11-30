SAKRA – a Swiss Army Knife for Retrogaming Archaeologists
=========================================================
Digitalizace a archivace audiokazet s programy pro staré počítače.
Verze 0.3.0 alpha 3 (0.3.0a3, 2026)
Autor: Jan Heřman, alias 72ka, 2026.
Vyrobeno pro potřeby Herního archivu (www.herniarchiv.cz).

Podrobný návod s obrázky: sakra/dokumenty/SAKRA-navod.pdf (v aplikaci Nápověda → Návod, F1).

Licence: program PolyForm Noncommercial 1.0.0 (LICENSE) – zdarma pro jakékoli nekomerční použití, autora je
třeba uvádět; návod a logo CC BY-NC 4.0 (LICENSE-CC-BY-NC-4.0.txt). Komerční použití jen s písemným souhlasem
autora: 2hp@seznam.cz. Podrobně NOTICE.txt, knihovny třetích stran THIRD-PARTY-NOTICES.txt.

Co umí
------
- Načte nahrávku strany kazety (WAV/FLAC, mono i stereo, 16/24 bit i 32 bit float, 44,1–96 kHz).
- Zeptá se, pro jaký počítač kazeta je (nebo Automaticky): ruční volba zpracuje kazetu rychleji, zkusí se jen
  dekodéry zvoleného počítače. Volba je v průvodci (krok Nahrávka), na pracovním stole (záhlaví Přehledu kazety,
  dialog při otevření nahrávky) a v pravidlech dávky; ukládá se s projektem.
- Ikony platforem (kreslené programem, sakra/gui/ikony.py) v průvodci, stromu, tabulce, detailu i dávkách.
- Najde programy, pozná platformu a dekóduje je:
    Ondra SPO 186 – Tesla ROM (MIKOS)   -> CSW (ověřeno proti vzorovému CSW) + BIN
    Ondra SPO 186 – ViLi ROM            -> TAP (JOndra) + BIN
    SAPI-1 – MIKOS                      -> CSW + TXT (text, BASIC) / BIN         podle sapi2wav
                                           (ověřeno na kazetě HH09588: bloky končí 10 00, kód 44h =
                                           konec textu, číslování bloků pokračuje přes soubory; DEMO.wav:
                                           nesymetrický slabý signál -> opakované čtení s plovoucím středem)
    PMD 85, Didaktik Alfa, Consul 2717  -> PTP (vč. nestandardních bloků) + BIN  podle pmd2ptp
    Maťo                                -> PTP s hlavičkou PMD 85 + BIN          podle matowav2ptp
    IQ 151 (standard i Komenium)        -> Intel HEX (pro emulátor a SD-ROM)     podle iq151kom2hex
                                           datové soubory Komenia bez zavaděče (jméno + data,
                                           hlavička se součty) -> BIN + TXT (čeština IQ 151 -> UTF-8)
    ZX Spectrum (standard i turbo)      -> TZX celého programu: zavaděč v BASICu + všechny další bloky
                                           (obrazovka, kód, bloky bez hlavičky, turbo s naměřeným časováním);
                                           TAP, když jsou všechny bloky standardní;
                                           PNG <jméno>_loading.png a <jméno>.png (po spuštění) – program se spustí
                                           v emulátoru Spectra 48K (balíček zx, bez okna): standardní bloky se
                                           nahrají rychle přes ROM, turbo se přehraje jako páska (pomalejší)
    ZX81 (ROM i FASTSAVER)              -> P                                     FASTSAVER podle zx81fastwav2p
    Commodore 64 / VIC-20               -> TAP v1 + PRG
    MSX                                 -> CAS
    BBC Micro / Acorn Electron          -> UEF + BIN
    Atari 8bit (standard 600 Bd)        -> CAS + XEX/BAS/BIN
    Atari 8bit Turbo 2000               -> CAS (bloky pwm*) + BIN
    Amstrad CPC                         -> CDT + BIN
    Sharp MZ-700/800                    -> MZF
    Oric (rychlý i pomalý záznam)       -> TAP
    Sord m5                            -> CAS (SORDM5) + BIN
    POTAS (ČSLA, VAAZ Brno; synchronní) -> BIN + TXT (texty EDIS, BASIC); kopie většinovým hlasováním
    ŠMS VÚVT Žilina (Kansas City 300 Bd) -> BIN (adresa není na pásce – bývá namluvená; kopie ověří/opraví)
    nerozpoznané úseky                  -> zvlášť se neukládají (jsou v původní nahrávce); platformu jde určit ručně
- Kontroluje součty bloků; poškozený blok zkusí přečíst znovu a opraví ho z jiné kopie na kazetě
  (Ondra, SAPI, PMD 85; C64 a Sharp mají každý blok na pásce dvakrát). Formáty bez součtu
  (MSX, ZX81, Oric) mají stav „bez součtu“ – úplnost je ověřená délkou a strukturou.
- Sord m5: čte hlavičku a datové bloky, ověřuje součty modulo 256; CAS zachová původní bloky,
  BIN obsahuje data bez hlaviček a výplně posledního bloku. Nesouvislé bloky E/F se uchovají v CAS,
  jejich úplnost se neurčuje a BIN se pro ně nevytváří. Turbozavaděče nejsou podporované.
- Metadata přesně podle vzoru Herního archivu (HH08518.xlsx): načtení i uložení Excelu,
  ručně vyplněné údaje se při nové analýze zachovají. Technické údaje na listu „SAKRA“.
- Archivní balíček (názvy anglicky): složka s inventárním číslem, v ní metadata_<inv>.xlsx, původní
  nahrávky stran beze změny, REPORT/ (report_<inv>.json, SHA1SUMS), SIDE_1/, SIDE_2/ s podsložkou pro
  každý program (formáty pro emulátor + PNG), PHOTOS/ (fotky kazety). Výřezy původní nahrávky se do
  složek programů nedávají (celá nahrávka je v kořeni). Volba „Clean WAV“ přidá <jméno>.wav = čistý
  signál poskládaný z přečtených dat se jmenovitým časováním (mono 16 bit, 22,05 kHz; při pulzech pod
  160 µs – Atari, POTAS, MSX 2400 Bd, ZX81 ROM, rychlá turba – 44,1 kHz), u všech platforem. Platformy bez
  formátu pro emulátor (POTAS, ŠMS VÚVT, datové soubory IQ 151) ho dostanou vždy.
  V průvodci se balíček standardně zabalí do jednoho souboru <inventární číslo>.7z (LZMA2, knihovna py7zr);
  volba „Zabalit balíček do jednoho souboru 7z“ v posledním kroku.

Tři režimy (přepínač nahoře)
---------------------------
Průvodce      šest kroků pro dobrovolníky: nahrávka, kazeta, platforma, programy, kontrola, uložení.
Pracovní stůl časová osa s vlnou, strom, tabulka podle vzoru, karta kazety, detail programu.
Dávky         fronta nahrávek (kazety se seskupí podle inventárního čísla), zpracování na pozadí,
              bezchybné rovnou do archivu, sporné ke kontrole; sledovaná složka; Excel se stejným
              inventárním číslem vedle nahrávek se načte jako metadata. Výběr víc kazet (Ctrl/Shift):
              Schválit, Zpracovat znovu, Exportovat vybrané, Odebrat z dávky (Delete), i v nabídce
              pravým tlačítkem; Restartovat dávku; Uložit/Načíst dávku (.sakra-davka: fronta, stavy,
              výsledky i pravidla).

Vzhled a jazyk (Soubor → Nastavení…, Ctrl+,)
--------------------------------------------
Barvy:  podle systému / světlé / tmavé.
Styl:   moderní (zaoblené panely, jantarová tlačítka, přepínač režimů jako segmenty) nebo klasický (Fusion).
        V moderním stylu jde zapnout vlastní záhlaví okna (tři barevné tečky místo rámu systému;
        velikost okna se pak mění úchytem vpravo dole nebo dvojklikem na záhlaví).
Jazyk:  čeština / angličtina (English); projeví se po restartu (aplikace ho nabídne). Výchozí podle jazyka
        systému. Excel podle vzoru zůstává česky, názvy v balíčku jsou anglicky.

Spuštění
--------
Windows: dvojklik na run.bat (potřebuje Python 3.11+, nejlépe s nástrojem uv).
Pozn.: PySide6 6.12.0 na Pythonu 3.11 při kreslení ubírá reference na None a aplikace spadne; pro
Python 3.11 se proto instaluje PySide6 < 6.12 (v pyproject.toml), od Pythonu 3.12 to nevadí.
Linux (Debian, Ubuntu): nejdřív systémové balíčky pro Python a Qt:
    sudo apt install python3 python3-venv libgl1 libegl1 libxkbcommon-x11-0 \
        libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libfontconfig1 alsa-utils
a pak ./run.sh (první spuštění založí .venv a stáhne závislosti, asi 100 MB).
Pro vývoj s uv (https://docs.astral.sh/uv/):
    uv sync
    uv run sakra                         grafická aplikace
    uv run sakra analyzuj "HH08518 (2)_44kHz.wav" --excel HH08518.xlsx --vystup D:\Archiv
    uv run sakra analyzuj "HH08518 (2)_44kHz.wav" --platforma "Ondra SPO 186"   jen dekodéry Ondry (rychlejší)
Testy:
    python -m unittest discover -s testy -t .

Přehrávání úseku (mezerník nebo ▶ Přehrát) nepotřebuje další knihovny: ve Windows vestavěný winsound,
v Linuxu pw-play, paplay nebo aplay (balík alsa-utils), na macOS afplay.

Sestavení pro pracovníky archivu (bez Pythonu)
----------------------------------------------
Windows: instalator\sestav_windows.bat -> dist\SAKRA\ (SAKRA.exe, sakra-cli.exe pro dávky)
         a s nainstalovaným Inno Setup 6 i dist\SAKRA-0.3.0a3-instalace.exe
         (nabídka Start, ikona na ploše, otevírání projektů .sakra dvojklikem).
Linux:   instalator/sestav_linux.sh -> dist/SAKRA/ (asi 190 MB)

Automatické sestavení na GitHubu (.github/workflows/sestaveni.yml, GitHub Actions):
  - každý push: testy na Linuxu a Windows,
  - značka verze: git tag v0.3.0a3 && git push origin v0.3.0a3
    -> testy, sestavení (Windows: instalátor + přenosný zip, Linux: tar.gz) a Release na GitHubu
       se soubory ke stažení; alpha/beta/rc verze se označí jako „pre-release“,
  - ručně: záložka Actions -> Sestavení -> Run workflow (soubory jsou u běhu jako „artifacts“).
  Verzi je třeba předem nastavit v sakra/__init__.py a pyproject.toml (stejně jako ve značce).

Ovládání (Pracovní stůl)
------------------------
- Otevřít nahrávku… – strana se pozná z názvu („(1)“, „(2)“, „strana B“, „-A“); lze vybrat obě najednou.
- Nastavení (Ctrl+,): Vzhled; Profily pracoviště (výchozí, přejmenovat, smazat, upravit, import/export JSON);
  Složky (kde hledat, kam ukládat, uložené analýzy; pamatovat si poslední složku ano/ne); Nastavení a data
  (kde je konfigurace: systém / vlastní soubor INI / přenosný sakra.ini vedle programu / proměnná
  SAKRA_NASTAVENI; export a import celého nastavení do JSON; mazání uložených analýz).
- Kanál (Auto / Levý / Pravý / L+P součet) a Polarita (Auto / Normální / Obrácená) v liště nahoře (pro zobrazenou stranu): po změně se strana
  analyzuje znovu, volba se uloží s projektem. Auto polarita při vadném bloku zkusí i obrácený signál.
  L+P sečte obě stopy srovnané o posun pravé proti levé (Posun P v µs, „auto“ = změřit); pomáhá u sešikmené
  hlavy a slabých nahrávek. „Zobrazit“ nad časovou osou kreslí vstup analýzy, levou, pravou stopu, součet
  nebo obě stopy pod sebou (jen zobrazení); bublina ukazuje změřený posun a shodu stop.
- Časová osa: kolečko = přiblížení, tažení = posun, klik = výběr programu, dvojklik = celá strana,
  mezerník = přehrát vybraný úsek. Při velkém přiblížení jsou vidět jednotlivé vzorky a přechody,
  poškozené bloky červeně.
- Ruční označení úseku (šum, hudba, řeč, tón): Shift + tažení na časové ose vybere úsek (nebo klikněte na
  program), pravé tlačítko → „Označit jako: šum / hudba / řeč“. Úsek se hned objeví v obsahu jako vlastní
  řádek (typ Audio; v balíčku zůstává jen v původní nahrávce). Rozpoznané programy se z výběru odečtou (i s rezervou
  1 s na zaváděcí tón), přeznačí se jen nerozpoznaná část; program se označí, jen když na něm leží celý
  výběr (klik na program). Nerozpoznané kusy v označeném úseku zmizí a analýza ho
  vynechá i při „Analyzovat znovu“ a po otevření projektu (uloží se s projektem). Na ose je šrafovaný
  s ✎. Pravé tlačítko nad ním → „Zrušit označení“ (úsek se vrátí jako nerozpoznaný, program v něm najde
  nová analýza). Totéž nabízí pravé tlačítko na záznamu v panelu Obsah kazety a v tabulce Obsah pásky
  (Označit jako… / Zrušit označení); Ctrl/Shift vybere víc záznamů najednou. Pravé tlačítko na řádku
  „Strana“ v Obsahu kazety označí celou stranu (programy zůstanou) nebo zruší všechna označení strany.
  Průvodce (krok Kontrola) má tlačítko „Označit všechny nerozpoznané jako šum“. Druh lze určit i u nerozpoznaného úseku v Průvodci (krok Platforma) a ve sloupci
  Platforma: „žádná data – šum / hudba / řeč“.
- Slabá místa signálu: nad vlnou čárky tam, kde úroveň v bloku klesne proti okolí (oranžová = slabé čtení
  pod 50 %, červená = výpadek pod 25 %, výpadek je i podbarvený); bublina nad čárkou ukáže úroveň a délku.
  Hodí se k nalezení místa pro ruční úpravu; ne každé slabé místo musí způsobit chybu.
- ✎ Ruční úprava (u programu s vadným blokem): přiblížení zůstane, pokud je pohled uvnitř vadného bloku;
  přibližte kolečkem na jednotlivé vzorky; levé tlačítko
  přidá přechod přes nulu přesně na místo kliknutí, pravé odebere nejbližší
  přechod (zákmit). Po každém kliknutí se blok znovu dekóduje a nad osou se ukáže, zda už sedí kontrolní
  součet; pak je blok „opraven“ (ruční úprava signálu +N/−M přechodů). „Hotovo“ úpravu uloží i tehdy,
  když součet ještě nesedí; přidané a odebrané přechody se ukládají do projektu (Strana.upravy_signalu)
  a po jeho otevření se znovu uplatní, takže jde v úpravě pokračovat. „Vrátit úpravy“ vrátí stav před
  úpravou. Rozdělanou úpravu je před otevřením jiné kazety, projektu či nahrávek, novou analýzou,
  přepnutím strany nebo zavřením okna nutné uložit, nebo zahodit (dotaz; Zrušit = zůstat v úpravě).
- Nahrát z magnetofonu (Soubor → Nahrát z magnetofonu…, Ctrl+R, nebo v Průvodci v kroku Nahrávka):
  strana kazety ze zvukového vstupu rovnou do WAV „<inventární číslo> (<strana>).wav“ (44,1/48/96 kHz,
  16/24 bitů nebo 32 bitů float, stereo/mono; po otevření vždy 32 bitů float, 48 kHz, stereo). Nejdřív „Sledovat úroveň“ (špičky do žluté; červená = přebuzeno, nahrát
  znovu), pak Nahrávat a pustit magnetofon. Po zastavení lze nahrát další stranu; „Otevřít v SAKRA“
  nahrávky zpracuje jako obvykle. Ladění hlavy (azimut) při sledování i nahrávání: histogram délek
  pulzů (oranžová hlavní špička; čím užší, tím lépe), rozptyl ±% s nejlepší dosaženou hodnotou a u sterea
  posun kanálů L/R v µs (zelená zóna kolem 0). Pusťte zaváděcí tón nebo data a šroubkem azimutu hledejte
  nejmenší rozptyl a posun nejblíž 0 µs. Zvukový vstup: knihovna sounddevice (PortAudio, ve Windows a macOS
  přibalené); na Linuxu bez libportaudio2 se použije parecord (pulseaudio-utils) nebo arecord (alsa-utils).
- Otáčky: sloupec v tabulce (mimo vzor) a JSON – kde na původní kazetě záznam začíná, v otáčkách
  navíjecí cívky od začátku pásky (konec strany C-60 ≈ 770). S dálkovým ovládáním změřené z pulzů cívky,
  jinak odhad z času (≈; tloušťka pásku podle délky strany).
- Dálkové ovládání magnetofonu (v dialogu Nahrát z magnetofonu): převodník SAKRA-MGF (Raspberry Pi Pico
  s optočleny na konektoru REMOTE, např. TASCAM 122 MKIII; schéma, součástky a firmware v hardware/magnetofon).
  Tlačítka mechaniky, stav a pulzy cívky; „Celá strana automaticky“ převine na začátek, nahraje a na konci
  pásky zastaví; vedle nahrávky .mgf.json s kalibrací polohy podle pulzů cívky. Na kazetu nahrávat neumí
  (ochrana archivních kazet). Bez hardwaru jde vyzkoušet se Simulátorem.
- Uložené analýzy: hotová analýza strany se ukládá (Linux ~/.cache/sakra/analyzy, Windows
  %LOCALAPPDATA%\SAKRA\cache\analyzy, nejvýš 4 GB, nejstarší se mažou), takže návrat ke kazetě z dávky
  nebo otevření projektu je okamžité. Po změně nahrávky, voleb (kanál, polarita, platforma, ručně
  označené úseky) nebo verze SAKRA se analyzuje znovu. Vymazání: Soubor → Nastavení → Uložené analýzy;
  proměnná SAKRA_CACHE = jiná složka, nebo 0 = neukládat.
- Karta kazety: datum digitalizace se navrhne podle nahrávky (u více stran nejstarší) – datum zapsané
  v souboru (BWF bext, RIFF INFO ICRD – rekordéry Zoom apod.), jinak datum v názvu (2025-02-20, 20250220,
  250220-153012), jinak čas změny souboru. V průvodci hned po přidání nahrávek (krok Kazeta je před
  analýzou). Ručně změněné datum se nepřepíše.
- Nová kazeta (Ctrl+N) zavře rozdělanou kazetu i uprostřed průvodce (průvodce začne od kroku 1, běžící
  analýza se zahodí); Otevřít nahrávku v průvodci založí novou kazetu s vybranými nahrávkami, otevřený
  projekt se do průvodce načte i s nahrávkami (bez opakování analýzy).
- Záznamy strany se nepřekrývají: programy navzájem (i stejné platformy – program roztažený přes cizí
  program mezi svými bloky prohrává, totéž místo přečtené dvakrát vyhraje kopie s více správnými bloky),
  nerozpoznané úseky se u programů oříznou, ruční označení nikdy nepřepíše jiný program (u řádku programu
  se označí právě ten program; starší překrývající se označení se při otevření oříznou).
- Smazat úsek (Delete ve stromu Obsah kazety / tabulce Obsah pásky, nabídka na časové ose): drobný kus
  šumu zmizí z obsahu a analýza ho vynechá; na ose zůstane šrafovaný „smazáno“ a jde vrátit. Druh
  „zaváděcí tón“ pro samotný pilotní tón (i krátký vadný „program“).
- Tabulka bloků v detailu: sloupec „Součet (pásek / spočteno)“ – kontrolní součet uložený na pásce
  a spočtený z přečtených dat (zeleně shoda, červeně rozdíl), u formátů s hlavičkou zvlášť hlavička a
  data (PMD 85, Maťo, Ondra ViLi, BBC/Acorn CRC-16, Amstrad CPC po segmentech). ZX81, Oric, ŠMS, POTAS
  a MSX kontrolní součet nemají („bez součtu“).
- Detail programu: údaje z hlaviček, části programu, náhled (ZX: výpis BASICu, nahrávací obrazovka,
  odkazem „Spustit v emulátoru“ i obrazovka po spuštění, začátek kódu; SAPI-1: text; ostatní: začátek dat hexadecimálně), bloky a opravy.
- Obsah pásky: sloupce jako ve vzoru; žlutě podbarvené vyplnila SAKRA, ostatní doplní člověk
  (rozbalovací seznamy podle komentářů vzoru, u Platformy i ruční určení nerozpoznaného úseku – včetně
  „žádná data (šum, řeč, hudba…)“: typ Audio, do balíčku se zvlášť neukládá).
- Přehled kazety: všechny strany, u sterea obě stopy (L/P), nezpracovaná stopa šedě.
- Kazeta: hlavička vzoru; „Profil pracoviště“ si pamatuje magnetofon, převodník, DI-box a autora
  (výchozí profil se předvyplní do každé nové kazety, i v dávkách; správa profilů: tlačítko Spravovat…);
  fotky kazety a obalu – ze souborů (Přidat fotky…) nebo z připojené kamery (Z kamery…: živý náhled,
  Vyfotit uloží „<inventární číslo> foto <n>.jpg“). Kamera potřebuje volitelný doplněk OpenCV
  (run.sh / run.bat ho instalují, jinak pip install opencv-python-headless nebo pip install -e ".[kamera]").
- Načíst z Excelu – převezme ručně vyplněné údaje (páruje se podle názvu programu).

Struktura
---------
sakra/jadro/        načtení zvuku, pulzy, Manchester, sériové rámce, datový model, celý postup analýzy
sakra/platformy/    zásuvné moduly platforem (nová platforma = nová třída v VSECHNY)
sakra/formaty/      CSW, TZX/CDT, TAP, PTP, PNG
sakra/metadata/     Excel podle vzoru (sablona.py = rozložení a nápovědy vzoru)
sakra/balicek.py    archivní balíček
sakra/gui/          okno aplikace (PySide6): průvodce, pracovní stůl, dávky, přehrávač
sakra/data/         logo (logo.png)
sakra/dokumenty/    návod v PDF (vytvoří ho navod/vytvor_navod.py, včetně snímků obrazovky)
instalator/         PyInstaller (sakra.spec), Inno Setup (sakra.iss), ikona, skripty sestavení
testy/              testy (syntetické nahrávky všech platforem + skutečné nahrávky HH08518 a RH07860)
obsolete/           původní samostatné převodníky J. Heřmana (PMD 85, Maťo, IQ 151, SAPI-1, ZX81) – vzor dekodérů,
                    licence MIT (obsolete/LICENSE)
