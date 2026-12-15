# HAM-clock

Hodiny zobrazují místní čas a české datum. Časové pásmo a synchronizaci času zajišťuje systém. Aplikace sama nepotřebuje internet.

## Instalace na Raspberry Pi OS Desktop s labwc

Rozbalte archiv na Raspberry Pi. Ve složce HAM-clock otevřete terminál a spusťte jako uživatel, pod kterým poběží hodiny.

```sh
sudo apt update
sudo apt install -y python3-tk fonts-dejavu-core
sh install.sh
python3 "$HOME/.local/share/ham-clock/clock.py"
```

Poslední příkaz hodiny rovnou ukáže. **Esc** je ukončí, **F11** přepíná mezi oknem a celou obrazovkou.

Pro start bez klávesnice nastavte v `sudo raspi-config` start do grafické plochy a automatické přihlášení uživatele do plochy (Desktop Autologin). Pro trvalé zobrazení vypněte zhasínání obrazovky (Screen Blanking). Restartujte pomocí `sudo reboot`. Automatické přihlášení umožní každému u zařízení přístup k danému účtu.

Instalátor přidává řádek do [autostartu labwc](https://www.raspberrypi.com/tutorials/how-to-use-a-raspberry-pi-in-kiosk-mode/). Raspberry Pi OS Lite bez grafické plochy není podporován. V jiném grafickém prostředí přidejte do jeho automatického spuštění příkaz `python3 "$HOME/.local/share/ham-clock/clock.py"` po instalaci.

## Úpravy

Po změně clock.py znovu spusťte `sh install.sh`. Pro vypnutí automatického startu odstraňte řádek končící na `# HAM-clock` ze souboru `~/.config/labwc/autostart`.

## Dotykové ovládání od verze 1.2.0

Klepnutím kamkoli na hodiny otevřete nabídku. Tlačítko **Zpět k hodinám** nebo klepnutí mimo nabídku ji skryje.

- **Aktualizovat** okamžitě zkontroluje GitHub a při dostupnosti novější verze ji nainstaluje. Výsledek se zobrazí pod datem.
- **Zavřít hodiny** po potvrzení ukončí aplikaci a ponechá Raspberry Pi zapnuté. Při dalším přihlášení se hodiny opět spustí.
- **Restartovat** a **Vypnout** vyžadují potvrzení. Volbou **Zrušit** se vrátíte k hodinám.

## Napájení Raspberry Pi

Tlačítka **Restartovat** a **Vypnout** ovládají celý počítač. Po potvrzení aplikace zavolá `systemctl reboot` nebo `systemctl poweroff` s právy přihlášeného uživatele. Před potvrzením uložte práci v ostatních aplikacích.

## Aktualizace

Pokud máte původní verzi, spusťte v naklonovaném repozitáři `git pull --ff-only` a `sh install.sh`. Ukončete původní hodiny klávesou Esc a spusťte instalovanou kopii příkazem `python3 "$HOME/.local/share/ham-clock/clock.py"`.

Instalovaná kopie po startu a každou hodinu kontroluje clock.py ve větvi main na GitHubu (Podly27/HAM-clock). Při vyšším čísle VERSION vyzkouší spuštění nové kopie ve skrytém okně, nahradí soubor a znovu spustí pouze hodiny. Bez internetu pokračuje v zobrazování času. Aktualizace důvěřují správci větve main a spouštějí jeho kód s právy uživatele. Místní úpravy instalované kopie se přepíšou.

Při vývoji spouštějte `python3 clock.py` přímo z repozitáře, kde jsou automatické aktualizace vypnuté. Při vydání zvyšte VERSION v clock.py. Nové závislosti a změny instalátoru je třeba instalovat ručně.
