#!/usr/bin/env bash
# Torre de Controle de Credito - Emana Pay
# Sobe tudo com um comando.
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "==> criando ambiente virtual"
  python3 -m venv .venv
fi
source .venv/bin/activate
echo "==> instalando dependencias"
pip install -q --upgrade pip
pip install -q -r requirements.txt

if [ ! -f "dados/emana.duckdb" ] || [ "$1" == "--rebuild" ]; then
  echo "==> gerando dados e montando o star schema"
  (cd src && python warehouse.py)
fi

echo "==> validando o pipeline"
(cd src && python verificar.py)

echo ""
echo "==> painel em http://127.0.0.1:8000"
echo ""
cd src && exec uvicorn api:app --host 127.0.0.1 --port 8000
