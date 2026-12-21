#!/usr/bin/env bash
# Instala o Bubble no menu de aplicativos (e na Área de trabalho, se existir).
# - Na pasta do projeto (com .git): usa a própria pasta.
# - No pacote baixado do site: copia o app para ~/.local/opt/bubble, e a pasta baixada pode ser apagada.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"

# Dependências do sistema (janela GTK/WebKit, Python e dicionário de português)
if ! python3 -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('WebKit2','4.1')" 2>/dev/null \
   || ! python3 -c "import venv, ensurepip" 2>/dev/null; then
  echo "Faltam alguns pacotes do sistema. Rode este comando e depois ./instalar.sh de novo:"
  echo
  echo "  sudo apt install python3-gi gir1.2-webkit2-4.1 python3-venv libenchant-2-2 hunspell-pt-br"
  echo
  exit 1
fi

if [ -d "$SRC/.git" ]; then
  DIR="$SRC"
else
  DIR="$HOME/.local/opt/bubble"
  mkdir -p "$DIR"
  cp -r "$SRC/app.py" "$SRC/sync.py" "$SRC/conector.py" "$SRC/atualizar.py" "$SRC/versao.py" "$SRC/desktop.py" "$SRC/requirements.txt" "$SRC/instalar.sh" "$SRC/static" "$SRC/dicts" "$DIR/"
fi

if [ ! -x "$DIR/.venv/bin/python" ]; then
  echo "Preparando o Bubble (só na primeira vez)…"
  python3 -m venv --system-site-packages "$DIR/.venv"
fi
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"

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
