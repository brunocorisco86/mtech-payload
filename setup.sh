#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

VENV_DIR="$ROOT_DIR/.venv"
REQ_FILE="$ROOT_DIR/requirements.txt"
USE_UV=auto
SKIP_VERIFY=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-uv)
      USE_UV=false
      shift
      ;;
    --skip-verify)
      SKIP_VERIFY=true
      shift
      ;;
    -h|--help)
      cat <<EOF
Uso: ./setup.sh [opções]

Comissiona o ambiente virtual (.venv), instala dependências de requirements.txt,
prepara diretórios de dados e valida o projeto.

Opções:
  --no-uv        Força o uso de 'python3 -m venv' + pip mesmo se uv estiver instalado
  --skip-verify  Pula a checagem de sintaxe e teste de import do WeasyPrint
  -h, --help     Mostra esta ajuda
EOF
      exit 0
      ;;
    *)
      echo "Erro: opção desconhecida '$1'. Use --help." >&2
      exit 1
      ;;
  esac
done

echo "==> Comissionando MTech Payload Inspector em: $ROOT_DIR"

if [[ ! -f "$REQ_FILE" ]]; then
  echo "Erro: $REQ_FILE não encontrado." >&2
  exit 1
fi

if [[ "$USE_UV" == auto ]] && command -v uv >/dev/null 2>&1; then
  echo "==> Usando uv para criar/atualizar .venv e instalar requirements.txt..."
  if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    uv venv "$VENV_DIR"
  fi
  uv pip install --python "$VENV_DIR/bin/python" -r "$REQ_FILE"
else
  if ! command -v python3 >/dev/null 2>&1; then
    echo "Erro: python3 não encontrado. Instale Python 3.12+ antes de continuar." >&2
    exit 1
  fi
  echo "==> Usando python3 -m venv + pip..."
  if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    python3 -m venv "$VENV_DIR"
  fi
  "$VENV_DIR/bin/python" -m pip install --upgrade pip
  "$VENV_DIR/bin/python" -m pip install -r "$REQ_FILE"
fi

echo "==> Preparando diretórios de dados..."
mkdir -p "$ROOT_DIR/data/raw" "$ROOT_DIR/data/exports"

if [[ "$SKIP_VERIFY" == false ]]; then
  echo "==> Validando sintaxe Python..."
  "$VENV_DIR/bin/python" -m py_compile "$ROOT_DIR/server.py" "$ROOT_DIR"/mtech_payload/*.py

  echo "==> Verificando WeasyPrint (exportação PDF)..."
  if "$VENV_DIR/bin/python" -c "import weasyprint; print('    weasyprint', weasyprint.__version__)" 2>/dev/null; then
    echo "    OK: geração de PDF disponível."
  else
    cat >&2 <<'EOF'
Aviso: WeasyPrint não pôde ser carregado. Verifique as bibliotecas nativas do sistema:
  Ubuntu/Debian: sudo apt install libpango-1.0-0 libpangoft2-1.0-0 libcairo2
  Arch Linux:    sudo pacman -S pango cairo gobject-introspection
O restante do painel (web, SQLite, CRUD, CSV, Markdown e SVG) continua funcionando.
EOF
  fi
fi

echo ""
echo "Comissionamento concluído!"
echo "Próximos passos:"
echo "  1. Coloque seus payloads .json em data/raw/"
echo "  2. Execute: ./start.sh"
