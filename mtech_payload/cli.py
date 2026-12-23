#!/usr/bin/env python3
"""Backend CLI for the MTech Payload Inspector OWL app.

Supports all MTech -> AgroCenter integration routes (both embedded-PDF
settlement payloads and flat multi-route payloads with 10k+ records),
Arch directory browsing, and Markdown (.md) issue artifact generation.
"""

import base64
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from datetime import datetime

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
DATA_RAW_DIR = os.path.join(REPO_DIR, "data", "raw")
CACHE_DIR = os.path.join(APP_DIR, ".cache")


def _default_export_dir():
    env_dir = os.environ.get("MTECH_EXPORT_DIR", "").strip()
    if env_dir:
        return env_dir
    if os.path.isdir("/sdcard") and os.access("/sdcard", os.W_OK):
        return "/sdcard/Documents/MTech"
    return os.path.join(REPO_DIR, "data", "exports")


EXPORT_DIR = _default_export_dir()
SEARCH_ROOTS = [
    (DATA_RAW_DIR, "data/raw"),
    (os.path.expanduser("~/JSON"), "JSON"),
    (os.path.expanduser("~/Downloads"), "Downloads"),
]


def ensure_dirs():
    os.makedirs(CACHE_DIR, exist_ok=True)
    os.makedirs(EXPORT_DIR, exist_ok=True)


def human_bytes(n):
    if n is None:
        return "0 B"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


def strip_braces(s):
    if not isinstance(s, str):
        return ""
    return s.strip().lstrip("{").rstrip("}").strip()


def discover_files():
    seen = set()
    items = []
    for root, origin in SEARCH_ROOTS:
        if not os.path.isdir(root):
            continue
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for e in entries:
            if not e.is_file():
                continue
            name_low = e.name.lower()
            if not name_low.endswith(".json"):
                continue
            rp = os.path.realpath(e.path)
            if rp in seen:
                continue
            seen.add(rp)
            try:
                st = e.stat()
            except OSError:
                continue
            is_mtech = "mtech" in name_low
            is_clean = name_low.endswith("_clean.json")
            items.append({
                "path": e.path,
                "name": e.name,
                "origin": origin,
                "size": st.st_size,
                "size_fmt": human_bytes(st.st_size),
                "mtime": int(st.st_mtime),
                "mtime_fmt": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m %H:%M"),
                "is_mtech": is_mtech,
                "is_clean": is_clean,
            })
    items.sort(key=lambda x: (
        0 if (x["is_mtech"] and not x["is_clean"]) else (1 if x["is_mtech"] else 2),
        -x["mtime"],
    ))
    return items[:60]


def pick_default_file(requested_path, files):
    if requested_path and os.path.isfile(requested_path):
        return requested_path
    if files:
        return files[0]["path"]
    return ""


def cache_path_for(file_path):
    st = os.stat(file_path)
    key = f"{os.path.realpath(file_path)}|{st.st_size}|{st.st_mtime_ns}|v4"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return os.path.join(CACHE_DIR, f"idx_{digest}.json")


def extract_records_list(root_data):
    if isinstance(root_data, list):
        return "root", root_data
    if isinstance(root_data, dict):
        if "integration_mtech" in root_data and isinstance(root_data["integration_mtech"], list):
            return "integration_mtech", root_data["integration_mtech"]
        for k, v in root_data.items():
            if isinstance(v, list) and (not v or isinstance(v[0], dict)):
                return k, v
    return None, None


def extract_event_date(route, dd, flat_doc, created_at):
    if dd and dd.get("DataEmissao"):
        return str(dd["DataEmissao"])[:10]
    if isinstance(flat_doc, dict):
        for k in ("dateSold", "deliveryDate", "dateMovedIn", "transDate", "startDateCatch", "creationDate"):
            v = flat_doc.get(k)
            if isinstance(v, str) and len(v) >= 10 and v[0].isdigit():
                return v[:10]
    return created_at[:10] if created_at else ""


def build_flat_subtitle(route, doc):
    if not isinstance(doc, dict):
        return ""
    if route == "/livechickenweight":
        return f"NF {str(doc.get('fiscalNote','')).strip()} · {doc.get('farmHeadCount',0)} aves · {doc.get('farmNetWeight',0)} kg"
    if route == "/scheduledslaughter":
        return f"GTA {str(doc.get('gtaNumber','')).strip()}/{doc.get('gtaSeries','')} · {int(doc.get('headCount') or 0)} aves · Abate {doc.get('dateSold','')}"
    if route == "/forecastaccommodation":
        return f"Prev. {int(doc.get('headPlaced') or 0)} aves · {doc.get('dateMovedIn','')}"
    if route == "/fooddelivery":
        return f"{str(doc.get('feedTypeNo','')).strip()} · {doc.get('deliveredWeight',0)} kg · {str(doc.get('vehicleNo','')).strip()}"
    if route == "/accommodationdata":
        return f"{int(doc.get('headPlaced') or 0)} aves · {str(doc.get('breedName','')).strip()} · Idade {doc.get('age','')}"
    if route == "/vaccinationmedication":
        return f"{str(doc.get('productType','')).strip()} · Qtd {doc.get('quantity',0)} · {str(doc.get('productSKU','')).strip()[:28]}"
    if route == "/batch":
        return "Cadastro / vínculo de lote"
    pairs = []
    for k, v in list(doc.items())[:3]:
        if k != "complexEntityNo" and isinstance(v, (str, int, float, bool)):
            pairs.append(f"{k}={str(v).strip()[:18]}")
    return " · ".join(pairs)


