#!/usr/bin/env python3
"""Living Data Library (route-by-route, field-by-field) & Integration Handbook exporter.

Combines confirmed C.Vale business rules with live SQLite statistics to generate:
  - JSON payload for the interactive "Biblioteca de Dados" tab
  - Markdown handbook: docs/BIBLIOTECA_DADOS_INTEGRACAO.md
  - Executive PDF (C.Vale 60/30/10 + SVG fill-rate chart): data/exports/BIBLIOTECA_DADOS_INTEGRACAO_*.pdf
"""

import base64
import html
import os
from datetime import datetime

from . import db

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
LOGO_PATH = os.path.join(REPO_DIR, "web", "assets", "cvale-logo.png")
DOCS_MD_PATH = os.path.join(REPO_DIR, "docs", "BIBLIOTECA_DADOS_INTEGRACAO.md")
EXPORT_DIR = os.environ.get("MTECH_EXPORT_DIR", "").strip() or os.path.join(REPO_DIR, "data", "exports")

COBALT = "#0B3B8C"
COBALT_DARK = "#082A66"
CYAN = "#009FE3"
GOLD = "#B8860B"
GOLD_SOFT = "#FEF9E7"
BG_ICE = "#F4F7FB"
TEXT = "#0F172A"
MUTED = "#52647D"
BORDER = "#D8E2EE"
ALERT_RED = "#DC2626"
OK_GREEN = "#059669"

PIPELINE_STEPS = [
    {
        "step": 1,
        "title": "Ingestão Bruta & Auditoria",
        "summary": "Carrega 100% do JSON original em integration_events preservando raw_document sem perda.",
        "impact": "10.692 eventos em 7 rotas (~5h de janela: 18/12/2026 17:25–22:44Z).",
    },
    {
        "step": 2,
        "title": "Higienização ETL (TRIM & 1899 → NULL)",
        "summary": "Aplica TRIM() global em textos, converte '' em NULL, TIME(7) para HH:MM e datas sentinela 1899 para NULL.",
        "impact": "281 datas 1899 convertidas (146 em ração + 135 em vacinação) e 0 padding CHAR nas tabelas analíticas.",
    },
    {
        "step": 3,
        "title": "Chave Canônica [aviario]-[lote]",
        "summary": "Separa estrutura-lote-nucleo e remove o sufixo [nucleo] para junção entre rotas; identifica EXT (spot) e Matrizes (P*/R*).",
        "impact": "3.625 chaves brutas → 2.625 lotes canônicos (0 conflitos de núcleo); /accommodationdata sobe de 0% para 100%.",
    },
    {
        "step": 4,
        "title": "Idempotência SHA-1",
        "summary": "Cria chave natural determinística com UNIQUE INDEX e INSERT OR IGNORE nas rotas com reenvios duplicados.",
        "impact": "-280 duplicados em ração (-2.674 t infladas) e -241 em alojamento (-6,6M aves infladas).",
    },
    {
        "step": 5,
        "title": "DER Relacional (SQLite)",
        "summary": "8 tabelas com PRAGMA foreign_keys = ON e auto-UPSERT em batches para eventos que chegam sem /batch na janela.",
        "impact": "2.175 lotes com /batch + 450 auto-criados = integridade referencial 100% válida.",
    },
    {
        "step": 6,
        "title": "Dossiê 360° & Completude",
        "summary": "Consolida previsão, alojamento, ração, vacinação, abate LHS e pesagem por lote, com gráficos SVG e % de preenchimento.",
        "impact": "18 lotes com 4 rotas, 360 com ≥ 3 rotas; completude geral do dataset: 74,7%.",
    },
]

