# Biblioteca de Dados & Guia Executivo de Integração
### MTech → AgroCenter (C.Vale) · Rota por Rota, Campo por Campo

> Gerado em **22/12/2026 22:35** a partir do SQLite (`data/mtech.db`) · Completude geral do dataset: **74.2%** (`100,939` / `136,053` células).

---

## 1. Como Chegamos no DER e no Dossiê 360°

```mermaid
flowchart LR
  A["1. JSON Bruto\n(10.692 eventos)"] --> B["2. ETL Higienização\n(TRIM, →NULL, 1899→NULL)"]
  B --> C["3. Chave Canônica\n[aviario]-[lote]"]
  C --> D["4. Idempotência SHA-1\n(-521 duplicados)"]
  D --> E["5. DER / SQLite\n(8 tabelas, FK ON)"]
  E --> F["6. Dossiê 360°\n(KPIs + SVG + PDF)"]
```

**1. Ingestão Bruta & Auditoria** — Carrega 100% do JSON original em integration_events preservando raw_document sem perda.  
  ↳ *Impacto real:* 10.692 eventos em 7 rotas (~5h de janela: 18/12/2026 17:25–22:44Z).

**2. Higienização ETL (TRIM & 1899 → NULL)** — Aplica TRIM() global em textos, converte '' em NULL, TIME(7) para HH:MM e datas sentinela 1899 para NULL.  
  ↳ *Impacto real:* 281 datas 1899 convertidas (146 em ração + 135 em vacinação) e 0 padding CHAR nas tabelas analíticas.

**3. Chave Canônica [aviario]-[lote]** — Separa estrutura-lote-nucleo e remove o sufixo [nucleo] para junção entre rotas; identifica EXT (spot) e Matrizes (P*/R*).  
  ↳ *Impacto real:* 3.625 chaves brutas → 2.625 lotes canônicos (0 conflitos de núcleo); /accommodationdata sobe de 0% para 100%.

**4. Idempotência SHA-1** — Cria chave natural determinística com UNIQUE INDEX e INSERT OR IGNORE nas rotas com reenvios duplicados.  
  ↳ *Impacto real:* -280 duplicados em ração (-2.674 t infladas) e -241 em alojamento (-6,6M aves infladas).

**5. DER Relacional (SQLite)** — 8 tabelas com PRAGMA foreign_keys = ON e auto-UPSERT em batches para eventos que chegam sem /batch na janela.  
  ↳ *Impacto real:* 2.175 lotes com /batch + 450 auto-criados = integridade referencial 100% válida.

**6. Dossiê 360° & Completude** — Consolida previsão, alojamento, ração, vacinação, abate LHS e pesagem por lote, com gráficos SVG e % de preenchimento.  
  ↳ *Impacto real:* 18 lotes com 4 rotas, 360 com ≥ 3 rotas; completude geral do dataset: 74,7%.

---

## 2. Biblioteca Completa (Rota por Rota, Campo por Campo)

