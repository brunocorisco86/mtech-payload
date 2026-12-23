# Guia de Tratamento de Dados — Integração MTech → AgroCenter
### Visão da Área de Negócio para Desenvolvedores

> Baseado na análise real do payload `data/raw/integration_mtech_202612211033.json` (`10.692` eventos em `7` rotas, `3.625` chaves brutas → `2.625` lotes canônicos).

---

## 1. Regra Principal: Chave Composta do Lote (`complexEntityNo`)

A chave segue o formato **`estrutura-lote-nucleo`**, exemplo: **`1002-61-N227`**

| Parte | Exemplo | Significado de Negócio |
|---|---|---|
| **Estrutura** | `1002` | Número do aviário |
| **Lote** | `61` | Sequência / quantidade de lotes produzidos por aquele aviário |
| **Núcleo** | `N227` | Identificação da granja (conjunto de 1 ou mais aviários) |

### Regra de Unificação (Obrigatória)
- Se uma rota enviar apenas `1002-61` (sem o sufixo `-N227`), ela se refere ao **mesmo aviário/lote** que `1002-61-N227`.
- Utilize sempre a chave canônica **`base_key = estrutura-lote`** (após `TRIM()`) para cruzamentos (`JOIN`) entre rotas.
- **Resultado validado nos dados reais:** `1.000` lotes possuíam ambas as variantes (`curta` e `com núcleo`), com **`0` conflitos de núcleo**. A taxa de conciliação com `/batch` saltou de `0%` para:
  - `/accommodationdata`: **100,0% (213/213)**
  - `/vaccinationmedication`: **96,9% (31/32)**
  - `/fooddelivery`: **94,8% (271/286)**

---

## 2. Classificação de Frango Spot (`EXT`)

Registros cujo `complexEntityNo` contenha **`EXT`** (ex.: `493EXT-39-A`) representam **lotes de frango spot**.

| Rota | Registros `EXT` | Total | % |
|---|---:|---:|---:|
| `/batch` | **1.048** | 2.703 | 38,8% |
| `/forecastaccommodation` | 81 | 2.158 | 3,8% |
| `/scheduledslaughter` | 46 | 2.214 | 2,1% |
| `/livechickenweight` | 42 | 2.410 | 1,7% |

**Como tratar:**
- Disponibilizar filtro/toggle para **ocultar lotes `EXT` em `/batch` por padrão**, evitando ruído nas visões de lotes integrados regulares.
- **Atenção:** os `42` registros `EXT` em `/livechickenweight` correspondem exatamente aos `42` registros com `fiscalNote` em branco — validar regra fiscal específica para frango spot.

---

## 3. Normalizações Obrigatórias na Ingestão (ETL)

| # | Problema / Formato de Origem | Rotas Afetadas | Qtd. Afetada | Tratamento Recomendado para Devs |
|---:|---|---|---:|---|
| **1** | **Padding `CHAR` (`'709-104 '`)** | `/fooddelivery`, `/forecastaccommodation`, `/accommodationdata`, `/livechickenweight` | `4.203` | Aplicar **`TRIM()`** em `complexEntityNo` e em campos texto (`feedTypeNo`, `fiscalNote`, `breedName`, `productSKU`, `productType`, `lotNo`). **Preservar o valor bruto apenas em log/auditoria.** |
| **2** | **Hora `TIME(7)` (`14:00:00.0000000`)** | `/forecastaccommodation` | `2.158` | Truncar/formatar para **`HH:MM`** (ex.: `14:00`) na exibição e APIs de negócio. |
| **3** | **Data sentinela `1899` (`1899-11-30` / `Nov 30 1899`)** | `/vaccinationmedication` e `/fooddelivery` | `135/138` vac. + `146/615` ração | Tratar qualquer ocorrência contendo `1899` como **`NULL`** (ausência de data na origem Delphi/SQL). Converter datas válidas (`Dec  9 2026 12:00AM/Dec 13 2026 12:00AM`) para ISO (`YYYY-MM-DD`) e exibir em pt-BR (`09/12/2026 a 13/12/2026`). |
| **4** | **Excesso de casas decimais (`3.269333`)** | `/scheduledslaughter` | `2.214` | Arredondar/formatar `projectedAverageWeight` (e `farmAverageWeight`) com **3 casas decimais** (`3.269 kg`). |
| **5** | **Cabeçalhos `identifier` e `irn` nulos** | Todas as 7 rotas | `10.692 / 10.692` | **Não usar `identifier` ou `irn` como chave única ou obrigatória.** Utilizar `id` (UUID) para idempotência do evento e `base_key` (`estrutura-lote`) para o lote. |
| **6** | **Eventos fora de ordem / sem `/batch`** | Todas as operacionais | `450` lotes canônicos | Fazer **`UPSERT`** da entidade pai (`batches`) antes de gravar eventos filhos, marcando `in_batch_route = 0` quando não houver cadastro prévio em `/batch`. Nunca rejeitar evento operacional válido por ausência de `/batch` na mesma janela. |
| **7** | **Payloads idênticos duplicados** | Várias rotas | `521` | Implementar deduplicação por hash canônico do `document` + `route` (além da PK `id`), pois a origem reenvia o mesmo conteúdo com UUIDs diferentes. |
| **8** | **Fila com `executed = false`** | Todas as 7 rotas | `10.692 / 10.692` | Confirmar atualização de status/ACK no consumidor AgroCenter para evitar reprocessamento infinito. |

