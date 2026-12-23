# AGENTS.md — MTech Payload Inspector (C.Vale)

Guia operacional para agentes que trabalham neste repositório.

## Ambiente e Execução
- **Runtime obrigatório:** `.venv/bin/python` (CPython 3.13 com dependências de `requirements.txt`, incluindo `weasyprint==70.0` para geração de PDFs).
- **Comissionamento:** `./setup.sh` (cria `.venv`, instala `requirements.txt`, prepara diretórios e valida sintaxe/WeasyPrint).
- **Servidor web local:**
  ```bash
  ./start.sh          # http://127.0.0.1:8765 (usa .venv e abre o navegador)
  ./start.sh --no-open
  ```
- **Checagem rápida de sintaxe:**
  ```bash
  .venv/bin/python -m py_compile server.py mtech_payload/*.py
  ```
- **Grafo de conhecimento:** `graphify-out/graph.json`, `GRAPH_REPORT.md` e `graph.html` (não versionado; reconstruir ao alterar módulos Python).

## Identidade Visual Obrigatória (C.Vale 60/30/10)
Qualquer alteração em UI HTML, SVG ou relatórios PDF deve seguir a skill `cvale-identidade-visual`:
- **60%** Branco / Gelo (`#FFFFFF` / `#F4F7FB`)
- **30%** Azul Cobalto (`#0B3B8C` / `#082A66`) + Ciano (`#009FE3`)
- **10%** Ouro Velho (`#B8860B` / `#C59B27`)
- Logo oficial em `web/assets/cvale-logo.png` (embutir em Base64 nos PDFs).

## Arquitetura do Código
- `server.py`: servidor `ThreadingHTTPServer` + API REST (`/api/view`, `/api/detail`, `/api/export`, `/api/db/mer`, `/api/db/completeness`, `/api/db/der.svg`, `/api/db/der.pdf`, `/api/db/import`, `/api/db/tables/<table>`, `/api/batches/canonical`, `/api/batches/dossier/<key>[/pdf]`, `/api/catalog[/markdown|/pdf]`).
- `mtech_payload/cli.py`: backend CLI compatível com o app Omalauncher (`mtech-payload.owl`).
- `mtech_payload/db.py`: SQLite (`data/mtech.db`, `PRAGMA foreign_keys = ON`), parser de chave composta, normalização global (`TRIM()`, `"" -> NULL`, `1899 -> NULL` apenas em colunas de data), idempotência SHA-1 (`food_deliveries`, `accommodation_data`), `is_matrix`, completude por campo e dossiê 360°.
- `mtech_payload/data_catalog.py`: fonte única de verdade da Biblioteca de Dados (rota por rota, campo por campo) + geradores Markdown e PDF.
- `mtech_payload/dossier_pdf.py`: PDF executivo do Dossiê 360° com 5 gráficos vetoriais SVG (incluindo gauge de saúde).
- `mtech_payload/der_export.py`: DER visual em SVG (`docs/DER_MTECH_CVALE.svg`) e PDF A4 paisagem de **1 página** (respeitar `height: 179mm` no `.svg-fit`).
- `mtech_payload/report_zip.py`: pacote `.ZIP` de auditoria com CSVs por rota e relatório executivo.

## Regras de Negócio Inegociáveis
1. **Chave de junção entre rotas:** sempre `base_key = [aviario]-[lote]` (após `TRIM()`, removendo `[nucleo]`). Nunca usar `id` ou `irn` do envelope (`irn` e `identifier` vêm `100% null`).
2. **Datas sentinela `1899`:** converter para `SQL NULL` **somente em colunas de data** (`food_deliveries.delivery_date`, `vaccination_medications.treatment_date_range`). **Nunca** aplicar em `gta_number` (existe GTA válida `'21899'`).
3. **Preservar auditoria bruta:** `integration_events.raw_document` guarda o JSON original intacto; limpezas e deduplicação acontecem apenas nas tabelas analíticas.
4. **Frango spot (`EXT`):** sufixo `-A` é workaround de `NOT NULL` sem valor de negócio; unificado via `base_key`. Toggle padrão ON para ocultar `/batch` `EXT`.
5. **Matrizes (`is_matrix`):** prefixos `P*`/`R*` ou rações `RM*`. Toggle padrão ON no Dossiê para separar de Frango de Corte.
6. **`/accommodationdata`:** `age` = idade da **matriz em semanas** (25–72); `chickWeight` armazenado em kg e exibido em gramas.
7. **`/vaccinationmedication`:** `productSKU` = Código SAP + Nome (manter como campo único limpo).
8. **`/livechickenweight`:** `fiscalNote` = NF emitida pelo produtor (numeração local — **não** é PK global).
9. **Idempotência obrigatória:** manter `UNIQUE INDEX` em `idempotency_key` de `food_deliveries` e `accommodation_data`.

## Segurança / Versionamento
- **Nunca** versionar `data/raw/`, `data/exports/`, `data/mtech.db` ou `.venv/`.
