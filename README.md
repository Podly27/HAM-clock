# HAM-clock

Hodiny zobrazují místní čas a české datum. Časové pásmo a synchronizaci času zajišťuje systém. Základní hodiny běží offline. Pro aktualizace, cluster a nová data počasí, HamQSL a ISS je potřeba internet.

![HAM-clock na Raspberry Pi s analogovými hodinami pro New York, UTC a Londýn](docs/analog.png)

## Galerie skinů

Klepnutím na náhled otevřete obrázek v rozlišení 800 × 480. Časy a spoty v galerii jsou ukázkové. Skiny najdete v nabídce **Vzhled → Skiny**.

<table>
  <tr>
    <td align="center"><a href="docs/skins/aurora.png"><img src="docs/skins/aurora.png" width="300" alt="SDR Aurora"></a><br><b>SDR Aurora</b></td>
    <td align="center"><a href="docs/skins/valve.png"><img src="docs/skins/valve.png" width="300" alt="Retro 20 m"></a><br><b>Retro 20 m</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/zulu.png"><img src="docs/skins/zulu.png" width="300" alt="Zulu Station"></a><br><b>Zulu Station</b></td>
    <td align="center"><a href="docs/skins/cw.png"><img src="docs/skins/cw.png" width="300" alt="CW Midnight"></a><br><b>CW Midnight</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/outdoor.png"><img src="docs/skins/outdoor.png" width="300" alt="Outdoor"></a><br><b>Outdoor</b></td>
    <td align="center"><a href="docs/skins/sota.png"><img src="docs/skins/sota.png" width="300" alt="SOTA · Vrcholy"></a><br><b>SOTA · Vrcholy</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/tota.png"><img src="docs/skins/tota.png" width="300" alt="TOTA · Rozhledny"></a><br><b>TOTA · Rozhledny</b></td>
    <td align="center"><a href="docs/skins/bota.png"><img src="docs/skins/bota.png" width="300" alt="BOTA · Bunkry"></a><br><b>BOTA · Bunkry</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/gma.png"><img src="docs/skins/gma.png" width="300" alt="GMA · Hory"></a><br><b>GMA · Hory</b></td>
    <td align="center"><a href="docs/skins/pota.png"><img src="docs/skins/pota.png" width="300" alt="POTA · Parky"></a><br><b>POTA · Parky</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/solar.png"><img src="docs/skins/solar.png" width="300" alt="Solar · Slunce"></a><br><b>Solar · Slunce</b></td>
    <td align="center"><a href="docs/skins/hf.png"><img src="docs/skins/hf.png" width="300" alt="HF · Šíření KV"></a><br><b>HF · Šíření KV</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/vhf.png"><img src="docs/skins/vhf.png" width="300" alt="VHF · Aurora"></a><br><b>VHF · Aurora</b></td>
    <td align="center"><a href="docs/skins/iss.png"><img src="docs/skins/iss.png" width="300" alt="ISS · Přelet"></a><br><b>ISS · Přelet</b></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/skins/weather.png"><img src="docs/skins/weather.png" width="300" alt="Počasí pro Prahu"></a><br><b>Počasí</b></td>
    <td align="center"><a href="docs/skins/camera.png"><img src="docs/skins/camera.png" width="300" alt="Webkamera ČHMÚ v Chebu"></a><br><b>Webkamera</b> · <a href="https://produkty.chmi.cz/webkamery/">ČHMÚ, Cheb</a></td>
  </tr>
</table>

