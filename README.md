# MTech Payload Inspector (C.Vale)

Inspetor de payloads JSON da integração **MTech → AgroCenter**, com **interface Web local (stdlib Python + offline)**, banco relacional **SQLite (MER/DER + idempotência)**, **Dossiê 360° do Lote** com gráficos vetoriais SVG, **Biblioteca de Dados** e exportação de relatórios executivos em **PDF** (identidade visual **C.Vale 60/30/10**).

### Início rápido
```bash
./setup.sh   # 1. Cria o .venv, instala dependências e valida o ambiente (primeira vez)
./start.sh   # 2. Inicia o servidor em http://127.0.0.1:8765 e abre o navegador
```
*(Sem abrir o navegador: `./start.sh --no-open` | Outras opções: `./start.sh --help`)*

---

## Runbook — Como rodar no computador (Python)

### 1. Pré-requisitos
- **Python 3.12+** (ou [`uv`](https://docs.astral.sh/uv/) para gerenciar o `.venv`)
- *(Opcional, recomendado para gerar PDFs)* Bibliotecas de sistema do **WeasyPrint** (`pango`, `cairo`, `gobject`):
  - **Ubuntu / Debian:** `sudo apt install libpango-1.0-0 libpangoft2-1.0-0 libcairo2`
  - **Arch Linux:** `sudo pacman -S pango cairo gobject-introspection`

### 2. Clonar e comissionar o ambiente (`.venv`)
```bash
git clone git@github.com:brunocorisco86/mtech-payload.git
cd mtech-payload
./setup.sh
```
O script [`setup.sh`](setup.sh) cria o ambiente virtual `.venv`, instala as dependências de [`requirements.txt`](requirements.txt) (usa `uv` automaticamente se disponível, ou `python3 -m venv` + `pip`; passe `--no-uv` para forçar `pip`), cria `data/raw` e `data/exports`, valida a sintaxe Python e verifica o `weasyprint`.

> **Instalação manual (alternativa):**
> ```bash
> # com uv
> uv venv .venv
> uv pip install --python .venv/bin/python -r requirements.txt
>
> # ou com venv padrão do Python
> python3 -m venv .venv
> .venv/bin/python -m pip install -r requirements.txt
> ```

### 3. Colocar os payloads JSON
Salve um ou mais arquivos `.json` exportados da fila `integration_mtech` dentro de `data/raw/`:
```bash
cp /caminho/para/seu_payload.json data/raw/
```
*(Os arquivos dentro de `data/raw/` são ignorados pelo Git para não versionar dados corporativos.)*

### 4. Subir o servidor web local
```bash
./start.sh
```
O script [`start.sh`](start.sh) usa o `.venv` do projeto e sobe o servidor em **`http://127.0.0.1:8765`** abrindo o navegador automaticamente.

Opções úteis:
```bash
./start.sh --no-open                  # não abre o navegador
./start.sh --host 0.0.0.0 --port 9000 # libera na rede local / troca a porta
./start.sh --help                     # exibe todas as opções
```

### 5. Primeiro uso no painel
1. Na aba **DER / MER**, clique em **⇪ Importar JSON → SQLite** (idempotente — pode clicar quantas vezes quiser sem duplicar).
2. Explore as abas:
   - **Painel de Saúde**: KPIs, auditorias automáticas, volume por rota, datas e top entidades.
   - **Registros**: busca, filtros por status/rota/data, paginação e drill-down com `<null>` explícito e JSON completo.
   - **Dossiê do Lote**: unificação por chave canônica `[aviario]-[lote]` (ex.: `1002-61` ≡ `1002-61-N227`), toggles **`Ocultar /batch EXT`** e **`Ocultar Matrizes (P*/R*)`**, Score de Saúde + preenchimento real dos campos, exportação **JSON** e **PDF executivo com 5 gráficos SVG**.
   - **Biblioteca de Dados**: documentação viva **rota por rota e campo por campo** + exportação em **PDF** e **Markdown**.
   - **DER / MER**: diagrama DER visual em **SVG** e **PDF paisagem (1 página)**, taxa de preenchimento por tabela/campo e DDL SQL.
   - **CRUD (SQLite)**: consulta paginada, busca, criação, edição e exclusão nas 8 tabelas.
   - **Exportações**: download de tudo que foi gerado em `data/exports/` (configurável via `MTECH_EXPORT_DIR`).

### 6. Parar o servidor
Pressione `Ctrl+C` no terminal onde o `server.py` está rodando.

---

## Uso rápido via CLI

```bash
.venv/bin/python mtech_payload/cli.py view data/raw/<arquivo>.json
.venv/bin/python mtech_payload/cli.py export_audit_zip data/raw/<arquivo>.json
.venv/bin/python mtech_payload/cli.py export_csv data/raw/<arquivo>.json
.venv/bin/python mtech_payload/cli.py export_issue_md data/raw/<arquivo>.json -1
```

## Checagem rápida de sintaxe

```bash
.venv/bin/python -m py_compile server.py mtech_payload/*.py
```

---

## Documentação incluída
- [`docs/BIBLIOTECA_DADOS_INTEGRACAO.md`](docs/BIBLIOTECA_DADOS_INTEGRACAO.md) — biblioteca completa rota por rota e campo por campo.
- [`docs/GUIA_TRATAMENTO_DADOS_DEV.md`](docs/GUIA_TRATAMENTO_DADOS_DEV.md) — guia de ETL, normalizações, idempotência e pendências para a MTech.
- [`docs/MER_DER.md`](docs/MER_DER.md) — modelagem relacional e matriz de sobreposição com `/batch`.
- [`docs/DER_MTECH_CVALE.svg`](docs/DER_MTECH_CVALE.svg) — diagrama DER vetorial.
- [`AGENTS.md`](AGENTS.md) — instruções operacionais e regras de negócio para agentes de IA.

## Estrutura do Repositório

```text
AGENTS.md                  # Regras de negócio e guia para agentes de IA
requirements.txt           # Dependências Python (weasyprint)
setup.sh                   # Script de comissionamento (.venv + verificação)
start.sh                   # Script para iniciar o servidor via .venv
server.py                  # Servidor web local (stdlib Python)
web/
  index.html               # Interface web SPA C.Vale 60/30/10 (offline, sem CDN)
  assets/cvale-logo.png    # Logo oficial C.Vale (PNG)
docs/
  BIBLIOTECA_DADOS_INTEGRACAO.md
  GUIA_TRATAMENTO_DADOS_DEV.md
  MER_DER.md
  DER_MTECH_CVALE.svg
data/
  raw/                     # Payloads JSON de entrada (não versionado)
  exports/                 # Arquivos exportados (.zip, .pdf, .csv, .md) (não versionado)
  mtech.db                 # Banco SQLite local (não versionado)
mtech_payload/
  cli.py                   # Backend CLI e auditoria do payload
  db.py                    # SQLite, regras de negócio, idempotência SHA-1 e Dossiê 360°
  data_catalog.py          # Catálogo vivo de dados + exportadores MD/PDF
  dossier_pdf.py           # PDF executivo do Dossiê do Lote com gráficos SVG
  der_export.py            # Exportador DER (SVG + PDF 1 página paisagem)
  report_zip.py            # Pacote .ZIP de auditoria (CSVs por rota + relatório)
```

## Licença

MIT
