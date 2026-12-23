#!/usr/bin/env python3
"""Executive Data Health Report & per-route CSV ZIP exporter for MTech payloads."""

import base64
import csv
import hashlib
import html
import io
import json
import os
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)


def _default_export_dir():
    env_dir = os.environ.get("MTECH_EXPORT_DIR", "").strip()
    if env_dir:
        return env_dir
    if os.path.isdir("/sdcard") and os.access("/sdcard", os.W_OK):
        return "/sdcard/Documents/MTech"
    return os.path.join(REPO_DIR, "data", "exports")


EXPORT_DIR = _default_export_dir()


def _human_bytes(n):
    if n is None:
        return "0 B"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


def _safe_slug(name):
    s = name.strip().lstrip("/").lower()
    s = re.sub(r"[^a-z0-9_\-]+", "_", s)
    return s.strip("_") or "sem_rota"


def _csv_bytes(headers, rows):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    w.writerow(headers)
    for row in rows:
        w.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


def _compute_health_score(s):
    total = max(1, s.get("total", 0))
    score = 100.0
    score -= (s.get("executed_false", 0) / total) * 25.0
    score -= min(20.0, (s.get("redundant_docs", 0) / total) * 150.0)
    score -= min(15.0, (s.get("trailing_ws_count", 0) / total) * 35.0)
    if s.get("redundant_docs", 0) == 0 and s.get("alert_records", 0) > 0:
        score -= min(15.0, (s.get("alert_records", 0) / total) * 120.0)
    if s.get("sentinel_1899_count", 0) > 0:
        score -= 10.0
    if s.get("blank_lotno_count", 0) > 0:
        score -= 5.0
    if s.get("gross_zero_count", 0) > 0:
        score -= 8.0
    if s.get("food_schema_drift_count", 0) > 0:
        score -= 7.0
    if s.get("chick_weight_zero_count", 0) > 0:
        score -= 4.0
    if s.get("empty_gta_count", 0) > 0:
        score -= 3.0
    return max(0, min(100, round(score)))


def _score_label(score):
    if score >= 85:
        return "SAUDÁVEL", "#10B981"
    if score >= 60:
        return "ATENÇÃO", "#D97706"
    return "CRÍTICO", "#DC2626"