---

## 4. Anomalias Específicas por Rota

| Rota | Anomalia | Qtd. | Ação sugerida (Origem / Consumidor) |
|---|---|---:|---|
| `/livechickenweight` | `farmGrossWeight = 0.0` | `2.410` | Validar preenchimento na origem MTech; usar `farmNetWeight` e `farmAverageWeight` enquanto não corrigido. |
| `/livechickenweight` | `fiscalNote` em branco | `42` | Cruzar com regra de frango spot (`EXT`). |
| `/vaccinationmedication` | `lotNo` em branco (apenas espaços) | `135` | Aplicar `TRIM()` → `NULL`; cobrar preenchimento de lote do medicamento na origem. |
| `/accommodationdata` | `vaccination` sempre vazio | `454` | Tratar como opcional; verificar se vacinação vem somente em `/vaccinationmedication`. |
| `/accommodationdata` | `chickWeight <= 0` | `14` | Validar/alertar antes de alimentar indicadores zootécnicos. |
| `/fooddelivery` | **Schema drift** (campos extras `irn`, `creationDate`, `vehicleNo` vazio) | `2` | Consumidor deve aceitar campos extras de forma tolerante (`extra_irn`, `extra_creation_date`) e alinhar contrato com a MTech. |
| `/scheduledslaughter` | `gtaNumber` e `gtaSeries` vazios | `2` | Bloquear apenas validação fiscal/sanitária estrita; registrar alerta para correção na origem. |

---

## 5. Taxa Real de Preenchimento (Case Executivo para Stakeholders e Devs)

Medida objetiva de **completude real por campo** (não-nulo, não-branco, não-sentinela `1899` e `> 0` onde zero representa ausência):

| Tabela / Rota | Registros | Preenchimento Médio | Principais Campos com Gap |
|---|---:|---:|---|
| `forecast_accommodations` | 2.158 | **100,0%** | — |
| `scheduled_slaughters` | 2.214 | **100,0%** | `gta_number` / `gta_series` vazios em 2/2.214 (`99,9%`) |
| `food_deliveries` | 615 | **96,0%** | `delivery_date` **`76,3%`** (`146` com `1899-11-30` → `NULL`) · `vehicle_no` **`99,7%`** (`2` vazios) |
| `accommodation_data` | 454 | **88,5%** | `vaccination` **`0,0%`** (`0/454`) · `chick_weight > 0` **`96,9%`** (`440/454`) |
| `live_chicken_weights` | 2.410 | **87,3%** | `farm_gross_weight > 0` **`0,0%`** (`0/2.410`) · `fiscal_note` **`98,3%`** (`2.368/2.410`, todos os 42 vazios são `EXT`) |
| `vaccination_medications` | 138 | **72,0%** | `lot_no` **`2,2%`** (`3/138`) · `treatment_date_range` real **`2,2%`** (`3/138`) |
| `integration_events` (envelope) | 10.692 | **62,5%** | `executed=true` **`0,0%`** · `identifier` **`0,0%`** · `irn` **`0,0%`** |

> **Mensagem-chave para stakeholders:** os dados operacionais principais chegam com excelente preenchimento (**87%–100%**), mas 4 entregas pontuais na origem MTech destravam quase todo o gap:
> 1. Preencher `farmGrossWeight` em `/livechickenweight` (`2.410` zerados).
> 2. Preencher `lotNo` e data real (em vez de `Nov 30 1899`) em `/vaccinationmedication` (`135/138`).
> 3. Definir se `vaccination` em `/accommodationdata` (`0/454`) é descontinuado ou será populado.
> 4. Ativar confirmação de `executed=true` e definir se `identifier`/`irn` serão preenchidos no envelope.

---

## 6. Idempotência em Entregas de Ração (`/fooddelivery`)

Na auditoria real de `food_deliveries`, **`45,5%` dos registros eram duplicados** (mesmos dados reenviados com `id` UUIDs diferentes):

| Métrica | Antes da Deduplicação | Depois da Idempotência | Diferença |
|---|---:|---:|---:|
| **Registros em `food_deliveries`** | `615` | **`335`** | `-280` redundantes |
| **Grupos duplicados** | `278` (até `4×` o mesmo envio!) | `0` | — |
| **Peso total de ração** | `5.985.964 kg` | **`3.311.696 kg`** | **`-2.674.268 kg` (~2.674 t infladas!)** |

> **Exemplo real repetido 4×:** `840-80 | NULL | RFCA | 5000.0 kg | SEB9E74`.

