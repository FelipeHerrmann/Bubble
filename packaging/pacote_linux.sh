#!/usr/bin/env bash
# Monta dist/Bubble-Linux.tar.gz com o app e o instalador.
set -e
cd "$(dirname "$0")/.."
mkdir -p dist
tar czf dist/Bubble-Linux.tar.gz --transform 's,^,Bubble/,' \
  app.py sync.py conector.py atualizar.py versao.py desktop.py requirements.txt instalar.sh static dicts README.md
echo "dist/Bubble-Linux.tar.gz pronto"
