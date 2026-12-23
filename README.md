# MTech Payload Inspector

Inspetor detalhado de payloads JSON das interfaces MTech para AgroCenter, com **interface Web local (zero dependências)**, backend CLI em Python e app nativo em **OWL (level 28)** para o [Omalauncher](https://github.com/SimonSchubert/omarchy-widgets).

## Execução Rápida (Interface Web Local)

Coloque os arquivos `.json` em `data/raw/` e inicie o servidor usando o `.venv` (com `weasyprint` instalado para gerar PDF executivo):

```bash
.venv/bin/python server.py --open
```

*(Ou `python3 server.py --open` caso prefira rodar sem gerar PDF no `.zip`.)*

O painel abrirá em `http://127.0.0.1:8765` com:
- **Toggle `/batch` EXT (frango spot)**: ligado por padrão (**ON**), oculta os `1.048` lotes de `/batch` que contêm `EXT` (exibe `1.655` lotes regulares em `/batch` e `9.644` no total).
- **Painel de Saúde**: Score de saúde, KPIs, auditorias automáticas (incluindo detecção explícita de `identifier`/`irn` nulos e lotes `EXT`), volume por rota (clicável para filtrar), datas e top entidades.
- **Registros**: Busca textual, filtros por status (`Todos`, `Alertas`, `Pendentes`, `Executados`, `Com PDF`), rota e data, paginação, badge `EXT` e modal de drill-down exibindo `<null>` explícito e JSON completo.
- **Dossiê do Lote (360°)**: unifica chaves compostas `estrutura-lote-nucleo` (ex.: `1002-61` ≡ `1002-61-N227`), consolidando previsão, alojamento real, entregas de ração, vacinação/medicação, abate agendado e pesagem de frango vivo com KPIs, exportação **JSON** e **PDF executivo com gráficos SVG** (fluxo do lote, peso médio por entrega vs. média ponderada/projetada, ração por data/tipo e DOA) na identidade visual **C.Vale 60/30/10**.
- **Biblioteca de Dados**: explicação interativa **rota por rota e campo por campo** das 7 rotas + envelope `integration_events`, pipeline de 6 etapas (*JSON bruto → DER → Dossiê 360°*), regras de negócio confirmadas, taxa real de preenchimento e exportação em **PDF executivo C.Vale** e **Markdown** ([`docs/BIBLIOTECA_DADOS_INTEGRACAO.md`](docs/BIBLIOTECA_DADOS_INTEGRACAO.md)).
- **DER / MER**: diagrama DER visual em **SVG** ([`docs/DER_MTECH_CVALE.svg`](docs/DER_MTECH_CVALE.svg)) e **PDF paisagem (1 página)**, matriz de sobreposição com `/batch` por `[aviario]-[lote]`, DDL SQL e botão **Importar JSON → SQLite**. Veja [`docs/MER_DER.md`](docs/MER_DER.md) e [`docs/GUIA_TRATAMENTO_DADOS_DEV.md`](docs/GUIA_TRATAMENTO_DADOS_DEV.md).
- **CRUD (SQLite)**: consulta paginada, busca, criação, edição e exclusão em qualquer uma das 8 tabelas (`batches`, `forecast_accommodations`, `accommodation_data`, `food_deliveries`, `vaccination_medications`, `scheduled_slaughters`, `live_chicken_weights`, `integration_events`).
- **Exportações** (salvas em `data/exports/`, sobrescrevível via `MTECH_EXPORT_DIR`):
  - Pacote `.ZIP` de auditoria (1 CSV por rota + resumo geral + anomalias + relatório executivo em `.pdf`, `.html` e `.md`)
  - Planilha `.CSV` consolidada (separada por `;`)
  - Artefato `.MD` pronto para Issues (geral ou de um registro específico)
  - JSON limpo (sem Base64 e com campos expandidos)
  - Extração em lote de PDFs embutidos (`PDF64`)

## Uso via CLI

```bash
python3 mtech_payload/cli.py view data/raw/integration_mtech_202612211033.json
python3 mtech_payload/cli.py export_audit_zip data/raw/integration_mtech_202612211033.json
python3 mtech_payload/cli.py export_csv data/raw/integration_mtech_202612211033.json
python3 mtech_payload/cli.py export_issue_md data/raw/integration_mtech_202612211033.json -1
```

## Recursos (Omalauncher OWL)

- **Painel de Análise**: KPIs de registros executados/pendentes, alertas de consistência, rotas/interfaces, schemas, distribuição por data e top produtores/entidades.
- **Registros**: Busca textual, filtros por status (`Todos`, `Alertas`, `Exec`, `Pend`, `Com PDF`), rota e data, paginação e drill-down completo de cada registro.
- **PDFs Embutidos (PDF64)**: Validação, prévia de texto, extração de KPIs do demonstrativo e exportação individual ou em lote para `/sdcard/Documents/MTech`.
- **Importação de Arquivos**: Seletor do Android (`+ Android`) e navegador direto do sistema Arch (`+ Arch`).
- **Exportação e Compartilhamento**:
  - Pacote `.ZIP` de auditoria (CSVs por rota + relatório executivo em PDF/HTML/MD)
  - Artefato `.MD` pronto para Issues (geral ou de um registro específico)
  - Planilha `.CSV` (separada por `;`)
  - JSON limpo (sem Base64 e com campos expandidos)
  - **Pacote `.ZIP` do código fonte** do próprio app para compartilhamento

## Estrutura

```text
AGENTS.md                  # Instruções e regras de negócio para agentes de IA
server.py                  # Servidor web local (stdlib Python, zero dependências)
web/
  index.html               # Interface web SPA C.Vale 60/30/10 (offline, sem CDN)
  assets/cvale-logo.png    # Logo oficial C.Vale (PNG)
docs/
  BIBLIOTECA_DADOS_INTEGRACAO.md  # Biblioteca rota por rota, campo por campo
  GUIA_TRATAMENTO_DADOS_DEV.md    # Guia de tratamento de dados p/ devs
  MER_DER.md                      # Documentação MER/DER e overlap
  DER_MTECH_CVALE.svg             # Diagrama DER vetorial
data/
  raw/                     # Payloads JSON de entrada (não versionado)
  exports/                 # Arquivos exportados (.zip, .pdf, .csv, .md) (não versionado)
  mtech.db                 # Banco SQLite local (não versionado)
mtech-payload.owl          # Interface OWL do app (Omalauncher)
mtech_payload/
  cli.py                   # CLI backend em Python
  db.py                    # SQLite, regras de negócio, idempotência SHA-1 e Dossiê 360°
  data_catalog.py          # Catálogo vivo de dados + exportadores MD/PDF
  dossier_pdf.py           # PDF executivo do Dossiê do Lote com gráficos SVG
  der_export.py            # Exportador DER (SVG + PDF 1 página paisagem)
  report_zip.py            # Gerador de pacotes ZIP e relatório executivo
  README.md                # Documentação do pacote
```

## Dependências

No Arch Linux do Omalauncher, instale os pacotes declarados em `requires`:

```bash
pacman -S --needed python poppler python-weasyprint
```

## Instalação

1. Clone este repositório ou extraia o `.zip` do código fonte:
   ```bash
   git clone https://github.com/brunocorisco86/mtech-payload.git
   cd mtech-payload
   ```

2. Copie o app e a pasta do backend para o diretório de widgets do Omalauncher:
   ```bash
   mkdir -p ~/.config/omalauncher/widgets
   cp mtech-payload.owl ~/.config/omalauncher/widgets/
   cp -r mtech_payload ~/.config/omalauncher/widgets/
   ```

3. *(Opcional)* Se o seu usuário no Arch não for `root`, ajuste a variável `let cli` em `mtech-payload.owl` para apontar para o caminho correto de `cli.py`:
   ```owl
   let cli = "/home/<seu-usuario>/.config/omalauncher/widgets/mtech_payload/cli.py"
   ```

4. Valide o app com o `owl-check`:
   ```bash
   owl-check ~/.config/omalauncher/widgets/mtech-payload.owl
   ```

O app aparecerá automaticamente no app drawer do Omalauncher como **MTech Payload**.

## Licença

MIT