### `* (envelope)` → tabela `integration_events` (10692 reg. · preenchimento médio: **62.5%**)
- **Estágio:** Auditoria / Fila de Integração
- **Propósito:** Envelope bruto da fila integration_mtech. Guarda o metadado de transporte e o JSON original (raw_document) intacto para rastreabilidade e reprocessamento.
- **Junção:** base_key ([aviario]-[lote])
- **Idempotência:** PK natural id (UUID da fila). Atenção: NÃO correlaciona entidades entre rotas.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `id` | `id` | UUID (TEXT) | 100.0% | ✅ OK | Identificador único da mensagem na fila de integração. | Usar como PK da tabela de eventos e idempotência de transporte. *(Obs.: 0% overlap entre rotas (identifica a mensagem, não o lote).)* | `e285c441-3347-48f6-824d-1f7e13286f1a` |
| `created_at` | `created_at` | ISO-8601 (TEXT) | 100.0% | ✅ OK | Timestamp em que o evento foi gravado na fila integration_mtech. | Armazenar em UTC (ISO-8601). Usar para monitorar janela de extração. *(Obs.: Dump cobre janela estreita de ~5h (18/12/2026 17:25–22:44Z).)* | `2026-12-18T17:30:35.440Z` |
| `route` | `route` | TEXT | 100.0% | ✅ OK | Endpoint/interface MTech que originou o evento. | Indexar para roteamento e monitoramento por interface. *(Obs.: 7 rotas neste dump.)* | `/scheduledslaughter` |
| `operation` | `operation` | TEXT | 100.0% | ✅ OK | Operação REST pretendida no destino. | Validar operações suportadas. *(Obs.: 100% 'Post' neste dump (sem Put/Delete).)* | `Post` |
| `executed` | `executed` | BOOL / INT | 0.0% | 🚨 ORIGEM | Flag indicando se o evento já foi confirmado como processado no AgroCenter. | Atualizar para true/1 após ACK de processamento. *(Obs.: CRÍTICO: 0/10.692 (0%) com executed=true.)* | `false` |
| `identifier` | `identifier` | TEXT (NULL) | 0.0% | 🚨 ORIGEM | Identificador de negócio da entidade no envelope (essencial para correlação). | Não usar como chave obrigatória enquanto a origem não popular. *(Obs.: CRÍTICO: 100% NULL (falha de implementação na origem).)* | `null` |
| `irn` | `irn` | UUID (NULL) | 0.0% | 🚨 ORIGEM | Internal Record Number (chave única interna da MTech). | Não usar como FK enquanto vier nulo; cobrar preenchimento da MTech. *(Obs.: CRÍTICO: 100% NULL (falha de implementação na origem).)* | `null` |
| `document` | `raw_document` | JSON String | 100.0% | 🛠️ ETL | Corpo do payload específico de cada rota, serializado como string JSON dentro do envelope. | Fazer json.loads() na ingestão e preservar original em raw_document. *(Obs.: Requer parse duplo no consumidor.)* | `{"complexEntityNo": "132-181-N326"}` |

### `/batch` → tabela `batches` (3625 reg. · preenchimento médio: **100.0%**)
- **Estágio:** 1. Cadastro / Vínculo de Lote
- **Propósito:** Entidade central que identifica o aviário e o lote. Alimentada pela rota /batch e por auto-UPSERT quando um lote aparece em rotas operacionais sem cadastro prévio na janela.
- **Junção:** PK natural lógica: base_key ([aviario]-[lote])
- **Idempotência:** 0 duplicados em /batch; pares EXT (ex.: 493EXT-39-A e 493EXT-39) unificados via base_key.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no / base_key` | TEXT | 100.0% | 🛠️ ETL | Chave composta estrutura-lote-nucleo (ex.: 1002-61-N227 = aviário 1002, lote 61, núcleo N227). Sufixo EXT = frango spot; prefixo P*/R* = Matrizes. | Aplicar TRIM(), quebrar em estrutura/lote/nucleo e usar base_key=[aviario]-[lote] para JOIN. *(Obs.: 524 pares EXT com '-A' (workaround de campo NOT NULL sem valor de negócio) e 450 lotes operacionais sem /batch na janela.)* | `1002-61-N227` |

### `/forecastaccommodation` → tabela `forecast_accommodations` (2158 reg. · preenchimento médio: **100.0%**)
- **Estágio:** 2. Previsão de Alojamento
- **Propósito:** Planejamento prévio de entrada de pintinhos nos aviários (data, horário e quantidade prevista).
- **Junção:** FK base_key ([aviario]-[lote]) · 80% overlap com /batch
- **Idempotência:** 0 duplicados exatos. Candidata natural forte: (base_key, date_moved_in) com 0 colisões.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no` | TEXT | 100.0% | 🛠️ ETL | Chave composta do lote previsto. | TRIM() + derivar base_key. *(Obs.: 2.156/2.158 vinham com padding CHAR à direita.)* | `447-132-N197` |
| `dateMovedIn` | `date_moved_in` | DATE (TEXT) | 100.0% | ✅ OK | Data prevista de alojamento do lote. | Armazenar ISO YYYY-MM-DD. *(Obs.: Cobre de 2026-10-15 a 2027-12-31.)* | `2026-12-03` |
| `timeMovedIn` | `time_moved_in` | TIME(7) (TEXT) | 100.0% | 🛠️ ETL | Horário previsto de entrega/alojamento. | Formatar para HH:MM na exibição (remover .0000000). *(Obs.: Formato bruto SQL Server TIME(7).)* | `14:00:00.0000000` |
| `headPlaced` | `head_placed` | FLOAT / REAL | 100.0% | 🛠️ ETL | Quantidade prevista de aves a alojar. | Tratar como inteiro na exibição (sem casas decimais). *(Obs.: Origem envia como float (ex.: 18000.0).)* | `18000.0` |

