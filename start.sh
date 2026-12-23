#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8765}"
OPEN_BROWSER=true
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host)
      HOST="$2"
      shift 2
      ;;
    --port)
      PORT="$2"
      shift 2
      ;;
    --open)
      OPEN_BROWSER=true
      shift
      ;;
    --no-open)
      OPEN_BROWSER=false
      shift
      ;;
    -h|--help)
      cat <<EOF
Uso: ./start.sh [opções]

Opções:
  --host HOST   Endereço de bind (padrão: 127.0.0.1 ou \$HOST)
  --port PORT   Porta HTTP (padrão: 8765 ou \$PORT)
  --open        Abre o navegador automaticamente (padrão)
  --no-open     Não abre o navegador automaticamente
  -h, --help    Mostra esta ajuda
EOF
      exit 0
      ;;
    *)
      EXTRA_ARGS+=("$1")
      shift
      ;;
  esac
done

PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Erro: ambiente virtual .venv não encontrado em $PYTHON_BIN." >&2
  echo "Execute './setup.sh' primeiro para comissionar o ambiente." >&2
  exit 1
fi

mkdir -p "$ROOT_DIR/data/raw" "$ROOT_DIR/data/exports"

CMD=("$PYTHON_BIN" "$ROOT_DIR/server.py" "--host" "$HOST" "--port" "$PORT")
if [[ "$OPEN_BROWSER" == true ]]; then
  CMD+=("--open")
fi
if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
  CMD+=("${EXTRA_ARGS[@]}")
fi

echo "Iniciando MTech Payload Inspector em http://${HOST}:${PORT} ..."
exec "${CMD[@]}"