### Chave Natural de Idempotência Implementada
Em [`mtech_payload/db.py`](../mtech_payload/db.py) (`compute_food_idempotency_key`):
```text
idempotency_key = SHA1(
  base_key | delivery_date_ou_vazio | UPPER(TRIM(feed_type_no)) | weight_3_decimais | UPPER(TRIM(vehicle_no))
)[:24]
```
- Aplicada com **`UNIQUE INDEX idx_food_idempotency ON food_deliveries(idempotency_key)`** + **`INSERT OR IGNORE`**.
- **Auditoria preservada:** a tabela `integration_events` mantém **100% dos `615` eventos brutos** originais para rastreabilidade; apenas a tabela analítica `food_deliveries` é garantidamente idempotente.
- **Reprocessamento seguro:** reimportar o mesmo JSON ou inserir manualmente uma entrega idêntica **nunca** duplica o registro nem infla o consumo de ração do lote.

---

## 7. Idempotência em Alojamento Real (`/accommodationdata`)

Na auditoria real de `accommodation_data`, **`53,1%` dos registros eram duplicados** (mais da metade das aves estava inflada):

| Métrica | Antes da Deduplicação | Depois da Idempotência | Diferença |
|---|---:|---:|---:|
| **Registros em `accommodation_data`** | `454` | **`213`** | **`-241` redundantes (`53,1%`)** |
| **Grupos duplicados** | `130` (até **`12×`** o mesmo envio!) | `0` | — |
| **Total de aves (`head_placed`)** | `11.955.700` | **`5.359.300`** | **`-6.596.400` aves infladas!** |

> **Exemplo real repetido 12×:** `1388-02 | 2026-12-10 | 0062-INCUBATÓRIO C.VALE | 33-COBB MALE | age=43.45 | head_placed=45800`.

### Chave Natural de Idempotência Implementada
Em [`mtech_payload/db.py`](../mtech_payload/db.py) (`compute_accommodation_idempotency_key`):
```text
idempotency_key = SHA1(
  base_key | trans_date | UPPER(TRIM(hatchery)) | UPPER(TRIM(breed_name)) | age_2_dec | head_placed | mortality | chick_weight_4_dec
)[:24]
```
- Aplicada com **`UNIQUE INDEX idx_accomm_idempotency ON accommodation_data(idempotency_key)`** + **`INSERT OR IGNORE`**.
- **Auditoria preservada:** `integration_events` mantém **100% dos `454` eventos brutos** originais.

---

## 8. Ciclo de Vida e Conciliação entre Rotas

Não espere que todo lote possua todas as 6 rotas na mesma janela de extração:
- **Lotes jovens (ex.: `accommodation_data`, alojados entre `2026-12-01` e `2026-12-18`)** conciliam 100% com `/batch` e `/forecastaccommodation`, mas ainda **não têm** `/scheduledslaughter` nem `/livechickenweight`.
- **Lotes em encerramento** têm `/scheduledslaughter` e `/livechickenweight` (e às vezes `/fooddelivery`), mas podem ter perdido o evento inicial `/batch` por corte de janela temporal.

---

## 6. Exemplo de Implementação de Referência (Python)

```python
import re
from datetime import datetime

def normalize_complex_entity(raw_value: str) -> dict:
    ce = (raw_value or "").strip()  # Remove padding CHAR
    parts = ce.split("-") if ce else []
    estrutura = parts[0] if len(parts) >= 1 else ""
    lote = parts[1] if len(parts) >= 2 else ""
    nucleo = "-".join(parts[2:]) if len(parts) >= 3 else ""
    return {
        "complex_entity_no": ce,
        "base_key": f"{estrutura}-{lote}" if (estrutura and lote) else ce,
        "estrutura": estrutura,
        "lote": lote,
        "nucleo": nucleo,
        "is_spot_ext": "EXT" in ce.upper(),
    }

def format_time_hhmm(raw_time: str) -> str:
    m = re.match(r"^(\d{2}):(\d{2})", (raw_time or "").strip())
    return f"{m.group(1)}:{m.group(2)}" if m else (raw_time or "").strip()

def parse_treatment_date_range(raw_range: str) -> str | None:
    s = (raw_range or "").strip()
    if not s or "1899" in s:
        return None  # Data sentinela Delphi/SQL -> NULL
    return " a ".join(
        datetime.strptime(re.sub(r"\s+", " ", p.strip()), "%b %d %Y %I:%M%p").strftime("%d/%m/%Y")
        for p in s.split("/") if p.strip()
    )
```

---

## 7. Referências no Repositório
- Modelagem relacional e DDL SQL: [`docs/MER_DER.md`](MER_DER.md)
- Parser, normalização, SQLite e Score de Saúde: [`mtech_payload/db.py`](../mtech_payload/db.py)
- Relatório executivo PDF com gráficos: [`mtech_payload/dossier_pdf.py`](../mtech_payload/dossier_pdf.py)