# Single source of truth: every route + every field + confirmed C.Vale business rules
ROUTE_CATALOG = [
    {
        "id": "integration_events",
        "route": "* (envelope)",
        "table": "integration_events",
        "stage": "Auditoria / Fila de Integração",
        "purpose": "Envelope bruto da fila integration_mtech. Guarda o metadado de transporte e o JSON original (raw_document) intacto para rastreabilidade e reprocessamento.",
        "join_key": "base_key ([aviario]-[lote])",
        "idempotency": "PK natural id (UUID da fila). Atenção: NÃO correlaciona entidades entre rotas.",
        "fields": [
            {"json": "id", "db": "id", "type": "UUID (TEXT)", "severity": "OK", "meaning": "Identificador único da mensagem na fila de integração.", "etl": "Usar como PK da tabela de eventos e idempotência de transporte.", "anomaly": "0% overlap entre rotas (identifica a mensagem, não o lote).", "example": "e285c441-3347-48f6-824d-1f7e13286f1a"},
            {"json": "created_at", "db": "created_at", "type": "ISO-8601 (TEXT)", "severity": "OK", "meaning": "Timestamp em que o evento foi gravado na fila integration_mtech.", "etl": "Armazenar em UTC (ISO-8601). Usar para monitorar janela de extração.", "anomaly": "Dump cobre janela estreita de ~5h (18/12/2026 17:25–22:44Z).", "example": "2026-12-18T17:30:35.440Z"},
            {"json": "route", "db": "route", "type": "TEXT", "severity": "OK", "meaning": "Endpoint/interface MTech que originou o evento.", "etl": "Indexar para roteamento e monitoramento por interface.", "anomaly": "7 rotas neste dump.", "example": "/scheduledslaughter"},
            {"json": "operation", "db": "operation", "type": "TEXT", "severity": "OK", "meaning": "Operação REST pretendida no destino.", "etl": "Validar operações suportadas.", "anomaly": "100% 'Post' neste dump (sem Put/Delete).", "example": "Post"},
            {"json": "executed", "db": "executed", "type": "BOOL / INT", "severity": "FALHA_ORIGEM", "meaning": "Flag indicando se o evento já foi confirmado como processado no AgroCenter.", "etl": "Atualizar para true/1 após ACK de processamento.", "anomaly": "CRÍTICO: 0/10.692 (0%) com executed=true.", "example": "false"},
            {"json": "identifier", "db": "identifier", "type": "TEXT (NULL)", "severity": "FALHA_ORIGEM", "meaning": "Identificador de negócio da entidade no envelope (essencial para correlação).", "etl": "Não usar como chave obrigatória enquanto a origem não popular.", "anomaly": "CRÍTICO: 100% NULL (falha de implementação na origem).", "example": "null"},
            {"json": "irn", "db": "irn", "type": "UUID (NULL)", "severity": "FALHA_ORIGEM", "meaning": "Internal Record Number (chave única interna da MTech).", "etl": "Não usar como FK enquanto vier nulo; cobrar preenchimento da MTech.", "anomaly": "CRÍTICO: 100% NULL (falha de implementação na origem).", "example": "null"},
            {"json": "document", "db": "raw_document", "type": "JSON String", "severity": "TRATAR_ETL", "meaning": "Corpo do payload específico de cada rota, serializado como string JSON dentro do envelope.", "etl": "Fazer json.loads() na ingestão e preservar original em raw_document.", "anomaly": "Requer parse duplo no consumidor.", "example": "{\"complexEntityNo\": \"132-181-N326\"}"},
        ],
    },
    {
        "id": "batches",
        "route": "/batch",
        "table": "batches",
        "stage": "1. Cadastro / Vínculo de Lote",
        "purpose": "Entidade central que identifica o aviário e o lote. Alimentada pela rota /batch e por auto-UPSERT quando um lote aparece em rotas operacionais sem cadastro prévio na janela.",
        "join_key": "PK natural lógica: base_key ([aviario]-[lote])",
        "idempotency": "0 duplicados em /batch; pares EXT (ex.: 493EXT-39-A e 493EXT-39) unificados via base_key.",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no / base_key", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Chave composta estrutura-lote-nucleo (ex.: 1002-61-N227 = aviário 1002, lote 61, núcleo N227). Sufixo EXT = frango spot; prefixo P*/R* = Matrizes.", "etl": "Aplicar TRIM(), quebrar em estrutura/lote/nucleo e usar base_key=[aviario]-[lote] para JOIN.", "anomaly": "524 pares EXT com '-A' (workaround de campo NOT NULL sem valor de negócio) e 450 lotes operacionais sem /batch na janela.", "example": "1002-61-N227"},
        ],
    },
    {
        "id": "forecast_accommodations",
        "route": "/forecastaccommodation",
        "table": "forecast_accommodations",
        "stage": "2. Previsão de Alojamento",
        "purpose": "Planejamento prévio de entrada de pintinhos nos aviários (data, horário e quantidade prevista).",
        "join_key": "FK base_key ([aviario]-[lote]) · 80% overlap com /batch",
        "idempotency": "0 duplicados exatos. Candidata natural forte: (base_key, date_moved_in) com 0 colisões.",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Chave composta do lote previsto.", "etl": "TRIM() + derivar base_key.", "anomaly": "2.156/2.158 vinham com padding CHAR à direita.", "example": "447-132-N197"},
            {"json": "dateMovedIn", "db": "date_moved_in", "type": "DATE (TEXT)", "severity": "OK", "meaning": "Data prevista de alojamento do lote.", "etl": "Armazenar ISO YYYY-MM-DD.", "anomaly": "Cobre de 2026-10-15 a 2027-12-31.", "example": "2026-12-03"},
            {"json": "timeMovedIn", "db": "time_moved_in", "type": "TIME(7) (TEXT)", "severity": "TRATAR_ETL", "meaning": "Horário previsto de entrega/alojamento.", "etl": "Formatar para HH:MM na exibição (remover .0000000).", "anomaly": "Formato bruto SQL Server TIME(7).", "example": "14:00:00.0000000"},
            {"json": "headPlaced", "db": "head_placed", "type": "FLOAT / REAL", "severity": "TRATAR_ETL", "meaning": "Quantidade prevista de aves a alojar.", "etl": "Tratar como inteiro na exibição (sem casas decimais).", "anomaly": "Origem envia como float (ex.: 18000.0).", "example": "18000.0"},
        ],
    },
    {
        "id": "accommodation_data",
        "route": "/accommodationdata",
        "table": "accommodation_data",
        "stage": "3. Alojamento Real",
        "purpose": "Registro efetivo do alojamento dos pintinhos saídos do incubatório (linhagem, peso do pintinho, idade da matriz e quantidade alojada).",
        "join_key": "FK base_key ([aviario]-[lote]) · 100% overlap com /batch e previsão",
        "idempotency": "CRÍTICO: 241 duplicados (53,1%, até 12× iguais, -6,6M aves infladas!). Protegido por idempotency_key SHA-1.",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Chave curta [aviario]-[lote] do lote alojado.", "etl": "TRIM() + base_key (sem núcleo, casa 100% com /batch).", "anomaly": "114/454 vinham com padding CHAR.", "example": "955-66"},
            {"json": "transDate", "db": "trans_date", "type": "DATE (TEXT)", "severity": "OK", "meaning": "Data efetiva do alojamento.", "etl": "Armazenar ISO YYYY-MM-DD.", "anomaly": "Cobre 2026-12-01 a 2026-12-18 (lotes jovens).", "example": "2026-12-01"},
            {"json": "hatchery", "db": "hatchery", "type": "TEXT", "severity": "OK", "meaning": "Código e nome do incubatório de origem.", "etl": "TRIM().", "anomaly": "Valor único no dump: 0062-INCUBATÓRIO C.VALE.", "example": "0062-INCUBATÓRIO C.VALE"},
            {"json": "breedName", "db": "breed_name", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Código e linhagem genética das aves.", "etl": "TRIM() obrigatório.", "anomaly": "268/454 com padding CHAR à direita.", "example": "22-ROSS AP"},
            {"json": "age", "db": "age", "type": "REAL (semanas)", "severity": "OK", "meaning": "Idade das matrizes em semanas (regra oficial: normalmente 25 a 72 semanas).", "etl": "Exibir como 'Idade Matriz (sem.)'.", "anomaly": "Payload varia de 25,0 a 60,64 semanas.", "example": "37.0"},
            {"json": "headPlaced", "db": "head_placed", "type": "INT", "severity": "OK", "meaning": "Quantidade real de aves alojadas.", "etl": "Deduplicar antes de somar (evitar inflar 2×+).", "anomaly": "Sem zeros; porém duplicação inflava 6,6M aves.", "example": "27600"},
            {"json": "mortality", "db": "mortality", "type": "INT", "severity": "FALHA_ORIGEM", "meaning": "Mortalidade no alojamento / transporte do pintinho.", "etl": "Monitorar; cobrar integração real da origem.", "anomaly": "CRÍTICO: 100% zerado (0 em 454/454) — falha de implementação.", "example": "0"},
            {"json": "chickWeight", "db": "chick_weight", "type": "REAL (kg)", "severity": "TRATAR_ETL", "meaning": "Peso médio do pintinho de 1 dia em kg (0,045 kg = 45,0 g).", "etl": "Exibir em gramas ('45,0 g') preservando kg no banco; alertar quando <= 0.", "anomaly": "14/454 registros com peso zerado (0).", "example": "0.045"},
            {"json": "vaccination", "db": "vaccination", "type": "TEXT", "severity": "FALHA_ORIGEM", "meaning": "Vacinação aplicada no incubatório / alojamento.", "etl": "Converter '' para NULL; cobrar origem.", "anomaly": "CRÍTICO: 100% vazio (0/454) — falha de implementação.", "example": "''"},
        ],
    },
    {
        "id": "food_deliveries",
        "route": "/fooddelivery",
        "table": "food_deliveries",
        "stage": "4. Entregas de Ração",
        "purpose": "Entregas de ração para os aviários (100% entregas positivas — sem devoluções, retornos ou estornos neste dump). Inclui 6 entregas para Matrizes (RM*).",
        "join_key": "FK base_key ([aviario]-[lote]) · 95% overlap com /batch",
        "idempotency": "CRÍTICO: 280 duplicados (45,5%, até 4× iguais, -2.674 t infladas!). Protegido por idempotency_key SHA-1.",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Chave curta [aviario]-[lote]; prefixos P*/R* indicam Matrizes.", "etl": "TRIM() + base_key + flag is_matrix.", "anomaly": "611/615 com padding CHAR à direita.", "example": "709-104"},
            {"json": "deliveryDate", "db": "delivery_date", "type": "DATE (TEXT)", "severity": "TRATAR_ETL", "meaning": "Data da entrega da ração.", "etl": "Converter '1899-11-30' para SQL NULL.", "anomaly": "146/615 (23,7%) com data sentinela 1899-11-30.", "example": "2026-12-18"},
            {"json": "feedTypeNo", "db": "feed_type_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Código do tipo de ração (RFCPI, RFCI1, RFCI2, RFCC, RFCA = corte; RM* = matriz).", "etl": "TRIM() + marcar is_matrix=1 quando começar com RM.", "anomaly": "226/615 com padding CHAR.", "example": "RFCC"},
            {"json": "feedTypeName", "db": "feed_type_name", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Descrição do tipo de ração.", "etl": "TRIM().", "anomaly": "325/615 com padding CHAR.", "example": "RACAO FRANGO CORTE CRESCIMENTO"},
            {"json": "deliveredWeight", "db": "delivered_weight", "type": "REAL (kg)", "severity": "OK", "meaning": "Peso entregue de ração em kg (sempre positivo neste dump).", "etl": "Deduplicar antes de somar.", "anomaly": "Faixa 500 a 26.024 kg; duplicação inflava 2.674 t.", "example": "17973.0"},
            {"json": "vehicleNo", "db": "vehicle_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Placa do caminhão que entregou a ração.", "etl": "TRIM(); '' → NULL.", "anomaly": "2 registros com placa vazia (coincidem com schema drift).", "example": "UBZ2H43"},
            {"json": "irn / creationDate", "db": "extra_irn / extra_creation_date", "type": "TEXT (drift)", "severity": "TRATAR_ETL", "meaning": "Campos extras presentes apenas em 2 registros (schema drift).", "etl": "Aceitar de forma tolerante em colunas opcionais e alinhar contrato.", "anomaly": "Presentes só em 2/615 registros (UUIDs não cruzam com outras rotas).", "example": "70c33044-52dc-492c-bc76-c9b6bba18fab"},
        ],
    },
    {
        "id": "vaccination_medications",
        "route": "/vaccinationmedication",
        "table": "vaccination_medications",
        "stage": "5. Vacinação e Medicação",
        "purpose": "Aplicações sanitárias, vacinas e medicamentos no lote (controle de carência e rastreabilidade).",
        "join_key": "FK base_key ([aviario]-[lote]) · 97% overlap com /batch",
        "idempotency": "0 duplicados exatos. Sem PK natural confiável pois 135/138 estão sem lote e sem data real.",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Chave curta [aviario]-[lote].", "etl": "TRIM() + base_key.", "anomaly": "56/138 com padding CHAR.", "example": "1211-32"},
            {"json": "productType", "db": "product_type", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Categoria do insumo aplicado (Medication / FieldProduct).", "etl": "TRIM().", "anomaly": "66/138 com padding CHAR.", "example": "Medication"},
            {"json": "productSKU", "db": "product_sku", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Código SAP do produto + nome do produto concatenados (mantido campo único para alinhamento com stakeholders).", "etl": "TRIM() apenas (manter concatenado).", "anomaly": "118/138 com padding CHAR à direita.", "example": "368002  VETANCID PÓ"},
            {"json": "lotNo", "db": "lot_no", "type": "TEXT", "severity": "FALHA_ORIGEM", "meaning": "Número do lote de fabricação do medicamento/vacina.", "etl": "TRIM(); apenas espaços → NULL.", "anomaly": "CRÍTICO: 135/138 (97,8%) em branco — prejudica rastreabilidade.", "example": "A26/0180"},
            {"json": "quantity", "db": "quantity", "type": "INT", "severity": "OK", "meaning": "Quantidade aplicada do produto.", "etl": "Armazenar como inteiro.", "anomaly": "Faixa 1 a 100.", "example": "7"},
            {"json": "withdrawalDays", "db": "withdrawal_days", "type": "TEXT / INT", "severity": "OK", "meaning": "Dias de carência sanitária pré-abate.", "etl": "TRIM().", "anomaly": "Valores '0', '4', '6'.", "example": "0"},
            {"json": "treatmentDateRange", "db": "treatment_date_range", "type": "TEXT (range)", "severity": "FALHA_ORIGEM", "meaning": "Período inicial/final de aplicação do tratamento.", "etl": "1899 → SQL NULL (preservar is_sentinel_1899=1); datas válidas → DD/MM/YYYY a DD/MM/YYYY.", "anomaly": "CRÍTICO: 135/138 (97,8%) com 'Nov 30 1899'.", "example": "09/12/2026 a 13/12/2026"},
        ],
    },
    {
        "id": "scheduled_slaughters",
        "route": "/scheduledslaughter",
        "table": "scheduled_slaughters",
        "stage": "6. Agendamento de Abate (LHS)",
        "purpose": "Programação de cargas individuais de apanha e abate vinda do módulo LHS (LiveHaul System) da MTech.",
        "join_key": "FK base_key ([aviario]-[lote]) · 19% overlap com /batch (lotes antigos)",
        "idempotency": "0 duplicados exatos. Candidata natural: (base_key, gta_number, gta_series) — 2 GTAs vazias.",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no", "type": "TEXT", "severity": "OK", "meaning": "Chave completa [aviario]-[lote]-[nucleo].", "etl": "TRIM() + base_key.", "anomaly": "0 padding nesta rota.", "example": "978-68-N53"},
            {"json": "dateSold", "db": "date_sold", "type": "DATE (TEXT)", "severity": "OK", "meaning": "Data programada para venda/abate.", "etl": "Armazenar ISO YYYY-MM-DD.", "anomaly": "Cobre 2026-12-02 a 2026-12-21.", "example": "2026-12-21"},
            {"json": "startDateCatch", "db": "start_date_catch", "type": "DATE (TEXT)", "severity": "OK", "meaning": "Data prevista de início da apanha no aviário.", "etl": "Armazenar ISO YYYY-MM-DD.", "anomaly": "—", "example": "2026-12-21"},
            {"json": "dateFeedersRaised", "db": "date_feeders_raised", "type": "DATE (TEXT)", "severity": "OK", "meaning": "Data de levantamento de comedouros (início do jejum pré-abate).", "etl": "Armazenar ISO YYYY-MM-DD.", "anomaly": "—", "example": "2026-12-21"},
            {"json": "gtaNumber", "db": "gta_number", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Número da Guia de Trânsito Animal (GTA).", "etl": "TRIM() obrigatório. NÃO aplicar regra '1899→NULL' aqui (existe GTA válida '21899'!).", "anomaly": "93 com padding CHAR; 2 vazias.", "example": "19865"},
            {"json": "gtaSeries", "db": "gta_series", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Série da GTA.", "etl": "TRIM(); '' → NULL.", "anomaly": "2 vazias (mesmos registros sem GTA).", "example": "AK"},
            {"json": "headCount", "db": "head_count", "type": "REAL (aves)", "severity": "TRATAR_ETL", "meaning": "Quantidade de aves agendadas na carga individual.", "etl": "Exibir como inteiro.", "anomaly": "Origem envia como float (ex.: 3780.0).", "example": "3780.0"},
            {"json": "projectedAverageWeight", "db": "projected_average_weight", "type": "REAL (kg)", "severity": "TRATAR_ETL", "meaning": "Peso médio projetado da ave na carga (kg).", "etl": "Formatar com 3 casas decimais (ex.: 3,535 kg).", "anomaly": "Origem envia 6 casas decimais.", "example": "3.535153"},
            {"json": "tableName", "db": "table_name", "type": "TEXT", "severity": "OK", "meaning": "Metadado fixo indicando a tabela de origem no módulo LHS (LiveHaul System) da MTech.", "etl": "Manter para auditoria técnica.", "anomaly": "Valor único: 'LhsProjectedFarmSchedules'.", "example": "LhsProjectedFarmSchedules"},
        ],
    },
    {
        "id": "live_chicken_weights",
        "route": "/livechickenweight",
        "table": "live_chicken_weights",
        "stage": "7. Pesagem de Frango Vivo (Cargas)",
        "purpose": "Resultado real de pesagem de cada carga individual de frango vivo enviada ao abatedouro (peso líquido, médio, aves e DOA).",
        "join_key": "FK base_key ([aviario]-[lote]) · 7% overlap com /batch (lotes antigos)",
        "idempotency": "0 duplicados por (ce, nf, vehicle, heads, net_weight).",
        "fields": [
            {"json": "complexEntityNo", "db": "complex_entity_no", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Chave completa [aviario]-[lote]-[nucleo].", "etl": "TRIM() + base_key.", "anomaly": "1.266/2.410 com padding CHAR.", "example": "1323-10-N407"},
            {"json": "fiscalNote", "db": "fiscal_note", "type": "TEXT", "severity": "TRATAR_ETL", "meaning": "Nota fiscal emitida pelo produtor (numeração local por produtor — repete entre granjas!).", "etl": "TRIM(); NÃO usar como PK global. Usar junto com base_key/veículo.", "anomaly": "2.410/2.410 com padding CHAR; 42 vazias (100% lotes EXT); 413 NFs repetidas entre produtores.", "example": "000000495"},
            {"json": "driveToFarmVehicleNo", "db": "drive_to_farm_vehicle_no", "type": "TEXT", "severity": "OK", "meaning": "Placa do caminhão que realizou a carga.", "etl": "TRIM().", "anomaly": "—", "example": "RHE3B03"},
            {"json": "farmHeadCount", "db": "farm_head_count", "type": "INT", "severity": "OK", "meaning": "Quantidade real de aves carregadas na carga.", "etl": "Armazenar como inteiro.", "anomaly": "Faixa 329 a 4.320 aves/carga.", "example": "3240"},
            {"json": "doa", "db": "doa", "type": "INT", "severity": "OK", "meaning": "Dead on Arrival — aves mortas no transporte/chegada.", "etl": "Calcular DOA % = doa / farm_head_count.", "anomaly": "Faixa 0 a 145 aves/carga.", "example": "5"},
            {"json": "farmGrossWeight", "db": "farm_gross_weight", "type": "REAL (kg)", "severity": "FALHA_ORIGEM", "meaning": "Peso bruto da carga (essencial para conferência de tara/líquido).", "etl": "Usar farm_net_weight enquanto não corrigido na origem.", "anomaly": "CRÍTICO: 100% zerado (0.0 em 2.410/2.410) — falha de implementação.", "example": "0.0"},
            {"json": "farmNetWeight", "db": "farm_net_weight", "type": "REAL (kg)", "severity": "OK", "meaning": "Peso líquido vivo da carga (kg).", "etl": "Base para cálculo de peso médio ponderado do lote.", "anomaly": "Faixa 1.310 a 15.080 kg.", "example": "12050.0"},
            {"json": "farmAverageWeight", "db": "farm_average_weight", "type": "REAL (kg)", "severity": "TRATAR_ETL", "meaning": "Peso médio real por ave na carga (kg).", "etl": "Formatar com 3 casas decimais (ex.: 3,719 kg).", "anomaly": "Origem envia até 10 casas decimais.", "example": "3.7191358024"},
        ],
    },
]


def _field_fill_sql(table, col):
    if col == "complex_entity_no / base_key":
        return "TRIM(COALESCE(complex_entity_no, '')) != ''"
    if col == "raw_document":
        return "TRIM(COALESCE(raw_document, '')) != ''"
    if col == "extra_irn / extra_creation_date":
        return "TRIM(COALESCE(extra_irn, '')) != ''"
    if col == "executed":
        return "executed = 1"
    if col in ("head_placed", "delivered_weight", "quantity", "head_count", "projected_average_weight", "farm_head_count", "farm_gross_weight", "farm_net_weight", "farm_average_weight", "chick_weight", "age"):
        return f"COALESCE({col}, 0) > 0"
    if col in ("mortality", "doa", "is_sentinel_1899"):
        return f"{col} IS NOT NULL"
    if col in ("delivery_date", "treatment_date_range"):
        return f"TRIM(COALESCE({col}, '')) != '' AND {col} NOT LIKE '%1899%'"
    return f"TRIM(COALESCE({col}, '')) != ''"


def build_live_catalog(db_path=db.DEFAULT_DB_PATH):
    """Enrich ROUTE_CATALOG with live row counts and field-level fill rates from SQLite."""
    db.init_db(db_path)
    routes_out = []
    with db.get_conn(db_path) as conn:
        for rdef in ROUTE_CATALOG:
            tbl = rdef["table"]
            row_cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            fields_out = []
            sum_pct = 0.0
            for f in rdef["fields"]:
                expr = _field_fill_sql(tbl, f["db"])
                ok_cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE {expr}").fetchone()[0] if row_cnt else 0
                pct = round(ok_cnt * 100.0 / row_cnt, 1) if row_cnt else 0.0
                sum_pct += pct
                f_copy = dict(f)
                f_copy["filled"] = ok_cnt
                f_copy["total"] = row_cnt
                f_copy["missing"] = row_cnt - ok_cnt
                f_copy["pct"] = pct
                fields_out.append(f_copy)
            avg_pct = round(sum_pct / len(fields_out), 1) if fields_out else 0.0
            r_copy = dict(rdef)
            r_copy["row_count"] = row_cnt
            r_copy["avg_fill_pct"] = avg_pct
            r_copy["fields"] = fields_out
            routes_out.append(r_copy)

    return {
        "ok": True,
        "generated_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "pipeline_steps": PIPELINE_STEPS,
        "routes": routes_out,
        "completeness": db.compute_dataset_completeness(db_path),
    }


def render_integration_handbook_md(catalog):
    lines = [
        "# Biblioteca de Dados & Guia Executivo de Integração",
        "### MTech → AgroCenter (C.Vale) · Rota por Rota, Campo por Campo",
        "",
        f"> Gerado em **{catalog['generated_at']}** a partir do SQLite (`data/mtech.db`) · Completude geral do dataset: **{catalog['completeness']['overall_pct']}%** (`{catalog['completeness']['overall_filled']:,}` / `{catalog['completeness']['overall_cells']:,}` células).",
        "",
        "---",
        "",
        "## 1. Como Chegamos no DER e no Dossiê 360°",
        "",
        "```mermaid",
        "flowchart LR",
        '  A["1. JSON Bruto\\n(10.692 eventos)"] --> B["2. ETL Higienização\\n(TRIM, ''→NULL, 1899→NULL)"]',
        '  B --> C["3. Chave Canônica\\n[aviario]-[lote]"]',
        '  C --> D["4. Idempotência SHA-1\\n(-521 duplicados)"]',
        '  D --> E["5. DER / SQLite\\n(8 tabelas, FK ON)"]',
        '  E --> F["6. Dossiê 360°\\n(KPIs + SVG + PDF)"]',
        "```",
        "",
    ]
    for s in catalog["pipeline_steps"]:
        lines.append(f"**{s['step']}. {s['title']}** — {s['summary']}  ")
        lines.append(f"  ↳ *Impacto real:* {s['impact']}")
        lines.append("")

    lines += [
        "---",
        "",
        "## 2. Biblioteca Completa (Rota por Rota, Campo por Campo)",
        "",
    ]
    for rt in catalog["routes"]:
        lines += [
            f"### `{rt['route']}` → tabela `{rt['table']}` ({rt['row_count']} reg. · preenchimento médio: **{rt['avg_fill_pct']}%**)",
            f"- **Estágio:** {rt['stage']}",
            f"- **Propósito:** {rt['purpose']}",
            f"- **Junção:** {rt['join_key']}",
            f"- **Idempotência:** {rt['idempotency']}",
            "",
            "| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |",
            "|---|---|---|---:|---|---|---|---|",
        ]
        for f in rt["fields"]:
            sev = {"OK": "✅ OK", "TRATAR_ETL": "🛠️ ETL", "FALHA_ORIGEM": "🚨 ORIGEM"}.get(f["severity"], f["severity"])
            ex = str(f["example"]).replace("|", "\\|")
            lines.append(
                f"| `{f['json']}` | `{f['db']}` | {f['type']} | {f['pct']}% | {sev} | "
                f"{f['meaning']} | {f['etl']} *(Obs.: {f['anomaly']})* | `{ex}` |"
            )
        lines.append("")

    lines += [
        "---",
        "",
        "## 3. Matriz de Falhas Críticas de Implementação (Origem MTech)",
        "",
        "Campos essenciais ao negócio que hoje chegam **não aproveitáveis** por falha de implementação na origem:",
        "",
        "| Rota | Campo | Evidência Real | Impacto no Negócio | Ação Solicitada |",
        "|---|---|---|---|---|",
        "| Todas (envelope) | `executed` | `0 / 10.692` (`0%` `true`) | Fila aparenta represada / sem ACK | Confirmar retorno de processamento no AgroCenter |",
        "| Todas (envelope) | `identifier` / `irn` | `0 / 10.692` (`100% NULL`) | Sem ID único de negócio / registro | Popular `irn` da entidade e do registro |",
        "| `/livechickenweight` | `farmGrossWeight` | `0 / 2.410` (`100% = 0.0`) | Sem conferência de peso bruto × tara | Popular peso bruto na origem |",
        "| `/accommodationdata` | `mortality` | `0 / 454` (`100% = 0`) | Mortalidade inicial invisível | Popular mortalidade no alojamento |",
        "| `/accommodationdata` | `vaccination` | `0 / 454` (`100% ''`) | Sem vacinação de incubatório | Popular ou oficializar uso apenas de `/vaccinationmedication` |",
        "| `/vaccinationmedication` | `lotNo` / `treatmentDateRange` | `3 / 138` (`2,2%` reais) | Rastreabilidade sanitária comprometida | Corrigir envio de lote e eliminar data sentinela `1899` |",
        "| `/fooddelivery` | `deliveryDate` | `146 / 615` (`1899-11-30`) | 23,7% das entregas sem data real | Corrigir origem (hoje convertido para `NULL`) |",
        "| `/fooddelivery` & `/accommodationdata` | Duplicidades | `280` ração (`2.674 t`) + `241` aloj. (`6,6M` aves) | Distorção severa de consumo e aves | Garantir idempotência na origem e manter `UNIQUE INDEX` |",
        "",
    ]
    return "\n".join(lines) + "\n"


def save_integration_handbook_md(out_path=DOCS_MD_PATH, db_path=db.DEFAULT_DB_PATH):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    cat = build_live_catalog(db_path)
    md = render_integration_handbook_md(cat)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md)
    return out_path


def _svg_route_fill_chart(routes):
    w_svg, row_h = 560, 24
    bar_x, bar_max_w = 175, 315
    h_svg = len(routes) * row_h + 14
    elems = []
    for i, r in enumerate(routes):
        y = 8 + i * row_h
        pct = float(r.get("avg_fill_pct") or 0)
        bw = max(2, round((pct / 100.0) * bar_max_w))
        col = COBALT if pct >= 90 else (CYAN if pct >= 75 else GOLD)
        elems.append(
            f'<text x="{bar_x - 8}" y="{y + 13}" text-anchor="end" font-size="8.6" fill="{TEXT}" font-family="ui-monospace, Menlo, monospace">{html.escape(r["route"])}</text>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{bar_max_w}" height="13" rx="3" fill="#E6EEF7"/>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{bw}" height="13" rx="3" fill="{col}"/>'
            f'<text x="{bar_x + bar_max_w + 8}" y="{y + 13}" font-size="8.6" font-weight="700" fill="{COBALT_DARK}">{pct:.1f}%</text>'
        )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_svg} {h_svg}" width="100%" style="display:block;">{"".join(elems)}</svg>'