def _build_findings(idx_data, dup_by_route, samples_by_issue):
    s = idx_data["summary"]
    findings = []

    if s.get("executed_false", 0) > 0:
        pct = round(s["executed_false"] * 100.0 / max(1, s["total"]), 1)
        findings.append({
            "severity": "ALTA",
            "sev_cls": "sev-high",
            "title": "Fila de integração pendente (executed=false)",
            "count": s["executed_false"],
            "pct": f"{pct}%",
            "impact": "Nenhum ou parte dos eventos foram confirmados como processados no AgroCenter, indicando fila represada, falha silenciosa ou ausência de retorno de status.",
            "owner": "Integração / AgroCenter",
            "sample": samples_by_issue.get("executed_false", "—"),
        })

    if s.get("redundant_docs", 0) > 0:
        detail_rt = ", ".join(f"{rt} ({cnt})" for rt, cnt in dup_by_route.most_common() if cnt > 0)
        pct = round(s["redundant_docs"] * 100.0 / max(1, s["total"]), 1)
        findings.append({
            "severity": "ALTA",
            "sev_cls": "sev-high",
            "title": "Payloads idênticos duplicados (com IDs distintos)",
            "count": s["redundant_docs"],
            "pct": f"{pct}%",
            "impact": f"Registros redundantes que podem gerar reprocessamento e duplicação de entregas/alojamentos. Rotas afetadas: {detail_rt}.",
            "owner": "Origem MTech / Idempotência",
            "sample": samples_by_issue.get("duplicate", "—"),
        })

    if s.get("food_schema_drift_count", 0) > 0:
        findings.append({
            "severity": "ALTA",
            "sev_cls": "sev-high",
            "title": "Divergência de schema (schema drift) em /fooddelivery",
            "count": s["food_schema_drift_count"],
            "pct": "pontual",
            "impact": "Registros com campos extras não padronizados (irn, creationDate), deliveryDate em formato ISO completo e vehicleNo em branco.",
            "owner": "Origem MTech",
            "sample": samples_by_issue.get("food_drift", "—"),
        })

    if s.get("sentinel_1899_count", 0) > 0 or s.get("blank_lotno_count", 0) > 0:
        cnt = max(s.get("sentinel_1899_count", 0), s.get("blank_lotno_count", 0))
        findings.append({
            "severity": "MÉDIA",
            "sev_cls": "sev-med",
            "title": "Datas sentinela (1899) e lotNo em branco em /vaccinationmedication",
            "count": cnt,
            "pct": f"{s.get('sentinel_1899_count', 0)} datas / {s.get('blank_lotno_count', 0)} lotes",
            "impact": "treatmentDateRange preenchido com 'Nov 30 1899' (valor nulo padrão Delphi/SQL) e lotNo composto apenas por espaços, prejudicando rastreabilidade sanitária.",
            "owner": "Origem MTech",
            "sample": samples_by_issue.get("sentinel_1899", "—"),
        })

    if s.get("chick_weight_zero_count", 0) > 0:
        findings.append({
            "severity": "MÉDIA",
            "sev_cls": "sev-med",
            "title": "Peso do pintinho zerado/inválido em /accommodationdata",
            "count": s["chick_weight_zero_count"],
            "pct": "pontual",
            "impact": "Registros com chickWeight <= 0 comprometem indicadores zootécnicos de alojamento.",
            "owner": "Origem MTech",
            "sample": samples_by_issue.get("chick_weight", "—"),
        })

    if s.get("empty_gta_count", 0) > 0:
        findings.append({
            "severity": "MÉDIA",
            "sev_cls": "sev-med",
            "title": "GTA vazia em /scheduledslaughter",
            "count": s["empty_gta_count"],
            "pct": "pontual",
            "impact": "Agendamentos de abate sem número de GTA podem bloquear conferência fiscal/sanitária.",
            "owner": "Origem MTech",
            "sample": samples_by_issue.get("empty_gta", "—"),
        })

    if s.get("trailing_ws_count", 0) > 0:
        pct = round(s["trailing_ws_count"] * 100.0 / max(1, s["total"]), 1)
        findings.append({
            "severity": "BAIXA",
            "sev_cls": "sev-low",
            "title": "Espaços em branco à direita (padding CHAR) em complexEntityNo",
            "count": s["trailing_ws_count"],
            "pct": f"{pct}%",
            "impact": "Se o consumidor não aplicar TRIM(), chaves com espaços não cruzam com /batch e /scheduledslaughter (que vêm sem padding).",
            "owner": "Origem MTech / AgroCenter",
            "sample": samples_by_issue.get("trailing_ws", "—"),
        })

    if s.get("gross_zero_count", 0) > 0:
        findings.append({
            "severity": "BAIXA",
            "sev_cls": "sev-low",
            "title": "Peso bruto zerado (farmGrossWeight = 0.0) em /livechickenweight",
            "count": s["gross_zero_count"],
            "pct": "rota afetada",
            "impact": "Embora farmNetWeight e farmAverageWeight estejam preenchidos, o campo farmGrossWeight não está sendo populado na origem.",
            "owner": "Origem MTech",
            "sample": samples_by_issue.get("gross_zero", "—"),
        })

    pdf_dups = [r for r in idx_data["records"] if any("duplicado" in a.lower() for a in r.get("alerts", [])) and r.get("has_pdf")]
    if pdf_dups:
        findings.append({
            "severity": "ALTA",
            "sev_cls": "sev-high",
            "title": "Duplicidade de Extrato/IRN em documentos PDF",
            "count": len(pdf_dups),
            "pct": "pontual",
            "impact": "Mesmo Numero_Extrato e BrimGrowSettlementsIRN enviados mais de uma vez com IDs distintos.",
            "owner": "Origem MTech / Idempotência",
            "sample": f"Reg #{pdf_dups[0]['idx']+1} ({pdf_dups[0]['title_text']} · {pdf_dups[0]['numero_extrato']})",
        })

    return findings