### `/accommodationdata` → tabela `accommodation_data` (213 reg. · preenchimento médio: **88.4%**)
- **Estágio:** 3. Alojamento Real
- **Propósito:** Registro efetivo do alojamento dos pintinhos saídos do incubatório (linhagem, peso do pintinho, idade da matriz e quantidade alojada).
- **Junção:** FK base_key ([aviario]-[lote]) · 100% overlap com /batch e previsão
- **Idempotência:** CRÍTICO: 241 duplicados (53,1%, até 12× iguais, -6,6M aves infladas!). Protegido por idempotency_key SHA-1.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no` | TEXT | 100.0% | 🛠️ ETL | Chave curta [aviario]-[lote] do lote alojado. | TRIM() + base_key (sem núcleo, casa 100% com /batch). *(Obs.: 114/454 vinham com padding CHAR.)* | `955-66` |
| `transDate` | `trans_date` | DATE (TEXT) | 100.0% | ✅ OK | Data efetiva do alojamento. | Armazenar ISO YYYY-MM-DD. *(Obs.: Cobre 2026-12-01 a 2026-12-18 (lotes jovens).)* | `2026-12-01` |
| `hatchery` | `hatchery` | TEXT | 100.0% | ✅ OK | Código e nome do incubatório de origem. | TRIM(). *(Obs.: Valor único no dump: 0062-INCUBATÓRIO C.VALE.)* | `0062-INCUBATÓRIO C.VALE` |
| `breedName` | `breed_name` | TEXT | 100.0% | 🛠️ ETL | Código e linhagem genética das aves. | TRIM() obrigatório. *(Obs.: 268/454 com padding CHAR à direita.)* | `22-ROSS AP` |
| `age` | `age` | REAL (semanas) | 100.0% | ✅ OK | Idade das matrizes em semanas (regra oficial: normalmente 25 a 72 semanas). | Exibir como 'Idade Matriz (sem.)'. *(Obs.: Payload varia de 25,0 a 60,64 semanas.)* | `37.0` |
| `headPlaced` | `head_placed` | INT | 100.0% | ✅ OK | Quantidade real de aves alojadas. | Deduplicar antes de somar (evitar inflar 2×+). *(Obs.: Sem zeros; porém duplicação inflava 6,6M aves.)* | `27600` |
| `mortality` | `mortality` | INT | 100.0% | 🚨 ORIGEM | Mortalidade no alojamento / transporte do pintinho. | Monitorar; cobrar integração real da origem. *(Obs.: CRÍTICO: 100% zerado (0 em 454/454) — falha de implementação.)* | `0` |
| `chickWeight` | `chick_weight` | REAL (kg) | 95.3% | 🛠️ ETL | Peso médio do pintinho de 1 dia em kg (0,045 kg = 45,0 g). | Exibir em gramas ('45,0 g') preservando kg no banco; alertar quando <= 0. *(Obs.: 14/454 registros com peso zerado (0).)* | `0.045` |
| `vaccination` | `vaccination` | TEXT | 0.0% | 🚨 ORIGEM | Vacinação aplicada no incubatório / alojamento. | Converter '' para NULL; cobrar origem. *(Obs.: CRÍTICO: 100% vazio (0/454) — falha de implementação.)* | `''` |

### `/fooddelivery` → tabela `food_deliveries` (335 reg. · preenchimento médio: **82.0%**)
- **Estágio:** 4. Entregas de Ração
- **Propósito:** Entregas de ração para os aviários (100% entregas positivas — sem devoluções, retornos ou estornos neste dump). Inclui 6 entregas para Matrizes (RM*).
- **Junção:** FK base_key ([aviario]-[lote]) · 95% overlap com /batch
- **Idempotência:** CRÍTICO: 280 duplicados (45,5%, até 4× iguais, -2.674 t infladas!). Protegido por idempotency_key SHA-1.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no` | TEXT | 100.0% | 🛠️ ETL | Chave curta [aviario]-[lote]; prefixos P*/R* indicam Matrizes. | TRIM() + base_key + flag is_matrix. *(Obs.: 611/615 com padding CHAR à direita.)* | `709-104` |
| `deliveryDate` | `delivery_date` | DATE (TEXT) | 74.0% | 🛠️ ETL | Data da entrega da ração. | Converter '1899-11-30' para SQL NULL. *(Obs.: 146/615 (23,7%) com data sentinela 1899-11-30.)* | `2026-12-18` |
| `feedTypeNo` | `feed_type_no` | TEXT | 100.0% | 🛠️ ETL | Código do tipo de ração (RFCPI, RFCI1, RFCI2, RFCC, RFCA = corte; RM* = matriz). | TRIM() + marcar is_matrix=1 quando começar com RM. *(Obs.: 226/615 com padding CHAR.)* | `RFCC` |
| `feedTypeName` | `feed_type_name` | TEXT | 100.0% | 🛠️ ETL | Descrição do tipo de ração. | TRIM(). *(Obs.: 325/615 com padding CHAR.)* | `RACAO FRANGO CORTE CRESCIMENTO` |
| `deliveredWeight` | `delivered_weight` | REAL (kg) | 100.0% | ✅ OK | Peso entregue de ração em kg (sempre positivo neste dump). | Deduplicar antes de somar. *(Obs.: Faixa 500 a 26.024 kg; duplicação inflava 2.674 t.)* | `17973.0` |
| `vehicleNo` | `vehicle_no` | TEXT | 99.4% | 🛠️ ETL | Placa do caminhão que entregou a ração. | TRIM(); '' → NULL. *(Obs.: 2 registros com placa vazia (coincidem com schema drift).)* | `UBZ2H43` |
| `irn / creationDate` | `extra_irn / extra_creation_date` | TEXT (drift) | 0.6% | 🛠️ ETL | Campos extras presentes apenas em 2 registros (schema drift). | Aceitar de forma tolerante em colunas opcionais e alinhar contrato. *(Obs.: Presentes só em 2/615 registros (UUIDs não cruzam com outras rotas).)* | `70c33044-52dc-492c-bc76-c9b6bba18fab` |