def export_handbook_pdf(db_path=db.DEFAULT_DB_PATH):
    os.makedirs(EXPORT_DIR, exist_ok=True)
    cat = build_live_catalog(db_path)
    esc = html.escape
    logo_uri = ""
    if os.path.isfile(LOGO_PATH):
        with open(LOGO_PATH, "rb") as f:
            logo_uri = f"data:image/png;base64,{base64.b64encode(f.read()).decode('ascii')}"

    steps_html = "".join(
        f'<div class="step"><div class="snum">{s["step"]}</div><div><strong>{esc(s["title"])}</strong><br/><span>{esc(s["summary"])}</span><br/><em>{esc(s["impact"])}</em></div></div>'
        for s in cat["pipeline_steps"]
    )
    fill_svg = _svg_route_fill_chart(cat["routes"])

    routes_html = ""
    for rt in cat["routes"]:
        trs = ""
        for f in rt["fields"]:
            s_cls = "sev-ok" if f["severity"] == "OK" else ("sev-etl" if f["severity"] == "TRATAR_ETL" else "sev-bad")
            s_lbl = {"OK": "OK", "TRATAR_ETL": "ETL", "FALHA_ORIGEM": "ORIGEM"}[f["severity"]]
            trs += f"""<tr>
              <td><code>{esc(f['json'])}</code></td>
              <td>{esc(f['type'])}</td>
              <td style="text-align:right;font-weight:700;">{f['pct']:.1f}%</td>
              <td><span class="badge {s_cls}">{s_lbl}</span></td>
              <td>{esc(f['meaning'])}</td>
              <td>{esc(f['etl'])}<br/><span class="anom">Obs.: {esc(f['anomaly'])}</span></td>
            </tr>"""
        routes_html += f"""
        <div class="route-block">
          <h3><code>{esc(rt['route'])}</code> · {esc(rt['stage'])} <span class="rcnt">{rt['row_count']} reg. · {rt['avg_fill_pct']:.1f}%</span></h3>
          <p class="rdesc">{esc(rt['purpose'])} <strong>Junção:</strong> {esc(rt['join_key'])}. <strong>Idempotência:</strong> {esc(rt['idempotency'])}</p>
          <table>
            <thead><tr><th style="width:16%;">Campo</th><th style="width:11%;">Tipo</th><th style="width:7%;">%</th><th style="width:8%;">Status</th><th style="width:27%;">Significado de Negócio</th><th style="width:31%;">ETL / Anomalia</th></tr></thead>
            <tbody>{trs}</tbody>
          </table>
        </div>"""

    html_str = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<title>Biblioteca de Dados &amp; Guia de Integração · C.Vale</title>