def _build_svg_bar_chart(routes):
    if not routes:
        return ""
    max_cnt = max(r["count"] for r in routes) or 1
    row_h = 28
    bar_x = 185
    bar_max_w = 290
    height = len(routes) * row_h + 18
    elems = []
    for i, r in enumerate(routes[:12]):
        y = 10 + i * row_h
        w_total = max(4, round((r["count"] / max_cnt) * bar_max_w))
        w_dup = round((r.get("redundant", 0) / max_cnt) * bar_max_w)
        label = html.escape(r["label"])
        elems.append(
            f'<text x="{bar_x - 8}" y="{y + 14}" text-anchor="end" font-size="10" fill="#1E293B" font-family="monospace">{label}</text>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{w_total}" height="15" rx="3" fill="#0B3B8C"/>'
            + (f'<rect x="{bar_x + w_total - w_dup}" y="{y + 3}" width="{w_dup}" height="15" rx="2" fill="#B8860B"/>' if w_dup >= 2 else "")
            + f'<text x="{bar_x + w_total + 6}" y="{y + 14}" font-size="9.5" fill="#334155">{r["count"]} ({r["pct"]}%)</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 560 {height}" width="100%" '
        f'style="display:block;margin-top:6px;">{"".join(elems)}</svg>'
    )


def _fmt_int(val):
    return f"{int(val):,}".replace(",", ".")


