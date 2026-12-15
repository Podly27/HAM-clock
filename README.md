# HAM-clock

Hodiny zobrazují místní čas a české datum. Časové pásmo a synchronizaci času zajišťuje systém. Aplikace sama nepotřebuje internet.

![HAM-clock na Raspberry Pi s analogovými hodinami pro New York, UTC a Londýn](docs/analog.png)

## Instalace na Raspberry Pi OS Desktop s labwc

Rozbalte archiv na Raspberry Pi. Ve složce HAM-clock otevřete terminál a spusťte jako uživatel, pod kterým poběží hodiny.

```sh
sudo apt update
sudo apt install -y python3-tk fonts-dejavu-core tzdata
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

Ve **Vzhled → Skiny** přepínejte šipkami mezi živými náhledy nebo klepněte na **Náhodný**. Volbu potvrdíte tlačítkem **Použít skin**. Každý skin zobrazuje místní čas a datum nahoře a UTC s vlastním datem dole.

- **SDR Aurora** má tyrkysové a fialové spektrum.
- **Retro 20 m** připomíná jantarově podsvícenou stupnici přijímače.
- **Zulu Station** kombinuje analogový ciferník a digitální čas UTC.
- **CW Midnight** zobrazuje výzvu CQ v Morseově abecedě.

Spektrum a stupnice jsou dekorativní. Aktivní skin se ukládá do `~/.config/ham-clock/skin.txt`. Pro přidání další barevné varianty stačí do `SKINS` v `clock.py` přidat jedinečný klíč, název, čtyři barvy a název motivu. Nové motivy se kreslí v `render_skin`. Galerie používá stejnou funkci jako hlavní obrazovka.

### Klasické hodiny

Volba **Vzhled → Klasické** umožňuje zobrazit 2 až 8 oken. Pro návrat ze skinu klepněte na zvýrazněný počet oken. Původní pásma, barvy a typy ciferníků se zachovají. Na začátku je vlevo New York a vpravo UTC.

Klepnutím na libovolné spodní okno otevřete mapu a nastavení daného okna.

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

- **Aktualizovat** okamžitě zkontroluje GitHub a při dostupnosti novější verze ji nainstaluje. Výsledek se zobrazí pod datem.
- **Zavřít hodiny** po potvrzení ukončí aplikaci a ponechá Raspberry Pi zapnuté. Při dalším přihlášení se hodiny opět spustí.
- **Restartovat** a **Vypnout** vyžadují potvrzení. Volbou **Zrušit** se vrátíte k hodinám.

## Napájení Raspberry Pi

Tlačítka **Restartovat** a **Vypnout** ovládají celý počítač. Po potvrzení aplikace zavolá `systemctl reboot` nebo `systemctl poweroff` s právy přihlášeného uživatele. Před potvrzením uložte práci v ostatních aplikacích.

## Aktualizace

Pokud máte původní verzi, spusťte v naklonovaném repozitáři `git pull --ff-only` a `sh install.sh`. Ukončete původní hodiny klávesou Esc a spusťte instalovanou kopii příkazem `python3 "$HOME/.local/share/ham-clock/clock.py"`.

Instalovaná kopie po startu a každou hodinu kontroluje clock.py ve větvi main na GitHubu (Podly27/HAM-clock). Při vyšším čísle VERSION vyzkouší spuštění nové kopie ve skrytém okně, nahradí soubor a znovu spustí pouze hodiny. Bez internetu pokračuje v zobrazování času. Aktualizace důvěřují správci větve main a spouštějí jeho kód s právy uživatele. Místní úpravy instalované kopie se přepíšou.

Při vývoji spouštějte `python3 clock.py` přímo z repozitáře, kde jsou automatické aktualizace vypnuté. Při vydání zvyšte VERSION v clock.py. Nové závislosti a změny instalátoru je třeba instalovat ručně.

## Mapová data

Podklad tvoří [Natural Earth 1:110m](https://www.naturalearthdata.com/downloads/110m-physical-vectors/110m-land/) (public domain). Hranice pásem pocházejí z [Timezone Boundary Builder](https://github.com/evansiroky/timezone-boundary-builder) přes timezonefinder 9.2.0, © [přispěvatelé OpenStreetMap](https://www.openstreetmap.org/copyright). Odvozená mřížka je dostupná pod [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) v proměnné GRID v clock.py (Base64, zlib, JSON s názvy pásem a indexy po řádcích, 760 × 300, 180° z. d. až 180° v. d., 85° s. š. až 65° j. š.). Mapu i výběr pásem lze používat offline.
