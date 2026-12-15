#!/usr/bin/env bash
# Instala o Bolhas no menu de aplicativos (e na Área de trabalho, se existir).
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ ! -x "$DIR/.venv/bin/python" ]; then
  python3 -m venv --system-site-packages "$DIR/.venv"
  "$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"
fi
APP="$HOME/.local/share/applications/bolhas.desktop"
mkdir -p "$(dirname "$APP")"
cat > "$APP" <<EOT
[Desktop Entry]
Type=Application
Name=Bolhas
Comment=Notas com grafo de bolinhas
Exec="$DIR/.venv/bin/python" "$DIR/desktop.py"
Icon=$DIR/static/icon.svg
Terminal=false
Categories=Office;Utility;
StartupWMClass=desktop.py
EOT
chmod +x "$APP"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
if [ -n "$DESK" ] && [ -d "$DESK" ]; then
  cp "$APP" "$DESK/bolhas.desktop"; chmod +x "$DESK/bolhas.desktop"
  gio set "$DESK/bolhas.desktop" metadata::trusted true 2>/dev/null || true
fi
echo "Bolhas instalado. Procure \"Bolhas\" no menu de aplicativos."