def build_index(file_path):
    ensure_dirs()
    cpath = cache_path_for(file_path)
    if os.path.isfile(cpath):
        try:
            with open(cpath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    st = os.stat(file_path)
    result = {
        "ok": True,
        "err": "",
        "path": file_path,
        "name": os.path.basename(file_path),
        "size": st.st_size,
        "size_fmt": human_bytes(st.st_size),
        "root_key": "",
        "records": [],
        "summary": {},
    }

    try:
        with open(file_path, "r", encoding="utf-8-sig") as f:
            raw_data = json.load(f)
    except Exception as e:
        result["ok"] = False
        result["err"] = f"Erro ao ler JSON: {e}"
        return result

    root_key, raw_list = extract_records_list(raw_data)
    if raw_list is None:
        result["ok"] = False
        result["err"] = "Estrutura não reconhecida: esperado objeto com lista de registros (ex.: integration_mtech)."
        return result

    result["root_key"] = root_key

    records = []
    routes = Counter()
    route_exec = Counter()
    route_pend = Counter()
    route_entities = defaultdict(set)
    operations = Counter()
    schemas = Counter()
    empresas = Counter()
    event_dates = Counter()
    created_dates = Counter()
    produtores = Counter()
    clientes = Counter()
    all_entities = set()

    seen_ids = Counter()
    seen_irns = Counter()
    seen_extratos = Counter()
    exact_doc_hashes = Counter()

    executed_true = 0
    executed_false = 0
    pdf_count = 0
    pdf_b64_total = 0
    pdf_raw_total = 0
    pdf_invalid_count = 0
    doc_parse_errors = 0
    inner_parse_errors = 0
    mismatch_ident_count = 0
    mismatch_irn_count = 0

    # Multi-route data quality counters
    trailing_ws_count = 0
    trailing_ws_by_route = Counter()
    sentinel_1899_count = 0
    blank_lotno_count = 0
    gross_zero_count = 0
    food_schema_drift_count = 0
    chick_weight_zero_count = 0
    empty_gta_count = 0
    identifier_null_count = 0
    irn_null_count = 0
    batch_ext_count = 0
    spot_ext_total_count = 0
    spot_ext_by_route = Counter()
    inner_blank_by_route = defaultdict(Counter)

    min_ts = ""
    max_ts = ""

    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            continue
        rec_id = str(item.get("id", "") or "")
        created_at = str(item.get("created_at", "") or "")
        route = str(item.get("route", "") or "") or "(vazio)"
        operation = str(item.get("operation", "") or "")
        executed = bool(item.get("executed", False))
        identifier_raw = item.get("identifier")
        irn_raw = item.get("irn")
        identifier_is_null = identifier_raw is None
        irn_is_null = irn_raw is None
        if identifier_is_null:
            identifier_null_count += 1
        if irn_is_null:
            irn_null_count += 1
        identifier = str(identifier_raw or "")
        irn = str(irn_raw or "")

        if created_at:
            if not min_ts or created_at < min_ts:
                min_ts = created_at
            if not max_ts or created_at > max_ts:
                max_ts = created_at
            created_dates[created_at[:10]] += 1

        ident_clean = strip_braces(identifier)
        irn_clean = strip_braces(irn)

        if rec_id:
            seen_ids[rec_id] += 1
        if irn_clean:
            seen_irns[irn_clean] += 1

        routes[route] += 1
        operations[operation or "(vazio)"] += 1
        if executed:
            executed_true += 1
            route_exec[route] += 1
        else:
            executed_false += 1
            route_pend[route] += 1

        alerts = []
        if not executed:
            alerts.append("Pendente (executed=false)")

        schema = ""
        cod_cliente = ""
        cod_empresa = ""
        lote = ""
        aviario = ""
        numero_extrato = ""
        inner_irn = ""
        complex_entity = ""
        demais_dados = {}
        flat_fields = {}
        has_pdf = False
        pdf_valid = False
        pdf_b64_len = 0
        pdf_raw_len = 0
        doc_hash = ""

        raw_doc = item.get("document")
        parsed_doc = None
        if isinstance(raw_doc, dict):
            parsed_doc = raw_doc
        elif isinstance(raw_doc, str) and raw_doc.strip():
            try:
                parsed_doc = json.loads(raw_doc)
            except Exception as e:
                doc_parse_errors += 1
                alerts.append(f"document inválido: {e}")
        else:
            alerts.append("document ausente ou vazio")

        if isinstance(parsed_doc, dict):
            # Hash for exact duplicate detection (skip huge PDF64 payloads)
            if "Data" not in parsed_doc:
                canon = json.dumps(parsed_doc, sort_keys=True, ensure_ascii=False)
                doc_hash = f"{route}|{hashlib.md5(canon.encode('utf-8')).hexdigest()}"
                exact_doc_hashes[doc_hash] += 1

            # Style A: nested Data[] + Schema (e.g. /closingofchickenbatchdocument)
            if "Data" in parsed_doc and isinstance(parsed_doc.get("Data"), list):
                schema = str(parsed_doc.get("Schema", "") or "")
                if schema:
                    schemas[schema] += 1
                data_list = parsed_doc["Data"]
                if data_list and isinstance(data_list[0], dict):
                    d0 = data_list[0]
                    cod_cliente = str(d0.get("Cod_Cliente", "") or "")
                    if cod_cliente:
                        clientes[cod_cliente] += 1

                    pdf_val = d0.get("PDF64")
                    if isinstance(pdf_val, str) and pdf_val:
                        has_pdf = True
                        pdf_count += 1
                        pdf_b64_len = len(pdf_val)
                        pdf_b64_total += pdf_b64_len
                        if pdf_val.startswith("[PDF Base64 omitido"):
                            pdf_valid = True
                        else:
                            try:
                                raw_pdf = base64.b64decode(pdf_val, validate=True)
                                pdf_raw_len = len(raw_pdf)
                                pdf_raw_total += pdf_raw_len
                                if raw_pdf.startswith(b"%PDF"):
                                    pdf_valid = True
                                else:
                                    pdf_invalid_count += 1
                                    alerts.append("PDF64 sem cabeçalho %PDF")
                            except Exception:
                                pdf_invalid_count += 1
                                alerts.append("PDF64 com Base64 inválido")

                    raw_dd = d0.get("Demais_Dados")
                    if isinstance(raw_dd, dict):
                        demais_dados = raw_dd
                    elif isinstance(raw_dd, str) and raw_dd.strip():
                        try:
                            demais_dados = json.loads(raw_dd)
                        except Exception as e:
                            inner_parse_errors += 1
                            alerts.append(f"Demais_Dados inválido: {e}")

                    if isinstance(demais_dados, dict) and demais_dados:
                        cod_empresa = str(demais_dados.get("Cod_Empresa", "") or "")
                        lote = str(demais_dados.get("Lote", "") or "")
                        aviario = str(demais_dados.get("Aviario", "") or "")
                        numero_extrato = str(demais_dados.get("Numero_Extrato", "") or "")
                        inner_irn = str(demais_dados.get("BrimGrowSettlementsIRN", "") or "")
                        if cod_empresa:
                            empresas[cod_empresa] += 1
                        if aviario:
                            produtores[aviario] += 1
                        if numero_extrato:
                            seen_extratos[numero_extrato] += 1
                            all_entities.add(numero_extrato)
                            route_entities[route].add(numero_extrato)
                        if ident_clean and numero_extrato and ident_clean != numero_extrato:
                            mismatch_ident_count += 1
                            alerts.append(f"identifier ({ident_clean}) != Numero_Extrato ({numero_extrato})")
                        if irn_clean and inner_irn and irn_clean.lower() != inner_irn.lower():
                            mismatch_irn_count += 1
                            alerts.append("irn diverge de BrimGrowSettlementsIRN")
            else:
                # Style B: flat MTech route payload
                flat_fields = parsed_doc
                ce_raw = parsed_doc.get("complexEntityNo", "")
                if isinstance(ce_raw, str):
                    complex_entity = ce_raw.strip()
                    if ce_raw != complex_entity:
                        trailing_ws_count += 1
                        trailing_ws_by_route[route] += 1
                        alerts.append("complexEntityNo com espaços à direita (padding CHAR)")
                if complex_entity:
                    all_entities.add(complex_entity)
                    route_entities[route].add(complex_entity)
                    produtores[complex_entity] += 1

                for fk, fv in parsed_doc.items():
                    if fv is None or (isinstance(fv, str) and not fv.strip()):
                        inner_blank_by_route[route][fk] += 1

                # Route-specific business validations
                if route == "/vaccinationmedication":
                    tdr = str(parsed_doc.get("treatmentDateRange", ""))
                    if "1899" in tdr:
                        sentinel_1899_count += 1
                        alerts.append("Data sentinela 1899 em treatmentDateRange")
                    if not str(parsed_doc.get("lotNo", "")).strip():
                        blank_lotno_count += 1
                        alerts.append("lotNo em branco")
                elif route == "/livechickenweight":
                    if (parsed_doc.get("farmGrossWeight") or 0) == 0:
                        gross_zero_count += 1
                        alerts.append("farmGrossWeight zerado (0.0)")
                elif route == "/fooddelivery":
                    if "irn" in parsed_doc or "creationDate" in parsed_doc:
                        food_schema_drift_count += 1
                        alerts.append("Schema drift: campos extras irn/creationDate")
                elif route == "/accommodationdata":
                    if (parsed_doc.get("chickWeight") or 0) <= 0:
                        chick_weight_zero_count += 1
                        alerts.append("chickWeight <= 0")
                elif route == "/scheduledslaughter":
                    if not str(parsed_doc.get("gtaNumber", "")).strip():
                        empty_gta_count += 1
                        alerts.append("gtaNumber vazio")

        event_date = extract_event_date(route, demais_dados, flat_fields, created_at)
        if event_date:
            event_dates[event_date] += 1

        entity_ref = aviario or complex_entity
        is_spot_ext = "EXT" in entity_ref.upper()
        is_batch_ext = bool(route == "/batch" and is_spot_ext)
        if is_spot_ext:
            spot_ext_total_count += 1
            spot_ext_by_route[route] += 1
        if is_batch_ext:
            batch_ext_count += 1

        title_text = aviario or complex_entity or numero_extrato or ident_clean or f"Reg #{idx + 1}"
        if aviario:
            sub_text = f"Extrato {numero_extrato or ident_clean} · BP {cod_cliente} · Lote {lote}"
        else:
            sub_text = build_flat_subtitle(route, flat_fields)

        records.append({
            "idx": idx,
            "id": rec_id,
            "created_at": created_at,
            "created_short": created_at[:19].replace("T", " ") if created_at else "",
            "route": route,
            "operation": operation,
            "executed": executed,
            "identifier": identifier,
            "identifier_is_null": identifier_is_null,
            "ident_clean": ident_clean,
            "irn": irn,
            "irn_is_null": irn_is_null,
            "irn_clean": irn_clean,
            "schema": schema,
            "cod_cliente": cod_cliente,
            "cod_empresa": cod_empresa,
            "lote": lote,
            "data_emissao": event_date,
            "aviario": aviario,
            "complex_entity": complex_entity,
            "is_spot_ext": is_spot_ext,
            "is_batch_ext": is_batch_ext,
            "numero_extrato": numero_extrato,
            "title_text": title_text,
            "sub_text": sub_text,
            "has_pdf": has_pdf,
            "pdf_valid": pdf_valid,
            "pdf_b64_len": pdf_b64_len,
            "pdf_raw_len": pdf_raw_len,
            "pdf_raw_fmt": human_bytes(pdf_raw_len) if pdf_raw_len else (f"{pdf_b64_len} chars" if pdf_b64_len else ""),
            "doc_hash": doc_hash,
            "alerts": alerts,
        })

    # Second pass: duplicates
    dup_ids = {k for k, v in seen_ids.items() if v > 1}
    dup_irns = {k for k, v in seen_irns.items() if v > 1}
    dup_extratos = {k for k, v in seen_extratos.items() if v > 1}
    dup_doc_hashes = {k for k, v in exact_doc_hashes.items() if v > 1}

    dup_exact_by_route = Counter()
    for h, cnt in exact_doc_hashes.items():
        if cnt > 1:
            rt = h.split("|", 1)[0]
            dup_exact_by_route[rt] += (cnt - 1)
    total_redundant_docs = sum(dup_exact_by_route.values())

    alert_records = 0
    for r in records:
        if r["id"] in dup_ids:
            r["alerts"].append("id duplicado no payload")
        if r["irn_clean"] in dup_irns:
            r["alerts"].append("IRN duplicado no payload")
        if r["numero_extrato"] in dup_extratos:
            r["alerts"].append(f"Numero_Extrato {r['numero_extrato']} duplicado")
        if r["doc_hash"] and r["doc_hash"] in dup_doc_hashes:
            r["alerts"].append("Payload idêntico duplicado na mesma rota")
        r["has_alert"] = len(r["alerts"]) > 0
        if r["has_alert"]:
            alert_records += 1

    total = len(records)
    pdf_pct = round((pdf_b64_total / st.st_size) * 100, 1) if st.st_size > 0 else 0.0

    def top_list(counter, limit=12):
        total_c = sum(counter.values()) or 1
        return [
            {"label": str(k), "count": v, "pct": round(v * 100.0 / total_c, 1)}
            for k, v in counter.most_common(limit)
        ]

    routes_summary = []
    for rt, cnt in routes.most_common(20):
        routes_summary.append({
            "label": rt,
            "count": cnt,
            "pct": round(cnt * 100.0 / (total or 1), 1),
            "exec": route_exec[rt],
            "pend": route_pend[rt],
            "unique_entities": len(route_entities[rt]),
            "redundant": dup_exact_by_route[rt],
            "trailing_ws": trailing_ws_by_route[rt],
        })

    emissoes_sorted = []
    max_em = max(event_dates.values()) if event_dates else 1
    for dt in sorted(event_dates.keys(), reverse=True)[:12]:
        v = event_dates[dt]
        emissoes_sorted.append({
            "date": dt,
            "count": v,
            "pct": round(v * 100.0 / max_em, 1),
        })

    # Dynamic checks adapted to payload content
    checks = [
        {
            "label": "JSON externo e documentos",
            "ok": doc_parse_errors == 0 and inner_parse_errors == 0,
            "detail": "Todos os documentos válidos" if (doc_parse_errors == 0 and inner_parse_errors == 0) else f"{doc_parse_errors} doc + {inner_parse_errors} internos com erro",
        },
        {
            "label": "Status de execução",
            "ok": executed_false == 0,
            "detail": f"{executed_true}/{total} executados" if executed_false == 0 else f"{executed_false}/{total} pendentes (executed=false)",
        },
        {
            "label": "Duplicidades (ID / IRN / Payloads)",
            "ok": not dup_ids and not dup_irns and not dup_extratos and total_redundant_docs == 0,
            "detail": "Sem duplicidades" if (not dup_ids and not dup_irns and not dup_extratos and total_redundant_docs == 0) else (
                f"{total_redundant_docs} payloads redundantes" if total_redundant_docs > 0 else f"{len(dup_ids)} IDs, {len(dup_irns)} IRNs, {len(dup_extratos)} extratos duplicados"
            ),
        },
    ]

    if pdf_count > 0:
        checks.append({
            "label": "Integridade dos PDFs Base64",
            "ok": pdf_invalid_count == 0,
            "detail": f"{pdf_count} PDFs válidos ({human_bytes(pdf_raw_total)} decodificados)" if pdf_invalid_count == 0 else f"{pdf_invalid_count} PDFs corrompidos",
        })
        checks.append({
            "label": "Consistência Cabeçalho x Payload",
            "ok": mismatch_ident_count == 0 and mismatch_irn_count == 0,
            "detail": "identifier e IRN 100% alinhados" if (mismatch_ident_count == 0 and mismatch_irn_count == 0) else f"{mismatch_ident_count} ident / {mismatch_irn_count} IRN divergentes",
        })

    if trailing_ws_count > 0:
        checks.append({
            "label": "Padding em complexEntityNo",
            "ok": False,
            "detail": f"{trailing_ws_count} registros com espaços à direita (CHAR)",
        })
    if identifier_null_count > 0 or irn_null_count > 0:
        checks.append({
            "label": "Campos de cabeçalho nulos (identifier / irn)",
            "ok": False,
            "detail": f"identifier null: {identifier_null_count}/{total} · irn null: {irn_null_count}/{total}",
        })
    if batch_ext_count > 0 or spot_ext_total_count > 0:
        checks.append({
            "label": "Lotes EXT (frango spot) detectados",
            "ok": True,
            "detail": f"{batch_ext_count} em /batch · {spot_ext_total_count} no total em todas as rotas",
        })
    if sentinel_1899_count > 0 or blank_lotno_count > 0:
        checks.append({
            "label": "Vacinação/Medicação (datas e lotes)",
            "ok": False,
            "detail": f"{sentinel_1899_count} com data 1899 · {blank_lotno_count} lotNo em branco",
        })
    if gross_zero_count > 0:
        checks.append({
            "label": "Pesagem Frango Vivo (peso bruto)",
            "ok": False,
            "detail": f"{gross_zero_count} registros com farmGrossWeight = 0.0",
        })
    if food_schema_drift_count > 0 or chick_weight_zero_count > 0 or empty_gta_count > 0:
        parts = []
        if food_schema_drift_count:
            parts.append(f"{food_schema_drift_count} schema drift em /fooddelivery")
        if chick_weight_zero_count:
            parts.append(f"{chick_weight_zero_count} chickWeight<=0")
        if empty_gta_count:
            parts.append(f"{empty_gta_count} GTA vazia")
        checks.append({
            "label": "Anomalias pontuais de domínio",
            "ok": False,
            "detail": " · ".join(parts),
        })

    result["records"] = records
    result["summary"] = {
        "total": total,
        "routes_count": len(routes),
        "executed_true": executed_true,
        "executed_false": executed_false,
        "alert_records": alert_records,
        "unique_clientes": len(clientes),
        "unique_produtores": len(produtores),
        "unique_entities": len(all_entities),
        "pdf_count": pdf_count,
        "pdf_b64_fmt": human_bytes(pdf_b64_total),
        "pdf_raw_fmt": human_bytes(pdf_raw_total),
        "pdf_pct": pdf_pct,
        "redundant_docs": total_redundant_docs,
        "trailing_ws_count": trailing_ws_count,
        "sentinel_1899_count": sentinel_1899_count,
        "blank_lotno_count": blank_lotno_count,
        "gross_zero_count": gross_zero_count,
        "food_schema_drift_count": food_schema_drift_count,
        "chick_weight_zero_count": chick_weight_zero_count,
        "empty_gta_count": empty_gta_count,
        "identifier_null_count": identifier_null_count,
        "irn_null_count": irn_null_count,
        "batch_ext_count": batch_ext_count,
        "spot_ext_total_count": spot_ext_total_count,
        "spot_ext_by_route": dict(spot_ext_by_route),
        "inner_blank_by_route": {rt: dict(cnt) for rt, cnt in inner_blank_by_route.items()},
        "min_ts": min_ts[:19].replace("T", " ") if min_ts else "",
        "max_ts": max_ts[:19].replace("T", " ") if max_ts else "",
        "routes": routes_summary,
        "operations": top_list(operations, 6),
        "schemas": top_list(schemas, 10),
        "emissoes": emissoes_sorted,
        "top_produtores": top_list(produtores, 10),
        "checks": checks,
        "all_ok": all(c["ok"] for c in checks),
    }

    try:
        with open(cpath, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
    except Exception:
        pass

    return result


def cmd_view(args):
    req_path = args[0] if len(args) > 0 else ""
    flt = args[1] if len(args) > 1 else "ALL"
    route_flt = args[2] if len(args) > 2 else "ALL"
    date_flt = args[3] if len(args) > 3 else "ALL"
    query = (args[4] if len(args) > 4 else "").strip().lower()
    try:
        page = max(1, int(args[5])) if len(args) > 5 else 1
    except ValueError:
        page = 1

    files = discover_files()
    selected_path = pick_default_file(req_path, files)

    if not selected_path:
        print(json.dumps({
            "ok": False,
            "err": "Nenhum arquivo JSON encontrado em ~/JSON ou ~/Downloads. Importe do Arch ou Android.",
            "files": files,
            "selected_path": "",
            "summary": {},
            "records": [],
            "pagination": {"page": 1, "pages": 1, "total": 0, "showing": 0},
        }, ensure_ascii=False))
        return

    idx_data = build_index(selected_path)
    if not idx_data.get("ok"):
        print(json.dumps({
            "ok": False,
            "err": idx_data.get("err", "Erro desconhecido"),
            "files": files,
            "selected_path": selected_path,
            "name": os.path.basename(selected_path),
            "size_fmt": idx_data.get("size_fmt", ""),
            "summary": {},
            "records": [],
            "pagination": {"page": 1, "pages": 1, "total": 0, "showing": 0},
        }, ensure_ascii=False))
        return

    recs = idx_data["records"]
    filtered = []
    for r in recs:
        if flt == "EXEC" and not r["executed"]:
            continue
        if flt == "PEND" and r["executed"]:
            continue
        if flt == "ALERT" and not r["has_alert"]:
            continue
        if flt == "PDF" and not r["has_pdf"]:
            continue
        if route_flt and route_flt != "ALL" and r["route"] != route_flt:
            continue
        if date_flt and date_flt != "ALL" and r["data_emissao"] != date_flt:
            continue
        if query:
            hay = " ".join([
                r["title_text"], r["sub_text"], r["cod_cliente"],
                r["lote"], r["numero_extrato"], r["complex_entity"],
                r["id"], r["irn_clean"], r["route"], r["data_emissao"],
            ]).lower()
            if query not in hay:
                continue
        filtered.append(r)

    per_page = 16
    total_f = len(filtered)
    pages = max(1, (total_f + per_page - 1) // per_page)
    page = min(page, pages)
    start = (page - 1) * per_page
    end = start + per_page

    page_items = []
    for r in filtered[start:end]:
        page_items.append({
            "idx": r["idx"],
            "id": r["id"],
            "created_short": r["created_short"],
            "route": r["route"],
            "operation": r["operation"],
            "executed": r["executed"],
            "title_text": r["title_text"],
            "sub_text": r["sub_text"],
            "data_emissao": r["data_emissao"],
            "has_pdf": r["has_pdf"],
            "pdf_valid": r["pdf_valid"],
            "pdf_raw_fmt": r["pdf_raw_fmt"],
            "has_alert": r["has_alert"],
            "alerts_count": len(r["alerts"]),
        })

    print(json.dumps({
        "ok": True,
        "err": "",
        "files": files,
        "selected_path": selected_path,
        "name": idx_data["name"],
        "size_fmt": idx_data["size_fmt"],
        "root_key": idx_data["root_key"],
        "summary": idx_data["summary"],
        "records": page_items,
        "pagination": {
            "page": page,
            "pages": pages,
            "total": total_f,
            "showing": len(page_items),
            "start": start + 1 if total_f else 0,
            "end": min(end, total_f),
        },
    }, ensure_ascii=False))


def cmd_detail(args):
    if len(args) < 2:
        print(json.dumps({"ok": False, "err": "Parâmetros insuficientes."}))
        return
    file_path = args[0]
    try:
        rec_idx = int(args[1])
    except ValueError:
        print(json.dumps({"ok": False, "err": "Índice inválido."}))
        return

    idx_data = build_index(file_path)
    if not idx_data.get("ok"):
        print(json.dumps({"ok": False, "err": idx_data.get("err", "Erro")}))
        return
    recs = idx_data["records"]
    if rec_idx < 0 or rec_idx >= len(recs):
        print(json.dumps({"ok": False, "err": "Registro não encontrado."}))
        return

    r = dict(recs[rec_idx])
    dd_rows = []
    # Load exact raw document for this single record to show every field faithfully
    try:
        with open(file_path, "r", encoding="utf-8-sig") as f:
            raw_data = json.load(f)
        _, raw_list = extract_records_list(raw_data)
        raw_doc = raw_list[rec_idx].get("document")
        parsed_doc = raw_doc if isinstance(raw_doc, dict) else json.loads(raw_doc)
        if isinstance(parsed_doc, dict):
            if "Data" in parsed_doc and isinstance(parsed_doc["Data"], list) and parsed_doc["Data"]:
                d0 = parsed_doc["Data"][0]
                if "Cod_Cliente" in d0:
                    dd_rows.append({"k": "Cod_Cliente", "v": str(d0["Cod_Cliente"])})
                raw_dd = d0.get("Demais_Dados")
                dd_obj = raw_dd if isinstance(raw_dd, dict) else (json.loads(raw_dd) if isinstance(raw_dd, str) else {})
                for k, v in dd_obj.items():
                    dd_rows.append({"k": str(k), "v": str(v)})
            else:
                for k, v in parsed_doc.items():
                    val_s = repr(v) if (isinstance(v, str) and v != v.strip()) else str(v)
                    dd_rows.append({"k": str(k), "v": val_s})
    except Exception:
        pass

    r["ok"] = True
    r["dd_rows"] = dd_rows
    print(json.dumps(r, ensure_ascii=False))


def cmd_browse(args):
    raw_dir = args[0] if len(args) > 0 and args[0] else "~"
    target = os.path.abspath(os.path.expanduser(raw_dir))
    if not os.path.isdir(target):
        target = os.path.expanduser("~")
    parent = os.path.dirname(target) if target != "/" else "/"
    dirs = []
    files = []
    err = ""
    try:
        entries = list(os.scandir(target))
    except OSError as e:
        entries = []
        err = str(e)

    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir():
                dirs.append({"path": e.path, "name": e.name})
            elif e.is_file() and e.name.lower().endswith(".json"):
                st = e.stat()
                files.append({
                    "path": e.path,
                    "name": e.name,
                    "size_fmt": human_bytes(st.st_size),
                })
        except OSError:
            continue

    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())
    home = os.path.expanduser("~")
    display = "~" + target[len(home):] if (target == home or target.startswith(home + "/")) else target
    print(json.dumps({
        "ok": err == "",
        "err": err,
        "dir": target,
        "display": display,
        "parent": parent,
        "isRoot": target == "/",
        "dirs": dirs[:80],
        "files": files[:100],
    }, ensure_ascii=False))


def cmd_import_arch(args):
    src = args[0] if len(args) > 0 else ""
    if not src or not os.path.isfile(src):
        print("")
        return
    dst_dir = os.path.expanduser("~/JSON")
    os.makedirs(dst_dir, exist_ok=True)
    src_real = os.path.realpath(src)
    base = os.path.basename(src)
    stem, ext = os.path.splitext(base)
    dst = os.path.join(dst_dir, base)
    if os.path.exists(dst) and os.path.realpath(dst) == src_real:
        print(dst)
        return
    i = 2
    while os.path.exists(dst):
        dst = os.path.join(dst_dir, f"{stem}-{i}{ext}")
        i += 1
    shutil.copy2(src, dst)
    print(dst)


def get_raw_pdf_bytes(file_path, rec_idx):
    with open(file_path, "r", encoding="utf-8-sig") as f:
        root_data = json.load(f)
    _, raw_list = extract_records_list(root_data)
    if not raw_list or rec_idx < 0 or rec_idx >= len(raw_list):
        return None, None, "Registro não encontrado."
    item = raw_list[rec_idx]
    raw_doc = item.get("document")
    doc = raw_doc if isinstance(raw_doc, dict) else json.loads(raw_doc)
    d0 = doc["Data"][0]
    b64 = d0.get("PDF64", "")
    if not b64 or b64.startswith("[PDF Base64 omitido"):
        return None, item, "Este arquivo não contém o Base64 do PDF (versão limpa)."
    return base64.b64decode(b64), item, ""


def parse_demonstrativo_kpis(text):
    patterns = [
        ("Produtor", r"PRODUTOR\s*-\s*([^\n]+?)(?:\s{2,}|MATR)"),
        ("Matrícula", r"MATR[IÍ]CULA\s*-\s*([0-9A-Za-z\-]+)"),
        ("Município", r"MUNIC[IÍ]PIO\s*-\s*([^\n]+?)(?:\s{2,}|UF\s*-)"),
        ("UF", r"UF\s*-\s*([A-Z]{2})"),
        ("Técnico", r"T[EÉ]CNICO\s*-\s*([^\n]+?)(?:\s{2,}|AVI[AÁ]RIO)"),
        ("Data Alojamento", r"Data Alojamento\s+([0-9/]{8,10})"),
        ("Data Abate", r"Data Abate\s+([0-9/]{8,10})"),
        ("Aves Alojadas", r"Aves Alojadas\s+([0-9.,]+)"),
        ("Aves Abatidas", r"Aves Abatidas\s+([0-9.,]+)"),
        ("Mortalidade", r"Mortalidade\s+([0-9.,]+\s*%)"),
        ("Densidade", r"Densidade\s+([0-9.,]+)"),
        ("CA Realizada", r"Convers[aã]o Alimentar Realizada\s+([0-9.,]+)"),
        ("CA Meta", r"Convers[aã]o Alimentar Meta\s+([0-9.,]+)"),
        ("CA Ajustada", r"Convers[aã]o Alimentar Ajustada\s+([0-9.,]+)"),
        ("Ração Consumida", r"Ra[cç][aã]o consumida\s+([0-9.,]+)"),
        ("Ração Meta", r"Ra[cç][aã]o meta\s+([0-9.,]+)"),
        ("Fator Participação", r"Fator de Participa[cç][aã]o\s+([0-9.,]+\s*%)"),
        ("Meta de Idade", r"Meta de Idade\s+([0-9.,]+)"),
    ]
    kpis = []
    for label, pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip()
            if val:
                kpis.append({"k": label, "v": val})
    return kpis


def cmd_pdf_inspect(args):
    if len(args) < 2:
        print(json.dumps({"ok": False, "err": "Parâmetros insuficientes."}))
        return
    file_path = args[0]
    rec_idx = int(args[1])
    pdf_bytes, _, err = get_raw_pdf_bytes(file_path, rec_idx)
    if err:
        print(json.dumps({"ok": False, "err": err}, ensure_ascii=False))
        return

    pages = ""
    created = ""
    text = ""
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
        tf.write(pdf_bytes)
        tf.flush()
        try:
            info = subprocess.check_output(["pdfinfo", tf.name], text=True, stderr=subprocess.DEVNULL)
            for line in info.splitlines():
                if line.startswith("Pages:"):
                    pages = line.split(":", 1)[1].strip()
                elif line.startswith("CreationDate:"):
                    created = line.split(":", 1)[1].strip()
        except Exception:
            pass
        try:
            text = subprocess.check_output(["pdftotext", "-layout", tf.name, "-"], text=True, stderr=subprocess.DEVNULL)
        except Exception as e:
            text = f"(Erro ao extrair texto: {e})"

    kpis = parse_demonstrativo_kpis(text)
    preview_lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()][:45]
    print(json.dumps({
        "ok": True,
        "kind": "pdf_inspect",
        "size_fmt": human_bytes(len(pdf_bytes)),
        "pages": pages or "?",
        "created": created,
        "kpis": kpis,
        "preview": "\n".join(preview_lines)[:2600],
    }, ensure_ascii=False))


def cmd_pdf_extract_one(args):
    ensure_dirs()
    file_path = args[0]
    rec_idx = int(args[1])
    pdf_bytes, item, err = get_raw_pdf_bytes(file_path, rec_idx)
    if err:
        print(json.dumps({"ok": False, "kind": "pdf_one", "message": err}, ensure_ascii=False))
        return

    ident = strip_braces(str(item.get("identifier", ""))) or f"reg_{rec_idx}"
    safe_ident = re.sub(r"[^0-9A-Za-z_\-]", "_", ident)
    out_path = os.path.join(EXPORT_DIR, f"extrato_{safe_ident}.pdf")
    with open(out_path, "wb") as f:
        f.write(pdf_bytes)
    print(json.dumps({
        "ok": True,
        "kind": "pdf_one",
        "path": out_path,
        "message": f"PDF salvo em {out_path} ({human_bytes(len(pdf_bytes))})",
    }, ensure_ascii=False))


def cmd_export_issue_md(args):
    """Generate a rich Markdown (.md) issue artifact for the whole payload or a single record."""
    ensure_dirs()
    file_path = args[0]
    rec_idx = int(args[1]) if len(args) > 1 and args[1] != "" and int(args[1]) >= 0 else -1

    idx_data = build_index(file_path)
    if not idx_data.get("ok"):
        print(json.dumps({"ok": False, "kind": "issue_md", "message": idx_data.get("err", "Erro")}))
        return

    stem = os.path.splitext(os.path.basename(file_path))[0]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    s = idx_data["summary"]

    lines = []
    if rec_idx >= 0 and rec_idx < len(idx_data["records"]):
        r = idx_data["records"][rec_idx]
        fname = f"issue_mtech_{stem}_reg{rec_idx+1}.md"
        lines.append(f"# Issue MTech → AgroCenter · Registro #{rec_idx+1} (`{r['route']}`)")
        lines.append("")
        lines.append(f"- **Arquivo analisado:** `{idx_data['name']}` ({idx_data['size_fmt']})")
        lines.append(f"- **Gerado em:** {now_str}")
        lines.append(f"- **Rota / Operação:** `{r['route']}` ({r['operation']})")
        lines.append(f"- **Status:** `executed={str(r['executed']).lower()}`")
        lines.append(f"- **ID:** `{r['id']}`")
        lines.append(f"- **Entidade / Título:** `{r['title_text']}`")
        if r["data_emissao"]:
            lines.append(f"- **Data referência:** `{r['data_emissao']}` (criado em `{r['created_short']}`)")
        lines.append("")
        lines.append("## Alertas Detectados")
        if r["alerts"]:
            for a in r["alerts"]:
                lines.append(f"- [ ] {a}")
        else:
            lines.append("- Nenhum alerta automático neste registro.")
        lines.append("")
        lines.append("## Payload do Registro")
        try:
            with open(file_path, "r", encoding="utf-8-sig") as f:
                raw_data = json.load(f)
            _, raw_list = extract_records_list(raw_data)
            rec_raw = dict(raw_list[rec_idx])
            raw_doc = rec_raw.get("document")
            parsed_doc = raw_doc if isinstance(raw_doc, dict) else json.loads(raw_doc)
            if isinstance(parsed_doc, dict) and isinstance(parsed_doc.get("Data"), list):
                for entry in parsed_doc["Data"]:
                    if isinstance(entry, dict) and isinstance(entry.get("PDF64"), str) and len(entry["PDF64"]) > 120:
                        entry["PDF64"] = f"[PDF Base64 omitido: {len(entry['PDF64'])} chars]"
            rec_raw["document"] = parsed_doc
            lines.append("```json")
            lines.append(json.dumps(rec_raw, ensure_ascii=False, indent=2))
            lines.append("```")
        except Exception as e:
            lines.append(f"_Erro ao serializar exemplo: {e}_")
    else:
        fname = f"issue_mtech_{stem}.md"
        lines.append(f"# Análise de Integração MTech → AgroCenter (`{idx_data['name']}`)")
        lines.append("")
        lines.append(f"> Artefato gerado automaticamente pelo **MTech Payload Inspector** em {now_str}.")
        lines.append("")
        lines.append("## 1. Resumo Executivo")
        lines.append("")
        lines.append(f"- **Arquivo:** `{idx_data['name']}` ({idx_data['size_fmt']})")
        lines.append(f"- **Total de registros:** `{s['total']}` ({s['routes_count']} rota(s))")
        lines.append(f"- **Status:** `{s['executed_true']}` executados · `{s['executed_false']}` pendentes (`executed=false`)")
        lines.append(f"- **Entidades únicas (`complexEntityNo` / Extrato):** `{s['unique_entities']}`")
        lines.append(f"- **Registros com alerta:** `{s['alert_records']}`")
        if s["min_ts"]:
            lines.append(f"- **Janela `created_at`:** `{s['min_ts']}` até `{s['max_ts']}`")
        if s["pdf_count"] > 0:
            lines.append(f"- **PDFs embutidos (`PDF64`):** `{s['pdf_count']}` ({s['pdf_pct']}% do arquivo · {s['pdf_raw_fmt']} decodificados)")
        lines.append("")
        lines.append("## 2. Distribuição por Rota")
        lines.append("")
        lines.append("| Rota | Registros | % | Exec | Pend | Entidades Únicas | Duplicados | Padding CHAR |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for rt in s["routes"]:
            lines.append(
                f"| `{rt['label']}` | {rt['count']} | {rt['pct']}% | {rt['exec']} | {rt['pend']} | "
                f"{rt['unique_entities']} | {rt['redundant']} | {rt['trailing_ws']} |"
            )
        lines.append("")
        lines.append("## 3. Auditoria de Qualidade e Anomalias")
        lines.append("")
        for c in s["checks"]:
            icon = "✅" if c["ok"] else "⚠️"
            lines.append(f"- {icon} **{c['label']}:** {c['detail']}")
        lines.append("")

        # Include concrete examples of alerted records (up to 6 across distinct routes)
        alert_samples = []
        seen_rt = Counter()
        for r in idx_data["records"]:
            if r["has_alert"] and seen_rt[r["route"]] < 2:
                alert_samples.append(r)
                seen_rt[r["route"]] += 1
            if len(alert_samples) >= 8:
                break

        if alert_samples:
            lines.append("## 4. Amostras de Registros com Alerta")
            lines.append("")
            for r in alert_samples:
                lines.append(f"- **Reg #{r['idx']+1}** (`{r['route']}`) · `{r['title_text']}` · ID `{r['id']}`")
                lines.append(f"  - Alertas: {'; '.join(r['alerts'])}")
            lines.append("")

        lines.append("## 5. Checklist de Ações Sugeridas (MTech / AgroCenter)")
        lines.append("")
        if s["executed_false"] > 0:
            lines.append(f"- [ ] Verificar por que **{s['executed_false']}** registros permanecem com `executed=false` na fila.")
        if s["redundant_docs"] > 0:
            lines.append(f"- [ ] Implementar deduplicação/idempotência na origem ou consumo (**{s['redundant_docs']}** payloads redundantes).")
        if s["trailing_ws_count"] > 0:
            lines.append(f"- [ ] Aplicar `TRIM()` em `complexEntityNo` (**{s['trailing_ws_count']}** registros com espaços à direita).")
        if s["sentinel_1899_count"] > 0 or s["blank_lotno_count"] > 0:
            lines.append(f"- [ ] Corrigir origem de `/vaccinationmedication` (**{s['sentinel_1899_count']}** datas `1899` e **{s['blank_lotno_count']}** `lotNo` vazios).")
        if s["gross_zero_count"] > 0:
            lines.append(f"- [ ] Validar preenchimento de `farmGrossWeight` em `/livechickenweight` (**{s['gross_zero_count']}** zerados).")
        if s["food_schema_drift_count"] > 0:
            lines.append(f"- [ ] Padronizar schema de `/fooddelivery` (**{s['food_schema_drift_count']}** registros com campos extras `irn`/`creationDate`).")
        if s["chick_weight_zero_count"] > 0 or s["empty_gta_count"] > 0:
            lines.append("- [ ] Revisar registros pontuais com `chickWeight <= 0` ou `gtaNumber` vazio.")
        if s["all_ok"]:
            lines.append("- [x] Nenhuma anomalia crítica detectada neste payload.")

    md_text = "\n".join(lines) + "\n"
    out_path = os.path.join(EXPORT_DIR, fname)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md_text)

    print(json.dumps({
        "ok": True,
        "kind": "issue_md",
        "path": out_path,
        "message": f"Artefato .MD gerado em {out_path}",
    }, ensure_ascii=False))


def cmd_export_clean(args):
    ensure_dirs()
    file_path = args[0]
    with open(file_path, "r", encoding="utf-8-sig") as f:
        root_data = json.load(f)
    root_key, raw_list = extract_records_list(root_data)
    if raw_list is None:
        print(json.dumps({"ok": False, "kind": "clean_json", "message": "Estrutura JSON não reconhecida."}))
        return

    cleaned = []
    for item in raw_list:
        if not isinstance(item, dict):
            cleaned.append(item)
            continue
        new_item = dict(item)
        raw_doc = item.get("document")
        try:
            doc = raw_doc if isinstance(raw_doc, dict) else json.loads(raw_doc)
            if isinstance(doc, dict) and isinstance(doc.get("Data"), list):
                new_data = []
                for entry in doc["Data"]:
                    if not isinstance(entry, dict):
                        new_data.append(entry)
                        continue
                    ne = dict(entry)
                    if isinstance(ne.get("PDF64"), str) and not ne["PDF64"].startswith("[PDF Base64 omitido"):
                        raw_len = len(base64.b64decode(ne["PDF64"]))
                        ne["PDF64"] = f"[PDF Base64 omitido: {len(ne['PDF64'])} chars (~{raw_len / 1024:.1f} KB)]"
                    if isinstance(ne.get("Demais_Dados"), str):
                        try:
                            ne["Demais_Dados"] = json.loads(ne["Demais_Dados"])
                        except Exception:
                            pass
                    new_data.append(ne)
                doc["Data"] = new_data
            new_item["document"] = doc
        except Exception:
            pass
        cleaned.append(new_item)

    stem = os.path.splitext(os.path.basename(file_path))[0]
    if not stem.endswith("_clean"):
        stem = f"{stem}_clean"
    out_obj = cleaned if root_key == "root" else {root_key: cleaned}

    out_dir = EXPORT_DIR if not (os.path.isdir("/sdcard") and os.access("/sdcard", os.W_OK)) else os.path.expanduser("~/JSON")
    os.makedirs(out_dir, exist_ok=True)
    p1 = os.path.join(out_dir, f"{stem}.json")
    with open(p1, "w", encoding="utf-8") as f:
        json.dump(out_obj, f, ensure_ascii=False, indent=2)

    sz = human_bytes(os.path.getsize(p1))
    print(json.dumps({
        "ok": True,
        "kind": "clean_json",
        "path": p1,
        "message": f"JSON limpo salvo ({sz}): {p1}",
    }, ensure_ascii=False))


def cmd_export_csv(args):
    ensure_dirs()
    file_path = args[0]
    idx_data = build_index(file_path)
    if not idx_data.get("ok"):
        print(json.dumps({"ok": False, "kind": "csv", "message": idx_data.get("err", "Erro")}))
        return

    stem = os.path.splitext(os.path.basename(file_path))[0]
    out_path = os.path.join(EXPORT_DIR, f"{stem}_resumo.csv")
    cols = [
        "idx", "id", "created_at", "route", "operation", "executed",
        "entity", "cod_cliente", "lote", "numero_extrato", "data_ref",
        "resumo", "has_pdf", "pdf_valid", "alerts",
    ]
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(cols)
        for r in idx_data["records"]:
            w.writerow([
                r["idx"] + 1, r["id"], r["created_at"], r["route"], r["operation"],
                "SIM" if r["executed"] else "NAO", r["title_text"], r["cod_cliente"],
                r["lote"], r["numero_extrato"], r["data_emissao"], r["sub_text"],
                "SIM" if r["has_pdf"] else "NAO", "OK" if r["pdf_valid"] else ("-" if not r["has_pdf"] else "ERR"),
                " | ".join(r["alerts"]),
            ])

    print(json.dumps({
        "ok": True,
        "kind": "csv",
        "path": out_path,
        "message": f"CSV exportado ({len(idx_data['records'])} linhas) em {out_path}",
    }, ensure_ascii=False))


def cmd_extract_all_pdfs(args):
    ensure_dirs()
    file_path = args[0]
    with open(file_path, "r", encoding="utf-8-sig") as f:
        root_data = json.load(f)
    _, raw_list = extract_records_list(root_data)
    if not raw_list:
        print(json.dumps({"ok": False, "kind": "pdf_batch", "message": "Nenhum registro encontrado."}))
        return

    stem = os.path.splitext(os.path.basename(file_path))[0]
    out_dir = os.path.join(EXPORT_DIR, f"pdfs_{stem}")
    os.makedirs(out_dir, exist_ok=True)
    count = 0
    for i, item in enumerate(raw_list):
        if not isinstance(item, dict):
            continue
        raw_doc = item.get("document")
        try:
            doc = raw_doc if isinstance(raw_doc, dict) else json.loads(raw_doc)
            if not isinstance(doc, dict) or not isinstance(doc.get("Data"), list):
                continue
            d0 = doc["Data"][0]
            b64 = d0.get("PDF64", "")
            if not b64 or b64.startswith("[PDF Base64 omitido"):
                continue
            pdf_bytes = base64.b64decode(b64)
            ident = strip_braces(str(item.get("identifier", ""))) or f"reg_{i+1}"
            safe_ident = re.sub(r"[^0-9A-Za-z_\-]", "_", ident)
            with open(os.path.join(out_dir, f"{i+1:03d}_{safe_ident}.pdf"), "wb") as pf:
                pf.write(pdf_bytes)
            count += 1
        except Exception:
            continue

    print(json.dumps({
        "ok": count > 0,
        "kind": "pdf_batch",
        "path": out_dir,
        "message": f"{count} PDFs extraídos em {out_dir}" if count else "Nenhum PDF Base64 disponível neste arquivo.",
    }, ensure_ascii=False))


def cmd_export_audit_zip(args):
    if not args:
        print(json.dumps({"ok": False, "kind": "audit_zip", "message": "Arquivo não informado."}))
        return
    if APP_DIR not in sys.path:
        sys.path.insert(0, APP_DIR)
    import report_zip
    res = report_zip.export_audit_zip(args[0], build_index, extract_records_list)
    print(json.dumps(res, ensure_ascii=False))


def cmd_export_source_zip(_args):
    ensure_dirs()
    widgets_dir = os.path.dirname(APP_DIR)
    owl_path = os.path.join(widgets_dir, "mtech-payload.owl")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(EXPORT_DIR, f"mtech-payload-source-{ts}.zip")
    files_to_pack = [
        (owl_path, "mtech-payload.owl"),
        (os.path.join(APP_DIR, "cli.py"), "mtech_payload/cli.py"),
        (os.path.join(APP_DIR, "report_zip.py"), "mtech_payload/report_zip.py"),
        (os.path.join(APP_DIR, "README.md"), "mtech_payload/README.md"),
    ]
    packed = []
    try:
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for src, arc in files_to_pack:
                if os.path.isfile(src):
                    zf.write(src, arcname=arc)
                    packed.append(arc)
        size_fmt = human_bytes(os.path.getsize(out_path))
        print(json.dumps({
            "ok": len(packed) > 0,
            "kind": "source_zip",
            "path": out_path,
            "message": f"Código fonte empacotado ({len(packed)} arq · {size_fmt}) em {out_path}",
        }, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({
            "ok": False,
            "kind": "source_zip",
            "message": f"Falha ao empacotar código fonte: {exc}",
        }, ensure_ascii=False))


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "err": "Subcomando ausente."}))
        return
    sub = sys.argv[1]
    rest = sys.argv[2:]
    if sub == "view":
        cmd_view(rest)
    elif sub == "detail":
        cmd_detail(rest)
    elif sub == "browse":
        cmd_browse(rest)
    elif sub == "import_arch":
        cmd_import_arch(rest)
    elif sub == "pdf_inspect":
        cmd_pdf_inspect(rest)
    elif sub == "pdf_extract_one":
        cmd_pdf_extract_one(rest)
    elif sub == "export_issue_md":
        cmd_export_issue_md(rest)
    elif sub == "export_audit_zip":
        cmd_export_audit_zip(rest)
    elif sub == "export_source_zip":
        cmd_export_source_zip(rest)
    elif sub == "export_clean":
        cmd_export_clean(rest)
    elif sub == "export_csv":
        cmd_export_csv(rest)
    elif sub == "extract_all_pdfs":
        cmd_extract_all_pdfs(rest)
    else:
        print(json.dumps({"ok": False, "err": f"Subcomando desconhecido: {sub}"}))


if __name__ == "__main__":
    main()
