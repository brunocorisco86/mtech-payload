# MER / DER — Integração MTech → AgroCenter

Modelo Entidade-Relacionamento (MER) e Diagrama Entidade-Relacionamento (DER) derivados dos dados reais de `data/raw/integration_mtech_202612211033.json` (`10.692` registros em `7` rotas, `3.625` entidades `complexEntityNo` únicas após `TRIM()`).

---

## 1. Diagrama Entidade-Relacionamento (DER)

```mermaid
erDiagram
    BATCHES ||--o{ INTEGRATION_EVENTS : "referencia (logico)"
    BATCHES ||--o{ FORECAST_ACCOMMODATIONS : "tem previsao"
    BATCHES ||--o{ ACCOMMODATION_DATA : "registra alojamento"
    BATCHES ||--o{ FOOD_DELIVERIES : "recebe racao"
    BATCHES ||--o{ VACCINATION_MEDICATIONS : "recebe tratamento"
    BATCHES ||--o{ SCHEDULED_SLAUGHTERS : "agenda abate"
    BATCHES ||--o{ LIVE_CHICKEN_WEIGHTS : "pesa frango vivo"

    BATCHES {
        TEXT complex_entity_no PK "TRIM() do payload"
        TEXT raw_complex_entity_no "valor original"
        INTEGER is_spot_ext "1 se contem EXT"
        INTEGER in_batch_route "1 se veio de /batch"
        TEXT first_seen_at
        TEXT last_seen_at
    }

    INTEGRATION_EVENTS {
        TEXT id PK "UUID origem"
        TEXT created_at
        TEXT route "7 rotas"
        TEXT operation "Post"
        INTEGER executed "0 ou 1"
        TEXT identifier "NULLABLE (100% null hoje)"
        TEXT irn "NULLABLE (100% null hoje)"
        TEXT complex_entity_no FK
        TEXT raw_document "JSON string"
        TEXT source_file
    }

    FORECAST_ACCOMMODATIONS {
        INTEGER row_id PK
        TEXT event_id FK "NULLABLE p/ CRUD manual"
        TEXT complex_entity_no FK
        TEXT date_moved_in
        TEXT time_moved_in
        REAL head_placed
    }

    ACCOMMODATION_DATA {
        INTEGER row_id PK
        TEXT event_id FK
        TEXT complex_entity_no FK
        TEXT trans_date
        TEXT hatchery
        TEXT breed_name
        REAL age
        INTEGER head_placed
        INTEGER mortality
        REAL chick_weight
        TEXT vaccination
    }

    FOOD_DELIVERIES {
        INTEGER row_id PK
        TEXT event_id FK
        TEXT complex_entity_no FK
        TEXT delivery_date
        TEXT feed_type_no
        TEXT feed_type_name
        REAL delivered_weight
        TEXT vehicle_no
        TEXT extra_irn "schema drift"
        TEXT extra_creation_date "schema drift"
    }

    VACCINATION_MEDICATIONS {
        INTEGER row_id PK
        TEXT event_id FK
        TEXT complex_entity_no FK
        TEXT product_type
        TEXT product_sku
        TEXT lot_no
        INTEGER quantity
        TEXT withdrawal_days
        TEXT treatment_date_range
        INTEGER is_sentinel_1899
    }

    SCHEDULED_SLAUGHTERS {
        INTEGER row_id PK
        TEXT event_id FK
        TEXT complex_entity_no FK
        TEXT date_sold
        TEXT start_date_catch
        TEXT date_feeders_raised
        TEXT gta_number
        TEXT gta_series
        REAL head_count
        REAL projected_average_weight
        TEXT table_name
    }

    LIVE_CHICKEN_WEIGHTS {
        INTEGER row_id PK
        TEXT event_id FK
        TEXT complex_entity_no FK
        TEXT fiscal_note
        TEXT drive_to_farm_vehicle_no
        INTEGER farm_head_count
        INTEGER doa
        REAL farm_gross_weight
        REAL farm_net_weight
        REAL farm_average_weight
    }
```

---

## 2. Regras de Negócio da Chave Composta (`complexEntityNo`)

A chave segue o padrão **`estrutura-lote-nucleo`** (ex.: `1002-61-N227`):
- `1002` → **estrutura** (número do aviário)
- `61` → **lote** (quantidade/sequência de lotes que o aviário fez)
- `N227` → **núcleo** (identificação da granja — conjunto de 1 ou mais aviários)

**Regra de unificação:** quando um registro vier apenas como `1002-61` (sem núcleo), ele é tratado como **o mesmo lote/aviário** que `1002-61-N227` através de `base_key = 'estrutura-lote'`.

Nos dados reais (`3.625` strings originais → **`2.625` lotes canônicos**):
- **`1.000`** lotes apresentam ambas as variantes (curta e completa).
- **`0`** conflitos de núcleo.

### Impacto no Overlap com `/batch`

| Rota | Tabela SQLite | Únicos | Overlap Bruto | Overlap Unificado (`base_key`) |
|---|---|---:|---:|---:|
| `/accommodationdata` | `accommodation_data` | 213 | 0 (0,0%) | **213 (100,0%)** |
| `/vaccinationmedication` | `vaccination_medications` | 32 | 0 (0,0%) | **31 (96,9%)** |
| `/fooddelivery` | `food_deliveries` | 286 | 0 (0,0%) | **271 (94,8%)** |
| `/forecastaccommodation` | `forecast_accommodations` | 2.158 | 1.719 (79,7%) | **1.719 (79,7%)** |
| `/scheduledslaughter` | `scheduled_slaughters` | 329 | 64 (19,5%) | **64 (19,5%)** |
| `/livechickenweight` | `live_chicken_weights` | 361 | 25 (6,9%) | **25 (6,9%)** |

> **Decisão de modelagem:** Como os eventos operacionais chegam fora de ordem ou em janelas distintas, qualquer `complex_entity_no` ausente em `/batch` é auto-inserido em `batches` com `in_batch_route = 0`. Assim, o banco mantém `PRAGMA foreign_keys = ON` com 100% de integridade referencial e ainda permite filtrar lotes órfãos.

---

## 3. Dicionário de Qualidade e Anomalias

- **Cabeçalho nulo:** `identifier` e `irn` são `null` em **10.692 / 10.692** registros em todas as rotas.
- **Frango spot (`EXT`):** `1.048` em `/batch`, `81` em `/forecastaccommodation`, `46` em `/scheduledslaughter`, `42` em `/livechickenweight` (total `1.217`).
- **Padding CHAR:** `4.203` registros possuem espaços à direita em `complexEntityNo`. No SQLite, `complex_entity_no` é armazenado com `TRIM()` e `raw_complex_entity_no` preserva o valor original.
- **`/fooddelivery` schema drift:** 2 registros possuem campos extras `irn` e `creationDate` (mapeados em `extra_irn` e `extra_creation_date`).
- **`/vaccinationmedication`:** 135/138 registros têm `treatmentDateRange` com data sentinela `Nov 30 1899` (`is_sentinel_1899 = 1`) e `lotNo` em branco.
- **`/livechickenweight`:** `farmGrossWeight = 0.0` em 2.410/2.410 registros e `fiscalNote` em branco nos 42 registros `EXT`.
- **`/accommodationdata`:** `vaccination` em branco em 454/454 e `chickWeight <= 0` em 14 registros.
- **`/scheduledslaughter`:** `gtaNumber` e `gtaSeries` vazios em 2 registros.

---

## 4. DDL SQL (SQLite)

O DDL executável é a fonte única de verdade em [`mtech_payload/db.py`](../mtech_payload/db.py) (`DDL_SQL`).