### `/vaccinationmedication` → tabela `vaccination_medications` (138 reg. · preenchimento médio: **72.1%**)
- **Estágio:** 5. Vacinação e Medicação
- **Propósito:** Aplicações sanitárias, vacinas e medicamentos no lote (controle de carência e rastreabilidade).
- **Junção:** FK base_key ([aviario]-[lote]) · 97% overlap com /batch
- **Idempotência:** 0 duplicados exatos. Sem PK natural confiável pois 135/138 estão sem lote e sem data real.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no` | TEXT | 100.0% | 🛠️ ETL | Chave curta [aviario]-[lote]. | TRIM() + base_key. *(Obs.: 56/138 com padding CHAR.)* | `1211-32` |
| `productType` | `product_type` | TEXT | 100.0% | 🛠️ ETL | Categoria do insumo aplicado (Medication / FieldProduct). | TRIM(). *(Obs.: 66/138 com padding CHAR.)* | `Medication` |
| `productSKU` | `product_sku` | TEXT | 100.0% | 🛠️ ETL | Código SAP do produto + nome do produto concatenados (mantido campo único para alinhamento com stakeholders). | TRIM() apenas (manter concatenado). *(Obs.: 118/138 com padding CHAR à direita.)* | `368002  VETANCID PÓ` |
| `lotNo` | `lot_no` | TEXT | 2.2% | 🚨 ORIGEM | Número do lote de fabricação do medicamento/vacina. | TRIM(); apenas espaços → NULL. *(Obs.: CRÍTICO: 135/138 (97,8%) em branco — prejudica rastreabilidade.)* | `A26/0180` |
| `quantity` | `quantity` | INT | 100.0% | ✅ OK | Quantidade aplicada do produto. | Armazenar como inteiro. *(Obs.: Faixa 1 a 100.)* | `7` |
| `withdrawalDays` | `withdrawal_days` | TEXT / INT | 100.0% | ✅ OK | Dias de carência sanitária pré-abate. | TRIM(). *(Obs.: Valores '0', '4', '6'.)* | `0` |
| `treatmentDateRange` | `treatment_date_range` | TEXT (range) | 2.2% | 🚨 ORIGEM | Período inicial/final de aplicação do tratamento. | 1899 → SQL NULL (preservar is_sentinel_1899=1); datas válidas → DD/MM/YYYY a DD/MM/YYYY. *(Obs.: CRÍTICO: 135/138 (97,8%) com 'Nov 30 1899'.)* | `09/12/2026 a 13/12/2026` |

### `/scheduledslaughter` → tabela `scheduled_slaughters` (2214 reg. · preenchimento médio: **100.0%**)
- **Estágio:** 6. Agendamento de Abate (LHS)
- **Propósito:** Programação de cargas individuais de apanha e abate vinda do módulo LHS (LiveHaul System) da MTech.
- **Junção:** FK base_key ([aviario]-[lote]) · 19% overlap com /batch (lotes antigos)
- **Idempotência:** 0 duplicados exatos. Candidata natural: (base_key, gta_number, gta_series) — 2 GTAs vazias.

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no` | TEXT | 100.0% | ✅ OK | Chave completa [aviario]-[lote]-[nucleo]. | TRIM() + base_key. *(Obs.: 0 padding nesta rota.)* | `978-68-N53` |
| `dateSold` | `date_sold` | DATE (TEXT) | 100.0% | ✅ OK | Data programada para venda/abate. | Armazenar ISO YYYY-MM-DD. *(Obs.: Cobre 2026-12-02 a 2026-12-21.)* | `2026-12-21` |
| `startDateCatch` | `start_date_catch` | DATE (TEXT) | 100.0% | ✅ OK | Data prevista de início da apanha no aviário. | Armazenar ISO YYYY-MM-DD. *(Obs.: —)* | `2026-12-21` |
| `dateFeedersRaised` | `date_feeders_raised` | DATE (TEXT) | 100.0% | ✅ OK | Data de levantamento de comedouros (início do jejum pré-abate). | Armazenar ISO YYYY-MM-DD. *(Obs.: —)* | `2026-12-21` |
| `gtaNumber` | `gta_number` | TEXT | 99.9% | 🛠️ ETL | Número da Guia de Trânsito Animal (GTA). | TRIM() obrigatório. NÃO aplicar regra '1899→NULL' aqui (existe GTA válida '21899'!). *(Obs.: 93 com padding CHAR; 2 vazias.)* | `19865` |
| `gtaSeries` | `gta_series` | TEXT | 99.9% | 🛠️ ETL | Série da GTA. | TRIM(); '' → NULL. *(Obs.: 2 vazias (mesmos registros sem GTA).)* | `AK` |
| `headCount` | `head_count` | REAL (aves) | 100.0% | 🛠️ ETL | Quantidade de aves agendadas na carga individual. | Exibir como inteiro. *(Obs.: Origem envia como float (ex.: 3780.0).)* | `3780.0` |
| `projectedAverageWeight` | `projected_average_weight` | REAL (kg) | 100.0% | 🛠️ ETL | Peso médio projetado da ave na carga (kg). | Formatar com 3 casas decimais (ex.: 3,535 kg). *(Obs.: Origem envia 6 casas decimais.)* | `3.535153` |
| `tableName` | `table_name` | TEXT | 100.0% | ✅ OK | Metadado fixo indicando a tabela de origem no módulo LHS (LiveHaul System) da MTech. | Manter para auditoria técnica. *(Obs.: Valor único: 'LhsProjectedFarmSchedules'.)* | `LhsProjectedFarmSchedules` |