<style>
  @page {{ size: A4; margin: 11mm 10mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; color: {TEXT}; font-size: 8.2pt; line-height: 1.35; margin: 0; }}
  .hdr {{
    background: linear-gradient(135deg, {COBALT_DARK} 0%, {COBALT} 58%, {CYAN} 100%);
    border-bottom: 4px solid {GOLD};
    color: #fff; padding: 13px 16px; border-radius: 9px;
    display: flex; align-items: center; gap: 12px; margin-bottom: 10px;
  }}
  .logo {{ background: #fff; border-radius: 7px; padding: 4px; width: 48px; height: 48px; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }}
  .logo img {{ width: 40px; height: 40px; object-fit: contain; }}
  .hdr h1 {{ margin: 0 0 2px; font-size: 14.5pt; }}
  .hdr p {{ margin: 0; font-size: 8pt; color: #E0F4FD; }}
  h2 {{ font-size: 10pt; color: {COBALT}; border-bottom: 2px solid {CYAN}; padding-bottom: 2px; margin: 12px 0 6px; text-transform: uppercase; }}
  .box {{ background: {BG_ICE}; border: 1px solid {BORDER}; border-radius: 7px; padding: 8px 10px; margin-bottom: 8px; page-break-inside: avoid; }}
  .step {{ display: flex; gap: 8px; margin-bottom: 5px; font-size: 7.7pt; }}
  .snum {{ background: {COBALT}; color: #fff; width: 18px; height: 18px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-weight: 800; flex-shrink: 0; font-size: 7.5pt; }}
  .step em {{ color: {MUTED}; font-size: 7.2pt; }}
  .route-block {{ page-break-inside: avoid; margin-bottom: 10px; }}
  .route-block h3 {{ margin: 0 0 2px; background: {COBALT_DARK}; color: #fff; padding: 4px 8px; border-radius: 5px 5px 0 0; font-size: 8.6pt; display: flex; justify-content: space-between; align-items: center; }}
  .route-block h3 code {{ color: #E0F4FD; font-family: ui-monospace, Menlo, monospace; }}
  .rcnt {{ background: {GOLD}; color: #fff; padding: 1px 7px; border-radius: 999px; font-size: 7pt; font-weight: 700; }}
  .rdesc {{ margin: 0; padding: 4px 8px; background: {BG_ICE}; border: 1px solid {BORDER}; border-top: 0; font-size: 7.3pt; color: {MUTED}; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 6.9pt; }}
  th {{ background: {COBALT}; color: #fff; text-align: left; padding: 3.5px 4px; font-size: 6.5pt; text-transform: uppercase; }}
  td {{ padding: 3px 4px; border-bottom: 1px solid {BORDER}; vertical-align: top; }}
  tbody tr:nth-child(even) {{ background: #F8FAFC; }}
  code {{ font-family: ui-monospace, Menlo, monospace; font-size: 6.7pt; }}
  .anom {{ color: {MUTED}; font-style: italic; font-size: 6.5pt; }}
  .badge {{ display: inline-block; padding: 1px 4px; border-radius: 3px; font-size: 6.2pt; font-weight: 800; color: #fff; }}
  .sev-ok {{ background: {OK_GREEN}; }}
  .sev-etl {{ background: {GOLD}; }}
  .sev-bad {{ background: {ALERT_RED}; }}
  .footer {{ margin-top: 10px; padding-top: 5px; border-top: 2px solid {GOLD}; font-size: 7pt; color: {MUTED}; text-align: center; }}
</style>
</head>
<body>
  <div class="hdr">
    {f'<div class="logo"><img src="{logo_uri}" alt="C.Vale" /></div>' if logo_uri else ''}
    <div>
      <h1>Biblioteca de Dados &amp; Guia Executivo de Integração</h1>
      <p>MTech → AgroCenter · C.Vale Cooperativa Agroindustrial · Completude Geral: {cat['completeness']['overall_pct']}% · Gerado em {esc(cat['generated_at'])}</p>
    </div>
  </div>

  <h2>1. Como Chegamos no DER e no Dossiê 360°</h2>
  <div class="box">{steps_html}</div>

  <h2>2. Taxa Média de Preenchimento por Rota</h2>
  <div class="box">{fill_svg}</div>

  <h2>3. Biblioteca Completa (Rota por Rota, Campo por Campo)</h2>
  {routes_html}

  <div class="footer">C.Vale · AgroCenter · Integração MTech · Documentação viva gerada em {esc(cat['generated_at'])}</div>
</body>
</html>"""

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(EXPORT_DIR, f"BIBLIOTECA_DADOS_INTEGRACAO_{ts}.pdf")
    try:
        import weasyprint
        weasyprint.HTML(string=html_str).write_pdf(out_path)
    except Exception as exc:
        return {"ok": False, "err": f"Falha ao gerar PDF: {exc}"}

    return {
        "ok": True,
        "path": out_path,
        "filename": os.path.basename(out_path),
        "size_fmt": f"{os.path.getsize(out_path) / 1024:.1f} KB",
    }