def _build_executive_html(idx_data, score, findings, route_files_info):
    esc = html.escape
    s = idx_data["summary"]
    label_txt, label_color = _score_label(score)
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    route_rows = ""
    for rt in s.get("routes", []):
        rf = route_files_info.get(rt["label"], "—")
        route_rows += f"""
        <tr>
            <td><code>{esc(rt['label'])}</code></td>
            <td class="num">{_fmt_int(rt['count'])}</td>
            <td class="num">{rt['pct']}%</td>
            <td class="num">{_fmt_int(rt['unique_entities'])}</td>
            <td class="num {'warn' if rt['pend'] else 'ok'}">{_fmt_int(rt['pend'])}</td>
            <td class="num {'bad' if rt['redundant'] else ''}">{_fmt_int(rt['redundant'])}</td>
            <td class="num {'warn' if rt['trailing_ws'] else ''}">{_fmt_int(rt['trailing_ws'])}</td>
            <td class="small"><code>{esc(rf)}</code></td>
        </tr>"""

    finding_cards = ""
    if not findings:
        finding_cards = '<p class="ok-box">Nenhuma anomalia relevante detectada neste payload.</p>'
    else:
        for f in findings:
            finding_cards += f"""
            <div class="finding {f['sev_cls']}">
                <div class="finding-head">
                    <span class="badge {f['sev_cls']}">{esc(f['severity'])}</span>
                    <strong>{esc(f['title'])}</strong>
                    <span class="finding-count">{esc(str(f['count']))} reg. ({esc(f['pct'])})</span>
                </div>
                <p class="finding-impact">{esc(f['impact'])}</p>
                <div class="finding-meta">
                    <span><strong>Responsável sugerido:</strong> {esc(f['owner'])}</span>
                    <span><strong>Amostra:</strong> <code>{esc(str(f['sample']))}</code></span>
                </div>
            </div>"""

    chart_svg = _build_svg_bar_chart(s.get("routes", []))

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>Relatório Executivo de Saúde dos Dados · MTech → AgroCenter</title>
<style>
  @page {{ size: A4; margin: 14mm 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #0F172A;
    font-size: 10pt;
    line-height: 1.4;
    margin: 0;
  }}
  .header {{
    background: linear-gradient(135deg, #082A66 0%, #0B3B8C 58%, #009FE3 100%);
    border-bottom: 4px solid #B8860B;
    color: #FFFFFF;
    padding: 16px 20px;
    border-radius: 10px;
    margin-bottom: 14px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .header h1 {{ margin: 0 0 4px 0; font-size: 16pt; letter-spacing: -0.2px; }}
  .header .sub {{ font-size: 8.8pt; color: #E0F4FD; }}
  .score-box {{
    text-align: center;
    background: rgba(255,255,255,0.12);
    border: 2px solid {label_color};
    border-radius: 10px;
    padding: 8px 16px;
    min-width: 112px;
  }}
  .score-num {{ font-size: 20pt; font-weight: 800; color: #FFFFFF; line-height: 1.05; }}
  .score-lbl {{ font-size: 7.5pt; font-weight: 700; letter-spacing: 0.6px; color: {label_color}; }}
  .kpis {{
    display: table;
    width: 100%;
    border-spacing: 8px 0;
    margin: 0 -8px 14px -8px;
  }}
  .kpi {{
    display: table-cell;
    width: 25%;
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 10px 12px;
  }}
  .kpi .k {{ font-size: 7.2pt; text-transform: uppercase; color: #64748B; font-weight: 700; }}
  .kpi .v {{ font-size: 15pt; font-weight: 800; color: #0F172A; margin: 2px 0; }}
  .kpi .d {{ font-size: 7.8pt; color: #475569; }}
  h2 {{
    font-size: 10.5pt;
    color: #0B3B8C;
    border-bottom: 2px solid #009FE3;
    padding-bottom: 3px;
    margin: 14px 0 8px 0;
    text-transform: uppercase;
    letter-spacing: 0.4px;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 8.2pt; margin-bottom: 8px; }}
  th {{
    background: #F1F5F9;
    color: #334155;
    text-align: left;
    padding: 6px 5px;
    border-bottom: 2px solid #CBD5E1;
    font-size: 7.2pt;
    text-transform: uppercase;
  }}
  td {{ padding: 5px 5px; border-bottom: 1px solid #E2E8F0; vertical-align: top; }}
  td.num, th.num {{ text-align: right; }}
  td.small {{ font-size: 7.2pt; color: #475569; }}
  .ok {{ color: #059669; font-weight: 700; }}
  .warn {{ color: #B45309; font-weight: 700; }}
  .bad {{ color: #DC2626; font-weight: 700; }}
  .chart-card {{
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    padding: 10px 12px;
    margin-bottom: 10px;
  }}
  .legend {{ font-size: 7.5pt; color: #475569; margin-top: 4px; }}
  .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }}
  .finding {{
    border: 1px solid #E2E8F0;
    border-left-width: 4px;
    border-radius: 6px;
    padding: 8px 10px;
    margin-bottom: 7px;
    page-break-inside: avoid;
    background: #FFFFFF;
  }}
  .finding.sev-high {{ border-left-color: #DC2626; background: #FEF2F2; }}
  .finding.sev-med {{ border-left-color: #D97706; background: #FFFBEB; }}
  .finding.sev-low {{ border-left-color: #0284C7; background: #F0F9FF; }}
  .finding-head {{ display: flex; align-items: center; gap: 8px; font-size: 8.8pt; margin-bottom: 3px; }}
  .finding-count {{ margin-left: auto; font-size: 8pt; font-weight: 700; color: #334155; }}
  .badge {{
    font-size: 7pt;
    font-weight: 800;
    padding: 2px 6px;
    border-radius: 4px;
    color: #FFFFFF;
    text-transform: uppercase;
  }}
  .badge.sev-high {{ background: #DC2626; }}
  .badge.sev-med {{ background: #D97706; }}
  .badge.sev-low {{ background: #0284C7; }}
  .finding-impact {{ margin: 2px 0 4px 0; font-size: 8.3pt; color: #1E293B; }}
  .finding-meta {{ font-size: 7.6pt; color: #475569; display: flex; justify-content: space-between; gap: 12px; }}
  .ok-box {{ background: #ECFDF5; border: 1px solid #6EE7B7; color: #065F46; padding: 10px; border-radius: 6px; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 7.6pt; background: rgba(15,23,42,0.06); padding: 1px 4px; border-radius: 3px; }}
  .footer {{ margin-top: 14px; font-size: 7.5pt; color: #64748B; text-align: center; border-top: 1px solid #E2E8F0; padding-top: 6px; }}
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>Relatório Executivo · Saúde dos Dados</h1>
      <div class="sub">Integração MTech → AgroCenter · Arquivo: <strong>{esc(idx_data['name'])}</strong> ({esc(idx_data['size_fmt'])})</div>
      <div class="sub">Janela created_at: {esc(s.get('min_ts') or '—')} até {esc(s.get('max_ts') or '—')} · Gerado em {now_str}</div>
    </div>
    <div class="score-box">
      <div class="score-num">{score}%</div>
      <div class="score-lbl">{label_txt}</div>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi">
      <div class="k">Total de Registros</div>
      <div class="v">{_fmt_int(s.get('total', 0))}</div>
      <div class="d">{s.get('routes_count', 0)} rota(s) · {_fmt_int(s.get('unique_entities', 0))} entidades únicas</div>
    </div>
    <div class="kpi">
      <div class="k">Pendentes (executed=false)</div>
      <div class="v {'bad' if s.get('executed_false', 0) else 'ok'}">{_fmt_int(s.get('executed_false', 0))}</div>
      <div class="d">{_fmt_int(s.get('executed_true', 0))} executados com sucesso</div>
    </div>
    <div class="kpi">
      <div class="k">Payloads Duplicados</div>
      <div class="v {'warn' if s.get('redundant_docs', 0) else 'ok'}">{_fmt_int(s.get('redundant_docs', 0))}</div>
      <div class="d">Registros redundantes na mesma rota</div>
    </div>
    <div class="kpi">
      <div class="k">Padding CHAR (Espaços)</div>
      <div class="v {'warn' if s.get('trailing_ws_count', 0) else 'ok'}">{_fmt_int(s.get('trailing_ws_count', 0))}</div>
      <div class="d">complexEntityNo com espaços à direita</div>
    </div>
  </div>

  <h2>1. Volume e Saúde por Rota</h2>
  <div class="chart-card">
    {chart_svg}
    <div class="legend">
      <span class="dot" style="background:#0B3B8C;"></span>Volume total da rota &nbsp;&nbsp;
      <span class="dot" style="background:#B8860B;"></span>Parcela duplicada (redundante)
    </div>
  </div>
  <table>
    <thead>
      <tr>
        <th>Rota</th>
        <th class="num">Registros</th>
        <th class="num">%</th>
        <th class="num">Únicos</th>
        <th class="num">Pend.</th>
        <th class="num">Dup.</th>
        <th class="num">Padding</th>
        <th>Arquivo CSV no ZIP</th>
      </tr>
    </thead>
    <tbody>
      {route_rows}
    </tbody>
  </table>

  <h2>2. Principais Problemas de Saúde dos Dados</h2>
  {finding_cards}

  <h2>3. Conteúdo deste Pacote (.zip)</h2>
  <table>
    <thead><tr><th style="width:42%;">Arquivo</th><th style="width:58%;">Finalidade</th></tr></thead>
    <tbody>
      <tr><td><code>RELATORIO_EXECUTIVO.pdf</code><br><code>RELATORIO_EXECUTIVO.html</code> / <code>.md</code></td><td>Visão executiva consolidada para gestão, suporte e avaliação por agentes de IA.</td></tr>
      <tr><td><code>csv/00_resumo_geral.csv</code></td><td>Métricas agregadas por rota (UTF-8 BOM, separador <code>;</code>, pronto para Excel pt-BR).</td></tr>
      <tr><td><code>csv/01_*.csv ...</code></td><td>Um arquivo CSV por rota contendo os campos originais do <code>document</code> + flags de auditoria (<code>has_trailing_ws</code>, <code>is_duplicate</code>, <code>alerts</code>).</td></tr>
      <tr><td><code>csv/99_anomalias_detalhadas.csv</code></td><td>Lista filtrada com os registros que apresentam anomalias ou alertas de qualidade.</td></tr>
    </tbody>
  </table>

  <div class="footer">MTech Payload Inspector · Relatório gerado automaticamente em {now_str}</div>
</body>
</html>"""


def _build_executive_md(idx_data, score, findings, route_files_info):
    s = idx_data["summary"]
    label_txt, _ = _score_label(score)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        "# Relatório Executivo de Saúde dos Dados · MTech → AgroCenter",
        "",
        f"- **Arquivo:** `{idx_data['name']}` ({idx_data['size_fmt']})",
        f"- **Data da geração:** {now_str}",
        f"- **Score de Saúde dos Dados:** **{score}% ({label_txt})**",
        f"- **Janela `created_at`:** `{s.get('min_ts') or '—'}` até `{s.get('max_ts') or '—'}`",
        f"- **Total:** `{s.get('total', 0)}` registros em `{s.get('routes_count', 0)}` rota(s) · `{s.get('unique_entities', 0)}` entidades únicas",
        f"- **Execução:** `{s.get('executed_true', 0)}` executados · `{s.get('executed_false', 0)}` pendentes (`executed=false`)",
        f"- **Duplicidades redundantes:** `{s.get('redundant_docs', 0)}` · **Padding CHAR:** `{s.get('trailing_ws_count', 0)}`",
        "",
        "## 1. Resumo por Rota",
        "",
        "| Rota | Registros | % | Únicos | Pendentes | Duplicados | Padding CHAR | CSV no ZIP |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for rt in s.get("routes", []):
        rf = route_files_info.get(rt["label"], "—")
        lines.append(
            f"| `{rt['label']}` | {rt['count']} | {rt['pct']}% | {rt['unique_entities']} | "
            f"{rt['pend']} | {rt['redundant']} | {rt['trailing_ws']} | `{rf}` |"
        )
    lines += ["", "## 2. Principais Problemas Priorizados", ""]
    if not findings:
        lines.append("- Nenhuma anomalia relevante detectada.")
    else:
        for f in findings:
            lines.append(f"### [{f['severity']}] {f['title']} ({f['count']} reg. · {f['pct']})")
            lines.append(f"- **Impacto:** {f['impact']}")
            lines.append(f"- **Responsável sugerido:** {f['owner']}")
            lines.append(f"- **Amostra:** `{f['sample']}`")
            lines.append("")
    return "\n".join(lines) + "\n"


def export_audit_zip(file_path, build_index_fn, extract_records_list_fn):
    os.makedirs(EXPORT_DIR, exist_ok=True)
    idx_data = build_index_fn(file_path)
    if not idx_data.get("ok"):
        return {
            "ok": False,
            "kind": "audit_zip",
            "message": idx_data.get("err", "Erro ao analisar o payload."),
        }

    with open(file_path, "r", encoding="utf-8-sig") as f:
        root_data = json.load(f)
    _, raw_list = extract_records_list_fn(root_data)
    if raw_list is None:
        return {
            "ok": False,
            "kind": "audit_zip",
            "message": "Estrutura JSON não reconhecida.",
        }

    by_route = defaultdict(list)
    route_keys_order = defaultdict(list)
    route_keys_seen = defaultdict(set)
    doc_hash_counts = Counter()
    dup_by_route = Counter()
    samples_by_issue = {}
    parsed_cache = []

    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            parsed_cache.append(None)
            continue
        rt = str(item.get("route", "") or "") or "(vazio)"
        raw_doc = item.get("document")
        if isinstance(raw_doc, dict):
            parsed_doc = raw_doc
        elif isinstance(raw_doc, str) and raw_doc.strip():
            try:
                parsed_doc = json.loads(raw_doc)
            except Exception:
                parsed_doc = {"_raw_error": raw_doc[:200]}
        else:
            parsed_doc = {}

        flat = {}
        doc_hash = ""
        has_pdf = False
        pdf_valid = ""
        pdf_bytes = 0
        if isinstance(parsed_doc, dict) and "Data" in parsed_doc and isinstance(parsed_doc.get("Data"), list):
            flat["Schema"] = parsed_doc.get("Schema", "")
            if parsed_doc["Data"] and isinstance(parsed_doc["Data"][0], dict):
                d0 = parsed_doc["Data"][0]
                flat["Cod_Cliente"] = d0.get("Cod_Cliente", "")
                pdf_val = d0.get("PDF64", "")
                if isinstance(pdf_val, str) and pdf_val:
                    has_pdf = True
                    if pdf_val.startswith("[PDF Base64 omitido"):
                        pdf_valid = "OMITIDO"
                    else:
                        try:
                            raw_pdf = base64.b64decode(pdf_val, validate=True)
                            pdf_bytes = len(raw_pdf)
                            pdf_valid = "OK" if raw_pdf.startswith(b"%PDF") else "INVALIDO"
                        except Exception:
                            pdf_valid = "INVALIDO"
                raw_dd = d0.get("Demais_Dados")
                dd = raw_dd if isinstance(raw_dd, dict) else (json.loads(raw_dd) if isinstance(raw_dd, str) and raw_dd.strip() else {})
                if isinstance(dd, dict):
                    for k, v in dd.items():
                        flat[k] = v
            flat["has_pdf"] = "SIM" if has_pdf else "NAO"
            flat["pdf_valid"] = pdf_valid
            flat["pdf_bytes"] = pdf_bytes
        elif isinstance(parsed_doc, dict):
            canon = json.dumps(parsed_doc, sort_keys=True, ensure_ascii=False)
            doc_hash = f"{rt}|{hashlib.md5(canon.encode('utf-8')).hexdigest()}"
            doc_hash_counts[doc_hash] += 1
            for k, v in parsed_doc.items():
                flat[k] = v

        for k in flat.keys():
            if k not in route_keys_seen[rt]:
                route_keys_seen[rt].add(k)
                route_keys_order[rt].append(k)

        rec_info = idx_data["records"][idx] if idx < len(idx_data["records"]) else {}
        ce_raw = flat.get("complexEntityNo", "")
        has_ws = isinstance(ce_raw, str) and ce_raw != ce_raw.strip()

        if "executed_false" not in samples_by_issue and not item.get("executed", False):
            samples_by_issue["executed_false"] = f"{rt} · ID {item.get('id','')[:8]}… ({rec_info.get('title_text','')})"
        if "trailing_ws" not in samples_by_issue and has_ws:
            samples_by_issue["trailing_ws"] = f"{rt} · {repr(ce_raw)}"
        if "food_drift" not in samples_by_issue and rt == "/fooddelivery" and ("irn" in flat or "creationDate" in flat):
            samples_by_issue["food_drift"] = f"ID {item.get('id','')[:8]}… · deliveryDate={flat.get('deliveryDate','')}"
        if "sentinel_1899" not in samples_by_issue and rt == "/vaccinationmedication" and "1899" in str(flat.get("treatmentDateRange", "")):
            samples_by_issue["sentinel_1899"] = f"{rec_info.get('title_text','')} · {flat.get('treatmentDateRange','')}"
        if "chick_weight" not in samples_by_issue and rt == "/accommodationdata" and (flat.get("chickWeight") or 0) <= 0:
            samples_by_issue["chick_weight"] = f"{rec_info.get('title_text','')} · chickWeight={flat.get('chickWeight')}"
        if "empty_gta" not in samples_by_issue and rt == "/scheduledslaughter" and not str(flat.get("gtaNumber", "")).strip():
            samples_by_issue["empty_gta"] = f"{rec_info.get('title_text','')} · ID {item.get('id','')[:8]}…"
        if "gross_zero" not in samples_by_issue and rt == "/livechickenweight" and (flat.get("farmGrossWeight") or 0) == 0:
            samples_by_issue["gross_zero"] = f"{rec_info.get('title_text','')} · NF {str(flat.get('fiscalNote','')).strip()}"

        entry = {
            "idx": idx,
            "item": item,
            "flat": flat,
            "doc_hash": doc_hash,
            "has_ws": has_ws,
            "rec_info": rec_info,
        }
        parsed_cache.append(entry)
        by_route[rt].append(entry)

    for h, cnt in doc_hash_counts.items():
        if cnt > 1:
            rt = h.split("|", 1)[0]
            dup_by_route[rt] += (cnt - 1)
    for entry in parsed_cache:
        if entry and entry["doc_hash"] and doc_hash_counts[entry["doc_hash"]] > 1:
            if "duplicate" not in samples_by_issue:
                samples_by_issue["duplicate"] = f"{entry['item'].get('route','')} · {entry['rec_info'].get('title_text','')}"
            break

    score = _compute_health_score(idx_data["summary"])
    findings = _build_findings(idx_data, dup_by_route, samples_by_issue)

    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = os.path.splitext(os.path.basename(file_path))[0]
    zip_path = os.path.join(EXPORT_DIR, f"auditoria_mtech_{stem}_{ts_slug}.zip")

    route_files_info = {}
    anomalies_rows = []
    meta_cols = ["idx", "id", "created_at", "operation", "executed"]
    audit_cols = ["has_trailing_ws", "is_duplicate", "alerts_count", "alerts"]

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        sorted_routes = [r["label"] for r in idx_data["summary"].get("routes", [])]
        for r_i, rt in enumerate(sorted_routes, 1):
            entries = by_route.get(rt, [])
            fname = f"csv/{r_i:02d}_{_safe_slug(rt)}.csv"
            route_files_info[rt] = fname
            dyn_cols = route_keys_order[rt]
            headers = meta_cols + dyn_cols + audit_cols
            rows = []
            for e in entries:
                it = e["item"]
                fl = e["flat"]
                ri = e["rec_info"]
                is_dup = bool(e["doc_hash"] and doc_hash_counts[e["doc_hash"]] > 1)
                alerts = ri.get("alerts", [])
                row = [
                    e["idx"] + 1,
                    it.get("id", ""),
                    it.get("created_at", ""),
                    it.get("operation", ""),
                    "SIM" if it.get("executed", False) else "NAO",
                ]
                for c in dyn_cols:
                    val = fl.get(c, "")
                    if isinstance(val, (dict, list)):
                        val = json.dumps(val, ensure_ascii=False)
                    row.append(val)
                row += [
                    "SIM" if e["has_ws"] else "NAO",
                    "SIM" if is_dup else "NAO",
                    len(alerts),
                    " | ".join(alerts),
                ]
                rows.append(row)

                if alerts:
                    anomalies_rows.append([
                        e["idx"] + 1,
                        rt,
                        it.get("id", ""),
                        it.get("created_at", ""),
                        ri.get("title_text", ""),
                        "SIM" if it.get("executed", False) else "NAO",
                        "SIM" if e["has_ws"] else "NAO",
                        "SIM" if is_dup else "NAO",
                        len(alerts),
                        " | ".join(alerts),
                    ])
            zf.writestr(fname, _csv_bytes(headers, rows))

        sum_headers = ["rota", "registros", "pct", "executados", "pendentes", "entidades_unicas", "duplicados", "padding_char", "csv_arquivo"]
        sum_rows = [
            [
                rt["label"], rt["count"], rt["pct"], rt["exec"], rt["pend"],
                rt["unique_entities"], rt["redundant"], rt["trailing_ws"],
                route_files_info.get(rt["label"], ""),
            ]
            for rt in idx_data["summary"].get("routes", [])
        ]
        zf.writestr("csv/00_resumo_geral.csv", _csv_bytes(sum_headers, sum_rows))

        anom_headers = ["idx", "rota", "id", "created_at", "entidade", "executado", "has_trailing_ws", "is_duplicate", "alerts_count", "alerts"]
        zf.writestr("csv/99_anomalias_detalhadas.csv", _csv_bytes(anom_headers, anomalies_rows))

        md_content = _build_executive_md(idx_data, score, findings, route_files_info)
        html_content = _build_executive_html(idx_data, score, findings, route_files_info)
        zf.writestr("RELATORIO_EXECUTIVO.md", md_content.encode("utf-8"))
        zf.writestr("RELATORIO_EXECUTIVO.html", html_content.encode("utf-8"))

        pdf_ok = False
        try:
            import weasyprint
            pdf_bytes = weasyprint.HTML(string=html_content).write_pdf()
            zf.writestr("RELATORIO_EXECUTIVO.pdf", pdf_bytes)
            pdf_ok = True
        except Exception as e:
            zf.writestr("RELATORIO_EXECUTIVO_PDF_ERRO.txt", str(e).encode("utf-8"))

        files_count = len(zf.namelist())

    sz = os.path.getsize(zip_path)
    return {
        "ok": True,
        "kind": "audit_zip",
        "path": zip_path,
        "size_fmt": _human_bytes(sz),
        "files_count": files_count,
        "score": score,
        "pdf_ok": pdf_ok,
        "message": f"Pacote .ZIP gerado ({_human_bytes(sz)}, {files_count} arq., Saúde: {score}%)",
    }
