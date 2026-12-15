#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -c 'import tkinter' || {
    echo 'Doinstalujte Tk pomocí sudo apt install python3-tk' >&2
    exit 1
}
dest="$HOME/.local/share/ham-clock"
startup="$HOME/.config/labwc/autostart"
mkdir -p "$dest" "$(dirname "$startup")"
install -m 644 clock.py "$dest/clock.py"
line='python3 "$HOME/.local/share/ham-clock/clock.py" & # HAM-clock'
if ! grep -Fqx "$line" "$startup" 2>/dev/null; then
    printf '\n%s\n' "$line" >> "$startup"
fi
echo 'HAM-clock se spustí při dalším přihlášení do labwc.'
