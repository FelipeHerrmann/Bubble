#!/usr/bin/env bash
# Instala o Bubble no menu de aplicativos (e na Área de trabalho, se existir).
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ ! -x "$DIR/.venv/bin/python" ]; then
  python3 -m venv --system-site-packages "$DIR/.venv"
  "$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"
fi
APPS="$HOME/.local/share/applications"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
# Remove os atalhos do nome antigo (Bolhas)
rm -f "$APPS/bolhas.desktop"
[ -n "$DESK" ] && rm -f "$DESK/bolhas.desktop"
APP="$APPS/bubble.desktop"
mkdir -p "$APPS"
cat > "$APP" <<EOT
[Desktop Entry]
Type=Application
Name=Bubble
Comment=Notas com grafo de bolhas
Exec="$DIR/.venv/bin/python" "$DIR/desktop.py"
Icon=$DIR/static/icon.svg
Terminal=false
Categories=Office;Utility;
StartupWMClass=bubble
EOT
chmod +x "$APP"
if [ -n "$DESK" ] && [ -d "$DESK" ]; then
  cp "$APP" "$DESK/bubble.desktop"; chmod +x "$DESK/bubble.desktop"
  gio set "$DESK/bubble.desktop" metadata::trusted true 2>/dev/null || true
fi
update-desktop-database "$APPS" 2>/dev/null || true
echo "Bubble instalado. Procure \"Bubble\" no menu de aplicativos."