Náhledy níže popsaných skinů zachycují stav z 15. prosince 2026. Data o sluneční aktivitě a šíření poskytl N0NBH na [HamQSL](https://www.hamqsl.com/solar.html). Náhled ISS používá ukázkový lokátor JO70 a orbitální data [CelesTrak](https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE).

## Instalace na Raspberry Pi OS Desktop s labwc

Rozbalte archiv na Raspberry Pi. Ve složce HAM-clock otevřete terminál a spusťte jako uživatel, pod kterým poběží hodiny.

```sh
sudo apt update
sudo apt install -y python3-tk python3-pil python3-gi packagekit fonts-dejavu-core tzdata
sh install.sh
python3 "$HOME/.local/share/ham-clock/clock.py"
```

Poslední příkaz hodiny rovnou ukáže. **Esc** je ukončí, **F11** přepíná mezi oknem a celou obrazovkou.

Pro start bez klávesnice nastavte v `sudo raspi-config` start do grafické plochy a automatické přihlášení uživatele do plochy (Desktop Autologin). Pro trvalé zobrazení vypněte zhasínání obrazovky (Screen Blanking). Restartujte pomocí `sudo reboot`. Automatické přihlášení umožní každému u zařízení přístup k danému účtu.

Instalátor přidává řádek do [autostartu labwc](https://www.raspberrypi.com/tutorials/how-to-use-a-raspberry-pi-in-kiosk-mode/). Raspberry Pi OS Lite bez grafické plochy není podporován. V jiném grafickém prostředí přidejte do jeho automatického spuštění příkaz `python3 "$HOME/.local/share/ham-clock/clock.py"` po instalaci.

## Úpravy

Po změně clock.py znovu spusťte `sh install.sh`. Pro vypnutí automatického startu odstraňte řádek končící na `# HAM-clock` ze souboru `~/.config/labwc/autostart`.

## Dotykové ovládání od verze 1.3.0

Horní čtvrtina displeje patří místnímu času a datu. Klepnutím na ni otevřete hlavní nabídku. V nabídce **Vzhled** vyberte klasické hodiny nebo jeden z radioamatérských skinů.

### Moje značka

V hlavní nabídce klepněte na **Moje značka**. Na dotykové klávesnici zadejte až 16 znaků (A–Z, číslice, lomítko, pomlčka a tečka) a klepněte na **Uložit**. Značka se zobrazí pod datem ve všech vzhledech. Pro odstranění zvolte **Vymazat** a **Uložit**. Volba **Zrušit** zachová původní značku. Značka se ukládá lokálně do `~/.config/ham-clock/callsign.txt`.

### Skiny

Ve **Vzhled → Skiny** přepínejte šipkami mezi živými náhledy. Pro pevnou volbu klepněte na **Použít skin**.

Tlačítko **Náhodný** ihned vybere skin a každou minutu ho vymění za jiný. ISS, Počasí a Webkamera se zapojí až po nastavení lokátoru, místa nebo kamery. Během práce v nabídce se skiny nemění. Po návratu na hlavní obrazovku začne nová minuta. Režim se zachová po restartu. Tlačítko **Zastavit** ponechá aktuální skin. Střídání ukončíte i volbou konkrétního skinu nebo klasického rozložení.

Každý skin zobrazuje místní čas a datum nahoře a UTC s vlastním datem dole.

- **SDR Aurora** má tyrkysové a fialové spektrum.
- **Retro 20 m** připomíná jantarově podsvícenou stupnici přijímače.
- **Zulu Station** kombinuje analogový ciferník a digitální čas UTC.
- **CW Midnight** zobrazuje výzvu CQ v Morseově abecedě.

Spektrum a stupnice jsou dekorativní. Aktivní skin se ukládá do `~/.config/ham-clock/skin.txt`. Pro přidání další barevné varianty stačí do `SKINS` v `clock.py` přidat jedinečný klíč, název, čtyři barvy a název motivu. Nové motivy se kreslí v `render_skin`. Galerie používá stejnou funkci jako hlavní obrazovka.

### Klasické hodiny

Volba **Vzhled → Klasické** umožňuje zobrazit 2 až 8 oken. Pro návrat ze skinu klepněte na zvýrazněný počet oken. Původní pásma, barvy a typy ciferníků se zachovají. Na začátku je vlevo New York a vpravo UTC.

Klepněte na spodní okno a vyberte **Hodiny**, **Cluster** nebo **Webkamera**. Každé okno má vlastní nastavení. Po klepnutí na **Hodiny** se otevře mapa.

- **Místní** a **UTC** nastaví čas přímo.
- Na mapě klepněte na oblast a vyberte město. První zvýrazněná volba odpovídá pásmu v místě dotyku, pokud je dostupné. Následují blízká města. Mapa je orientační, zejména u hranic a ostrovů. Přesné posuny včetně letního času počítá systémová databáze IANA.
- **Vzhled a barvy** nabízí digitální nebo analogové hodiny a šest rychlých barevných voleb. Pro vlastní odstín klepněte na **Celá paleta**. V barevném poli vyberte vodorovně odstín a svisle sytost. Spodním posuvníkem upravte světlost barvy. Náhled vpravo ukazuje vybraný ciferník a kód barvy. Klepněte na **Použít barvu**, nebo na **Zrušit** pro návrat bez změny. Každá volba se uloží a vrátí vás k hodinám. Pro další změnu znovu klepněte na okno.

Soubor `~/.config/ham-clock/layout.json` uchovává počet oken a nastavení všech osmi pozic, včetně momentálně skrytých. Nastavení přetrvá restart i aktualizaci.

### Jas displeje od verze 1.4.0

Klepněte na horní panel a vyberte **Jas displeje**. Posuvníky **Den** a **Noc** mají rozsah 5 až 100 %. Při tažení vidíte náhled. Po uvolnění se uloží obě hodnoty a použije se jas aktivního režimu.

- **Den** nebo **Noc** ponechá zvolený jas po celý den.
- **Auto** používá noční jas od 22.00 do 7.00 místního času a denní jas ve zbývající době.
- **Zesvětlit na 30 s při dotyku** dočasně zvýší jas na 100 %. Otevřením nastavení jasu se zesvětlení zruší.

Při první instalaci se aktuální jas nemění. Volby se ukládají do `~/.config/ham-clock/brightness.json`. Funkce vyžaduje zapisovatelné podsvícení Linuxu v `/sys/class/backlight`. Na ostatních displejích hodiny fungují bez regulace jasu.

### Další volby hlavní nabídky

- **Aktualizovat** okamžitě zkontroluje GitHub a při dostupnosti novější verze ji nainstaluje. Výsledek se zobrazí u tlačítka Aktualizovat.
- **Zavřít hodiny** po potvrzení ukončí aplikaci a ponechá Raspberry Pi zapnuté. Při dalším přihlášení se hodiny opět spustí.
- **Restartovat** a **Vypnout** vyžadují potvrzení. Volbou **Zrušit** se vrátíte k hodinám.

## Aktualizace Raspberry Pi OS

Klepněte na horní panel a uprostřed nabídky vyberte **Aktualizovat systém RPi**. Hodiny přes PackageKit obnoví seznam systémových balíčků. Pomocí tlačítek **Předchozí** a **Další** můžete seznam prohlédnout. **Nainstalovat vše** spustí instalaci všech nabídnutých aktualizací z důvěryhodných zdrojů. Tlačítko **Zrušit** se vrátí k hodinám bez instalace.

Pokud systém požádá o ověření, použijte systémový dialog. Během instalace ponechte Raspberry Pi zapnuté. Ovládání nabídky je do dokončení zablokované. Restart se nabízí samostatně a vyžaduje potvrzení. Funkce aktualizuje balíčky stávajícího vydání systému. Pro aktualizaci samotných hodin slouží tlačítko **Aktualizovat** s číslem verze.

## Napájení Raspberry Pi

Tlačítka **Restartovat** a **Vypnout** ovládají celý počítač. Po potvrzení aplikace zavolá `systemctl reboot` nebo `systemctl poweroff` s právy přihlášeného uživatele. Před potvrzením uložte práci v ostatních aplikacích.

## Aktualizace

Pokud máte původní verzi, spusťte v naklonovaném repozitáři `git pull --ff-only` a `sh install.sh`. Ukončete původní hodiny klávesou Esc a spusťte instalovanou kopii příkazem `python3 "$HOME/.local/share/ham-clock/clock.py"`.

Instalovaná kopie po startu a každou hodinu kontroluje clock.py ve větvi main na GitHubu (Podly27/HAM-clock). Při vyšším čísle VERSION vyzkouší spuštění nové kopie ve skrytém okně, nahradí soubor a znovu spustí pouze hodiny. Bez internetu pokračuje v zobrazování času. Aktualizace důvěřují správci větve main a spouštějí jeho kód s právy uživatele. Místní úpravy instalované kopie se přepíšou.

Při vývoji spouštějte `python3 clock.py` přímo z repozitáře, kde jsou automatické aktualizace vypnuté. Při vydání zvyšte VERSION v clock.py. Nové závislosti a změny instalátoru je třeba instalovat ručně.

## Webkamera

- Pro samostatný skin zvolte **Vzhled → Skiny → Webkamera → Použít skin**. Klepnutím na snímek se vrátíte k hledání.
- V klasickém zobrazení klepněte na konkrétní okno a vyberte **Webkamera**. Do každého okna lze přiřadit jinou kameru. Výběr samostatného skinu tím nezměníte.

Napište bez diakritiky název stanoviště nebo obce a klepněte na **Vyhledat**. Stanoviště s označením ČHMÚ můžete vybrat rovnou. Klepnutím na obec zobrazíte kamery do 100 km vzdušnou čarou od jejího středu seřazené podle vzdálenosti. Zkratka za názvem udává směr pohledu. Například S znamená sever a VSV východoseverovýchod.

Hodiny používají [katalog webkamer ČHMÚ](https://produkty.chmi.cz/webkamery/) v Česku. Název místa vyhledávají přes [Open-Meteo a GeoNames](https://open-meteo.com/en/docs/geocoding-api). API klíč nepotřebujete. Nastavení se ukládá do souborů `camera.json` a `camera-1.json` až `camera-8.json` v adresáři `~/.config/ham-clock`.

Hodiny kontrolují snímek viditelné kamery každých pět minut. Čas udává poslední změnu souboru na serveru v časovém pásmu Raspberry Pi. Při výpadku nebo stáří přes 20 minut se zobrazí upozornění. Bez knihovny Pillow či GdkPixbuf se použije zmenšený GIF náhled, který může být starší. Pro plné rozlišení na starších instalacích lze doinstalovat `sudo apt install python3-pil` a znovu spustit hodiny.

## Počasí

V nabídce **Vzhled → Skiny → Počasí** klepněte na **Použít skin**. Zadejte alespoň dvě písmena názvu místa bez diakritiky, klepněte na **Vyhledat** a vyberte výsledek podle oblasti, země a souřadnic. Klepnutím na předpověď můžete místo později změnit. **Zrušit** zachová původní volbu.

Horní panel ukazuje čas Raspberry Pi. Předpověď pro právě probíhající hodinu a dalších pět hodin používá časové pásmo vybraného místa. Velké údaje jsou modelovou předpovědí pro první zobrazenou hodinu. Srážky jsou úhrnem za hodinu. Při výpadku připojení se dostupná uložená předpověď označí jako starší. Vybraná obec a poslední údaje zůstávají v `~/.config/ham-clock/weather.json`.

Předpověď včetně ukázky pro Prahu pochází z [MET Norway – Locationforecast](https://api.met.no/weatherapi/locationforecast/2.0/documentation), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Hodiny používají vlastní ikony, české popisy a zaokrouhlené hodnoty. Data se obnovují podle platnosti odpovědi serveru. Zadaný název se při vyhledávání odešle do [Open-Meteo Geocoding](https://open-meteo.com/en/docs/geocoding-api) s daty [GeoNames](https://www.geonames.org/). MET Norway dostává souřadnice zvoleného místa zaokrouhlené na čtyři desetinná místa.

## Sluneční aktivita a šíření

V nabídce **Vzhled → Skiny** najdete tři pohledy na [data HamQSL od Paula Herrmana, N0NBH](https://www.hamqsl.com/solar.html).

- **Solar · Slunce** zobrazuje sluneční tok SFI, počet skvrn, rentgenové záření, rychlost slunečního větru, indexy A a K a údaj Bz.
- **HF · Šíření KV** porovnává odhad podmínek ve dne a v noci pro čtyři skupiny pásem od 80 do 10 metrů. Nejde o předpověď pro konkrétní místo.
- **VHF · Aurora** ukazuje stav polární záře na severní polokouli, sporadickou vrstvu E v Evropě a Severní Americe a geomagnetické podmínky. Kresba polární záře je dekorativní.

Všechny tři skiny sdílejí [XML kanál HamQSL](https://www.hamqsl.com/solarxml.php). Hodiny ho načítají při zobrazení skinu či náhledu nejvýše jednou za hodinu. Dole je čas vydání dat v UTC. Pomlčka znamená chybějící hodnotu. Pokud načtení selže nebo jsou údaje starší než čtyři hodiny, zobrazí se upozornění u posledních známých dat.

## ISS · Přelet

1. V nabídce **Vzhled → Skiny** vyberte **ISS · Přelet** a klepněte na **Použít skin**.
2. Zadejte svůj lokátor Maidenhead o 4, 6 nebo 8 znacích, například JO70 nebo JO70AA. Klávesnice nabízí jen platné znaky pro aktuální pozici.
3. Potvrďte tlačítkem **Použít ISS**. Dalším klepnutím na mapu můžete lokátor upravit. Ukládá se pouze místně do `~/.config/ham-clock/locator.txt`.

Červený bod označuje vypočtenou polohu ISS, žlutý střed vašeho lokátoru. Tmavší tečky ukazují uplynulých 45 minut dráhy, světlé následujících 45 minut. Hodiny hledají příští průchod nad geometrickým obzorem během 24 hodin. Ukazují odpočet a čas začátku v místním čase systému a UTC. Během přeletu ukazují zbývající čas do západu ISS. Výpočet nebere v úvahu kopce, budovy ani osvětlení stanice. Přelet tedy nemusí být viditelný pouhým okem.

Hodiny získávají orbitální elementy TLE pro NORAD 25544 z [CelesTrak](https://celestrak.org/NORAD/documentation/gp-data-formats.php) se záložním zdrojem [AMSAT](https://www.amsat.org/tle/current/nasabare.txt). Kontrolují je po čtyřech hodinách při zobrazení skinu či náhledu. Po neúspěchu zkusí stažení znovu za 15 minut. U dat starších než jeden den zobrazí upozornění a po třech dnech přestanou zobrazovat odhad. Pro přesnost je důležitý správně nastavený systémový čas.

Výpočty probíhají na Raspberry Pi pomocí kódu [python-sgp4 2.27](https://pypi.org/project/sgp4/2.27/) od Brandona Rhodese. Licence MIT je součástí clock.py. Mapový podklad pochází z Natural Earth. Žádné další balíčky se neinstalují.

## Outdoor cluster

V klasickém rozložení klepněte na spodní okno a zvolte **Cluster**. Pro návrat k hodinám klepněte na cluster, zvolte **Hodiny** a vyberte UTC, místní čas nebo město na mapě.

Ve **Vzhled → Skiny** je společný **Outdoor** s ilustrací tábořiště a pět samostatných skinů pro SOTA (vrchol), TOTA (rozhledna), BOTA (bunkr), GMA (horská anténa) a POTA (park). Zůstává místní čas, UTC, datum a případná vlastní značka.

### Filtr aktivit

Klepněte na spodní část outdoorového skinu nebo zvolte **Vzhled → Filtr aktivit**. V každé záložce lze vybrat více položek. Tlačítka **Vše** a **Žádné** mění právě otevřenou záložku. Před uložením vyberte alespoň jednu položku v každé záložce.

- **Aktivity** platí pro společný Outdoor a všechna klasická okna s clusterem. Samostatný skin vždy používá svou aktivitu.
- **BAND** vybírá pásma od 160 m po 23 cm včetně možnosti Jiné. Jde o orientační skupiny pro zobrazení spotů.
- **MODE** nabízí SSB (včetně USB/LSB), CW, DATA (například FT8, FT4, RTTY, PSK), FM, AM, DV a Jiné.

Výběr se kombinuje napříč záložkami a ukládá do `~/.config/ham-clock/activities.json`. Například zvolte SOTA a POTA, 20 m a 40 m, SSB a CW. Ve výpisu zůstává původní označení módu.

### Výpis a zdroje

Zobrazuje se nejnovější dostupný spot stanice v každé aktivitě za poslední dvě hodiny. Novější QRT skryje starší spot. Frekvence jsou v MHz, čas v UTC. U delších seznamů se stránky mění po 10 sekundách. Širší výpis ve skinu přidává referenci, pokud je dostupná. Vlajka je odhad z reference nebo prefixu značky. U neznámé země je otazník. Nejde o ověření, že stanice ještě vysílá.

Hodiny čtou veřejné zdroje pouze při zobrazení clusteru nebo jeho náhledu. Nic do clusteru nezapisují. Výchozí interval je 60 sekund, u TOTA a po chybě 120 sekund. Při výpadku zůstávají poslední dostupná data v paměti až do vypršení stáří spotu.

| Aktivita | Zdroj a omezení |
|---|---|
| SOTA | [SOTAwatch](https://api2.sota.org.uk/api/spots/100/all/all), posledních 100 hlášení |
| TOTA | [WWTOTA](https://wwtota.com/cluster/?lang=cs), veřejná HTML tabulka. Změny stránky mohou přerušit načítání. |
| BOTA | [WWBOTA](https://api.wwbota.net/), Bunkers on the Air |
| GMA | [SpottedHam](https://www.spottedham.com/ham-radio-spot-feed-api.php), hledání GMA nebo CQGMA v komentářích posledních 200 DX hlášení. Pokrytí je částečné. |
| POTA | [Parks on the Air](https://api.pota.app/spot/activator) |

Vlajky pocházejí z [flag-icons](https://github.com/lipis/flag-icons) 7.3.2. Licence MIT je přiložena u obrázků v clock.py.

## Mapová data

Podklad tvoří [Natural Earth 1:110m](https://www.naturalearthdata.com/downloads/110m-physical-vectors/110m-land/) (public domain). Hranice pásem pocházejí z [Timezone Boundary Builder](https://github.com/evansiroky/timezone-boundary-builder) přes timezonefinder 9.2.0, © [přispěvatelé OpenStreetMap](https://www.openstreetmap.org/copyright). Odvozená mřížka je dostupná pod [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) v proměnné GRID v clock.py (Base64, zlib, JSON s názvy pásem a indexy po řádcích, 760 × 300, 180° z. d. až 180° v. d., 85° s. š. až 65° j. š.). Mapu i výběr pásem lze používat offline.
