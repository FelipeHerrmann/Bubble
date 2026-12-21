#!/usr/bin/env bash
# Monta dist/Bubble.AppImage: um arquivo só, que abre com dois cliques.
# Leva o app e as bibliotecas Python; o Python, o GTK e o WebKit são os do sistema.
set -euo pipefail
cd "$(dirname "$0")/.."

TOOL_VERSION=1.9.1
TOOL_SHA256=ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0

APPDIR=build/Bubble.AppDir
TOOL=build/appimagetool-$TOOL_VERSION.AppImage
rm -rf "$APPDIR"
mkdir -p "$APPDIR/app" "$APPDIR/lib" dist

cp -r app.py sync.py conector.py atualizar.py versao.py desktop.py static dicts "$APPDIR/app/"

# gunicorn e psycopg são só do servidor; pywebview é só do Windows e do Mac
grep -vE '^(gunicorn|psycopg|pywebview)' requirements.txt > build/requirements-appimage.txt
python3 -m venv build/venv-appimage
build/venv-appimage/bin/pip install -q --upgrade --target "$APPDIR/lib" -r build/requirements-appimage.txt

cat > "$APPDIR/AppRun" <<'EOT'
#!/bin/bash
D="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="$D/lib" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
if ! /usr/bin/python3 -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('WebKit2','4.1')" 2>/dev/null; then
  M="Faltam componentes do sistema. Instale com:
sudo apt install python3-gi gir1.2-webkit2-4.1"
  echo "$M" >&2
  command -v zenity >/dev/null && zenity --error --title=Bubble --text="$M"
  exit 1
fi
exec /usr/bin/python3 "$D/app/desktop.py" "$@"
EOT
chmod +x "$APPDIR/AppRun"

cat > "$APPDIR/bubble.desktop" <<'EOT'
[Desktop Entry]
Type=Application
Name=Bubble
Comment=Notas com grafo de bolhas
Exec=AppRun
Icon=bubble
Terminal=false
Categories=Office;Utility;
StartupWMClass=bubble
EOT
cp static/icon.png "$APPDIR/bubble.png"
cp static/icon.png "$APPDIR/.DirIcon"

if [ ! -f "$TOOL" ]; then
  curl -fsSL -o "$TOOL" "https://github.com/AppImage/appimagetool/releases/download/$TOOL_VERSION/appimagetool-x86_64.AppImage"
fi
echo "$TOOL_SHA256  $TOOL" | sha256sum -c -
chmod +x "$TOOL"
# extract-and-run: funciona também onde não há FUSE, como no GitHub Actions
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" "$APPDIR" dist/Bubble.AppImage
echo "dist/Bubble.AppImage pronto"