### `/livechickenweight` → tabela `live_chicken_weights` (2410 reg. · preenchimento médio: **87.3%**)
- **Estágio:** 7. Pesagem de Frango Vivo (Cargas)
- **Propósito:** Resultado real de pesagem de cada carga individual de frango vivo enviada ao abatedouro (peso líquido, médio, aves e DOA).
- **Junção:** FK base_key ([aviario]-[lote]) · 7% overlap com /batch (lotes antigos)
- **Idempotência:** 0 duplicados por (ce, nf, vehicle, heads, net_weight).

| Campo JSON | Coluna SQLite | Tipo | Preench. | Status | Significado de Negócio | Regra ETL / Anomalia | Exemplo |
|---|---|---|---:|---|---|---|---|
| `complexEntityNo` | `complex_entity_no` | TEXT | 100.0% | 🛠️ ETL | Chave completa [aviario]-[lote]-[nucleo]. | TRIM() + base_key. *(Obs.: 1.266/2.410 com padding CHAR.)* | `1323-10-N407` |
| `fiscalNote` | `fiscal_note` | TEXT | 98.3% | 🛠️ ETL | Nota fiscal emitida pelo produtor (numeração local por produtor — repete entre granjas!). | TRIM(); NÃO usar como PK global. Usar junto com base_key/veículo. *(Obs.: 2.410/2.410 com padding CHAR; 42 vazias (100% lotes EXT); 413 NFs repetidas entre produtores.)* | `000000495` |
| `driveToFarmVehicleNo` | `drive_to_farm_vehicle_no` | TEXT | 100.0% | ✅ OK | Placa do caminhão que realizou a carga. | TRIM(). *(Obs.: —)* | `RHE3B03` |
| `farmHeadCount` | `farm_head_count` | INT | 100.0% | ✅ OK | Quantidade real de aves carregadas na carga. | Armazenar como inteiro. *(Obs.: Faixa 329 a 4.320 aves/carga.)* | `3240` |
| `doa` | `doa` | INT | 100.0% | ✅ OK | Dead on Arrival — aves mortas no transporte/chegada. | Calcular DOA % = doa / farm_head_count. *(Obs.: Faixa 0 a 145 aves/carga.)* | `5` |
| `farmGrossWeight` | `farm_gross_weight` | REAL (kg) | 0.0% | 🚨 ORIGEM | Peso bruto da carga (essencial para conferência de tara/líquido). | Usar farm_net_weight enquanto não corrigido na origem. *(Obs.: CRÍTICO: 100% zerado (0.0 em 2.410/2.410) — falha de implementação.)* | `0.0` |
| `farmNetWeight` | `farm_net_weight` | REAL (kg) | 100.0% | ✅ OK | Peso líquido vivo da carga (kg). | Base para cálculo de peso médio ponderado do lote. *(Obs.: Faixa 1.310 a 15.080 kg.)* | `12050.0` |
| `farmAverageWeight` | `farm_average_weight` | REAL (kg) | 100.0% | 🛠️ ETL | Peso médio real por ave na carga (kg). | Formatar com 3 casas decimais (ex.: 3,719 kg). *(Obs.: Origem envia até 10 casas decimais.)* | `3.7191358024` |

