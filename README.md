# HAM-clock

Hodiny zobrazují místní čas a české datum. Časové pásmo a synchronizaci času zajišťuje systém. Aplikace sama nepotřebuje internet.

## Instalace na Raspberry Pi OS Desktop s labwc

Rozbalte archiv na Raspberry Pi. Ve složce HAM-clock otevřete terminál a spusťte jako uživatel, pod kterým poběží hodiny.

```sh
sudo apt update
sudo apt install -y python3-tk fonts-dejavu-core
sh install.sh
python3 clock.py
```

Poslední příkaz hodiny rovnou ukáže. **Esc** je ukončí, **F11** přepíná mezi oknem a celou obrazovkou.

Pro start bez klávesnice nastavte v `sudo raspi-config` start do grafické plochy a automatické přihlášení uživatele do plochy (Desktop Autologin). Pro trvalé zobrazení vypněte zhasínání obrazovky (Screen Blanking). Restartujte pomocí `sudo reboot`. Automatické přihlášení umožní každému u zařízení přístup k danému účtu.

Instalátor přidává řádek do [autostartu labwc](https://www.raspberrypi.com/tutorials/how-to-use-a-raspberry-pi-in-kiosk-mode/). Raspberry Pi OS Lite bez grafické plochy není podporován. V jiném grafickém prostředí přidejte do jeho automatického spuštění příkaz `python3 "$HOME/.local/share/ham-clock/clock.py"` po instalaci.

## Úpravy

Po změně clock.py znovu spusťte `sh install.sh`. Pro vypnutí automatického startu odstraňte řádek končící na `# HAM-clock` ze souboru `~/.config/labwc/autostart`.