---

## 3. Matriz de Falhas Críticas de Implementação (Origem MTech)

Campos essenciais ao negócio que hoje chegam **não aproveitáveis** por falha de implementação na origem:

| Rota | Campo | Evidência Real | Impacto no Negócio | Ação Solicitada |
|---|---|---|---|---|
| Todas (envelope) | `executed` | `0 / 10.692` (`0%` `true`) | Fila aparenta represada / sem ACK | Confirmar retorno de processamento no AgroCenter |
| Todas (envelope) | `identifier` / `irn` | `0 / 10.692` (`100% NULL`) | Sem ID único de negócio / registro | Popular `irn` da entidade e do registro |
| `/livechickenweight` | `farmGrossWeight` | `0 / 2.410` (`100% = 0.0`) | Sem conferência de peso bruto × tara | Popular peso bruto na origem |
| `/accommodationdata` | `mortality` | `0 / 454` (`100% = 0`) | Mortalidade inicial invisível | Popular mortalidade no alojamento |
| `/accommodationdata` | `vaccination` | `0 / 454` (`100% ''`) | Sem vacinação de incubatório | Popular ou oficializar uso apenas de `/vaccinationmedication` |
| `/vaccinationmedication` | `lotNo` / `treatmentDateRange` | `3 / 138` (`2,2%` reais) | Rastreabilidade sanitária comprometida | Corrigir envio de lote e eliminar data sentinela `1899` |
| `/fooddelivery` | `deliveryDate` | `146 / 615` (`1899-11-30`) | 23,7% das entregas sem data real | Corrigir origem (hoje convertido para `NULL`) |
| `/fooddelivery` & `/accommodationdata` | Duplicidades | `280` ração (`2.674 t`) + `241` aloj. (`6,6M` aves) | Distorção severa de consumo e aves | Garantir idempotência na origem e manter `UNIQUE INDEX` |

