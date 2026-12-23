#!/usr/bin/env python3
"""Executive PDF dossier generator for a canonical MTech batch (C.Vale 60/30/10 visual identity).

Includes crisp vector SVG charts:
  - Flow funnel: Forecast x Accommodated x Scheduled Slaughter x Live Weight heads
  - Average weight per delivery/load with weighted average (Old Gold) & projected avg (Cyan)
  - Feed deliveries by date & feed type with cumulative kg
  - DOA per load
  - Automated batch data-quality alerts & full 6-route detail tables
"""

import base64
import html
import math
import os
import re
import statistics
from collections import defaultdict
from datetime import datetime

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
LOGO_PATH = os.path.join(REPO_DIR, "web", "assets", "cvale-logo.png")
EXPORT_DIR = os.environ.get("MTECH_EXPORT_DIR", "").strip() or os.path.join(REPO_DIR, "data", "exports")

# C.Vale 60/30/10 Palette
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


def _fmt_int(val):
    try:
        return f"{int(round(float(val or 0))):,}".replace(",", ".")
    except Exception:
        return "0"


def _fmt_num(val, dec=2):
    try:
        s = f"{float(val or 0):,.{dec}f}"
        return s.replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return "0"


def _human_bytes(n):
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


def _load_logo_data_uri():
    if os.path.isfile(LOGO_PATH):
        try:
            with open(LOGO_PATH, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            return f"data:image/png;base64,{b64}"
        except Exception:
            pass
    return ""


def _svg_flow_chart(kpis):
    rows = [
        ("Previsto", kpis.get("forecast_heads", 0), CYAN),
        ("Alojado Real", kpis.get("accommodation_heads", 0), "#0284C7"),
        ("Abate Agendado", kpis.get("slaughter_heads", 0), GOLD),
        ("Frango Vivo Pesado", kpis.get("weight_heads", 0), COBALT),
    ]
    max_v = max([r[1] for r in rows] + [1])
    w_svg, row_h = 560, 28
    bar_x, bar_max_w = 135, 330
    h_svg = len(rows) * row_h + 14
    elems = []
    for i, (lbl, val, color) in enumerate(rows):
        y = 8 + i * row_h
        bw = max(3, round((val / max_v) * bar_max_w)) if val > 0 else 0
        elems.append(
            f'<text x="{bar_x - 8}" y="{y + 14}" text-anchor="end" font-size="9.5" fill="{TEXT}" font-weight="600">{html.escape(lbl)}</text>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{bar_max_w}" height="15" rx="3" fill="#E6EEF7"/>'
            + (f'<rect x="{bar_x}" y="{y + 3}" width="{bw}" height="15" rx="3" fill="{color}"/>' if bw else "")
            + f'<text x="{bar_x + bar_max_w + 8}" y="{y + 14}" font-size="9.5" fill="{TEXT}" font-weight="700">{_fmt_int(val)} aves</text>'
        )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_svg} {h_svg}" width="100%" style="display:block;">{"".join(elems)}</svg>'


def _svg_avg_weight_chart(weights, slaughters, weighted_avg):
    vals = [float(w.get("farm_average_weight") or 0) for w in weights if float(w.get("farm_average_weight") or 0) > 0]
    if not vals:
        return '<p class="muted-box">Sem pesagens com peso médio &gt; 0 para exibir gráfico.</p>', {}

    proj_vals = [float(s.get("projected_average_weight") or 0) for s in slaughters if float(s.get("projected_average_weight") or 0) > 0]
    proj_avg = statistics.mean(proj_vals) if proj_vals else 0.0

    min_v = min(vals)
    max_v = max(vals)
    mean_v = statistics.mean(vals)
    std_v = statistics.pstdev(vals) if len(vals) > 1 else 0.0

    ref_vals = vals + ([weighted_avg] if weighted_avg > 0 else []) + ([proj_avg] if proj_avg > 0 else [])
    y_min = max(0.0, min(ref_vals) - max(0.15, (max(ref_vals) - min(ref_vals)) * 0.25))
    y_max = max(ref_vals) + max(0.15, (max(ref_vals) - min(ref_vals)) * 0.25)
    if y_max <= y_min:
        y_max = y_min + 1.0

    w_svg, h_svg = 560, 175
    pl, pr, pt, pb = 46, 18, 18, 34
    cw = w_svg - pl - pr
    ch = h_svg - pt - pb

    def y_pos(v):
        return pt + ch - ((v - y_min) / (y_max - y_min)) * ch

    n = len(weights)
    slot = cw / max(1, n)
    bw = min(34, max(8, slot * 0.64))

    elems = []
    # Grid lines
    for gi in range(5):
        gv = y_min + (y_max - y_min) * gi / 4.0
        gy = y_pos(gv)
        elems.append(
            f'<line x1="{pl}" y1="{gy:.1f}" x2="{w_svg - pr}" y2="{gy:.1f}" stroke="{BORDER}" stroke-width="0.7"/>'
            f'<text x="{pl - 6}" y="{gy + 3:.1f}" text-anchor="end" font-size="8" fill="{MUTED}">{_fmt_num(gv, 2)}</text>'
        )

    for i, w in enumerate(weights):
        av = float(w.get("farm_average_weight") or 0)
        if av <= 0:
            continue
        cx = pl + i * slot + slot / 2
        x = cx - bw / 2
        y = y_pos(av)
        bh = max(2, (pt + ch) - y)
        nf = str(w.get("fiscal_note") or "").strip().lstrip("0") or f"#{i + 1}"
        elems.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{COBALT}"/>'
            + (f'<text x="{cx:.1f}" y="{y - 3:.1f}" text-anchor="middle" font-size="7" fill="{COBALT_DARK}" font-weight="700">{_fmt_num(av, 2)}</text>' if n <= 16 else "")
            + f'<text x="{cx:.1f}" y="{pt + ch + 11}" text-anchor="middle" font-size="7" fill="{MUTED}">{html.escape(nf[:8])}</text>'
        )

    if weighted_avg > 0:
        wy = y_pos(weighted_avg)
        elems.append(
            f'<line x1="{pl}" y1="{wy:.1f}" x2="{w_svg - pr}" y2="{wy:.1f}" stroke="{GOLD}" stroke-width="1.8" stroke-dasharray="5,3"/>'
        )
    if proj_avg > 0:
        py = y_pos(proj_avg)
        elems.append(
            f'<line x1="{pl}" y1="{py:.1f}" x2="{w_svg - pr}" y2="{py:.1f}" stroke="{CYAN}" stroke-width="1.6" stroke-dasharray="3,3"/>'
        )

    # X axis
    elems.append(f'<line x1="{pl}" y1="{pt + ch}" x2="{w_svg - pr}" y2="{pt + ch}" stroke="{MUTED}" stroke-width="0.9"/>')
    elems.append(f'<text x="{pl + cw / 2}" y="{h_svg - 4}" text-anchor="middle" font-size="8" fill="{MUTED}">Nota Fiscal / Entrega</text>')

    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_svg} {h_svg}" width="100%" style="display:block;">{"".join(elems)}</svg>'
    stats = {
        "min": min_v,
        "max": max_v,
        "amp": max_v - min_v,
        "mean": mean_v,
        "std": std_v,
        "weighted": weighted_avg,
        "projected": proj_avg,
        "diff_proj": (weighted_avg - proj_avg) if (weighted_avg > 0 and proj_avg > 0) else None,
    }
    return svg, stats


def _svg_food_chart(food):
    if not food:
        return '<p class="muted-box">Sem entregas de ração registradas para este lote.</p>', []
    by_date = defaultdict(float)
    by_type = defaultdict(float)
    for f in food:
        raw_dt = str(f.get("delivery_date") or "").strip()[:10]
        dt = "Sem data" if (not raw_dt or "1899" in raw_dt) else raw_dt
        w = float(f.get("delivered_weight") or 0)
        by_date[dt] += w
        ft = str(f.get("feed_type_no") or "").strip() or "(sem tipo)"
        by_type[ft] += w

    dates = sorted(by_date.keys(), key=lambda x: ("1" if x == "Sem data" else "0", x))
    max_w = max([by_date[d] for d in dates] + [1])
    w_svg, h_svg = 560, 155
    pl, pr, pt, pb = 54, 18, 18, 32
    cw = w_svg - pl - pr
    ch = h_svg - pt - pb
    slot = cw / max(1, len(dates))
    bw = min(46, max(12, slot * 0.58))

    elems = []
    for gi in range(4):
        gv = max_w * gi / 3.0
        gy = pt + ch - (gv / max_w) * ch
        elems.append(
            f'<line x1="{pl}" y1="{gy:.1f}" x2="{w_svg - pr}" y2="{gy:.1f}" stroke="{BORDER}" stroke-width="0.7"/>'
            f'<text x="{pl - 6}" y="{gy + 3:.1f}" text-anchor="end" font-size="8" fill="{MUTED}">{_fmt_int(gv)}</text>'
        )

    running = 0.0
    for i, dt in enumerate(dates):
        val = by_date[dt]
        running += val
        cx = pl + i * slot + slot / 2
        x = cx - bw / 2
        bh = max(2, (val / max_w) * ch)
        y = pt + ch - bh
        elems.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{CYAN}"/>'
            f'<text x="{cx:.1f}" y="{y - 4:.1f}" text-anchor="middle" font-size="7.5" fill="{COBALT_DARK}" font-weight="700">{_fmt_int(val)} kg</text>'
            f'<text x="{cx:.1f}" y="{pt + ch + 11}" text-anchor="middle" font-size="7.5" fill="{MUTED}">{html.escape(dt)}</text>'
        )
    elems.append(f'<line x1="{pl}" y1="{pt + ch}" x2="{w_svg - pr}" y2="{pt + ch}" stroke="{MUTED}" stroke-width="0.9"/>')
    elems.append(f'<text x="{pl + cw / 2}" y="{h_svg - 3}" text-anchor="middle" font-size="8" fill="{MUTED}">Data de Entrega (kg)</text>')
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_svg} {h_svg}" width="100%" style="display:block;">{"".join(elems)}</svg>'
    types_summary = sorted(by_type.items(), key=lambda x: -x[1])
    return svg, types_summary


def _svg_doa_chart(weights):
    if not weights:
        return ""
    doas = [int(w.get("doa") or 0) for w in weights]
    if max(doas) == 0:
        return '<p class="muted-box">DOA zerado em todas as cargas registradas.</p>'
    max_d = max(doas)
    w_svg, h_svg = 560, 105
    pl, pr, pt, pb = 38, 16, 14, 24
    cw = w_svg - pl - pr
    ch = h_svg - pt - pb
    slot = cw / max(1, len(weights))
    bw = min(30, max(7, slot * 0.6))
    elems = []
    for i, w in enumerate(weights):
        d = int(w.get("doa") or 0)
        cx = pl + i * slot + slot / 2
        bh = max(1, (d / max_d) * ch) if d > 0 else 0
        y = pt + ch - bh
        color = ALERT_RED if d >= max(10, max_d * 0.75) else GOLD
        nf = str(w.get("fiscal_note") or "").strip().lstrip("0") or f"#{i + 1}"
        if bh:
            elems.append(f'<rect x="{cx - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>')
        elems.append(f'<text x="{cx:.1f}" y="{y - 3:.1f}" text-anchor="middle" font-size="7" fill="{TEXT}">{d}</text>')
        elems.append(f'<text x="{cx:.1f}" y="{pt + ch + 11}" text-anchor="middle" font-size="6.8" fill="{MUTED}">{html.escape(nf[:8])}</text>')
    elems.append(f'<line x1="{pl}" y1="{pt + ch}" x2="{w_svg - pr}" y2="{pt + ch}" stroke="{MUTED}" stroke-width="0.8"/>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_svg} {h_svg}" width="100%" style="display:block;">{"".join(elems)}</svg>'


def _table_html(headers, rows):
    if not rows:
        return '<p class="muted-box">Sem registros nesta rota.</p>'
    ths = "".join(f"<th>{html.escape(lbl)}</th>" for _, lbl in headers)
    trs = []
    for r in rows:
        tds = []
        for k, _ in headers:
            v = r.get(k)
            txt = "—" if (v is None or str(v).strip() == "") else str(v).strip()
            tds.append(f"<td>{html.escape(txt)}</td>")
        trs.append("<tr>" + "".join(tds) + "</tr>")
    return f'<table><thead><tr>{ths}</tr></thead><tbody>{"".join(trs)}</tbody></table>'


def _build_alerts(dossier):
    b = dossier["batch"]
    k = dossier["kpis"]
    r = dossier["routes"]
    alerts = []
    if b.get("is_spot_ext"):
        alerts.append(("EXT", "Lote classificado como frango spot (EXT)."))
    if not b.get("in_batch_route"):
        alerts.append(("BATCH", "Lote não possui evento prévio na rota /batch (auto-criado a partir de rotas operacionais)."))
    if k.get("vaccination_sentinel_1899", 0) > 0:
        alerts.append(("VAC", f"{k['vaccination_sentinel_1899']} registro(s) de vacinação com data sentinela 'Nov 30 1899'."))
    gross_zero = sum(1 for w in r.get("live_chicken_weights", []) if float(w.get("farm_gross_weight") or 0) == 0.0)
    if gross_zero > 0:
        alerts.append(("PESO", f"farmGrossWeight = 0.0 em {gross_zero}/{len(r.get('live_chicken_weights', []))} pesagem(ns)."))
    blank_nf = sum(1 for w in r.get("live_chicken_weights", []) if not str(w.get("fiscal_note") or "").strip())
    if blank_nf > 0:
        alerts.append(("NF", f"fiscalNote em branco em {blank_nf} registro(s) de pesagem."))
    blank_gta = sum(1 for s in r.get("scheduled_slaughters", []) if not str(s.get("gta_number") or "").strip())
    if blank_gta > 0:
        alerts.append(("GTA", f"gtaNumber em branco em {blank_gta} agendamento(s) de abate."))
    return alerts


def _svg_health_gauge(health):
    score = max(0, min(100, int(health.get("score", 0))))
    color = health.get("color", COBALT)
    label = health.get("label", "")
    r = 32
    circ = 2 * math.pi * r
    dash = (score / 100.0) * circ
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 92 92" width="76" height="76" style="display:block;flex-shrink:0;">'
        f'<circle cx="46" cy="46" r="{r}" fill="none" stroke="#E2E8F0" stroke-width="9"/>'
        f'<circle cx="46" cy="46" r="{r}" fill="none" stroke="{color}" stroke-width="9" stroke-linecap="round" '
        f'stroke-dasharray="{dash:.1f} {circ:.1f}" transform="rotate(-90 46 46)"/>'
        f'<text x="46" y="45" text-anchor="middle" font-size="16" font-weight="800" fill="{COBALT_DARK}">{score}</text>'
        f'<text x="46" y="57" text-anchor="middle" font-size="6.8" font-weight="700" fill="{color}">{html.escape(label)}</text>'
        f'</svg>'
    )


def build_dossier_html(dossier):
    esc = html.escape
    b = dossier["batch"]
    k = dossier["kpis"]
    r = dossier["routes"]
    health = dossier.get("health") or {"score": 0, "label": "—", "color": MUTED, "completeness": 0, "integrity": 0, "lifecycle": ""}
    health_svg = _svg_health_gauge(health)
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    logo_uri = _load_logo_data_uri()
    logo_html = (
        f'<div class="logo-box"><img src="{logo_uri}" alt="C.Vale" /></div>'
        if logo_uri
        else '<div class="logo-box logo-fallback">C.VALE</div>'
    )

    flow_svg = _svg_flow_chart(k)
    weight_svg, w_stats = _svg_avg_weight_chart(
        r.get("live_chicken_weights", []),
        r.get("scheduled_slaughters", []),
        float(k.get("weight_avg_kg") or 0),
    )
    food_svg, food_types = _svg_food_chart(r.get("food_deliveries", []))
    doa_svg = _svg_doa_chart(r.get("live_chicken_weights", []))

    doa_pct = (k["weight_doa"] * 100.0 / k["weight_heads"]) if k.get("weight_heads", 0) > 0 else 0.0
    ca_est = (k["food_delivered_kg"] / k["weight_net_kg"]) if (k.get("food_delivered_kg", 0) > 0 and k.get("weight_net_kg", 0) > 0) else 0.0

    weight_stats_html = ""
    if w_stats:
        diff_txt = "—"
        if w_stats["diff_proj"] is not None:
            sign = "+" if w_stats["diff_proj"] >= 0 else ""
            diff_txt = f"{sign}{_fmt_num(w_stats['diff_proj'], 3)} kg"
        weight_stats_html = f"""
        <div class="stat-strip">
          <div><span>Mínimo</span><strong>{_fmt_num(w_stats['min'], 3)} kg</strong></div>
          <div><span>Máximo</span><strong>{_fmt_num(w_stats['max'], 3)} kg</strong></div>
          <div><span>Amplitude</span><strong>{_fmt_num(w_stats['amp'], 3)} kg</strong></div>
          <div><span>Desvio-padrão</span><strong>{_fmt_num(w_stats['std'], 3)} kg</strong></div>
          <div><span>Média Ponderada</span><strong style="color:{GOLD};">{_fmt_num(w_stats['weighted'], 3)} kg</strong></div>
          <div><span>Real x Projetado</span><strong>{diff_txt}</strong></div>
        </div>"""

    food_types_html = ""
    if food_types:
        pills = " ".join(
            f'<span class="type-pill"><strong>{esc(t)}</strong>: {_fmt_int(w)} kg</span>'
            for t, w in food_types
        )
        food_types_html = f'<div style="margin-top:6px;">{pills}</div>'

    alerts = _build_alerts(dossier)
    alerts_html = (
        "".join(f'<li><span class="alert-tag">{esc(tag)}</span> {esc(msg)}</li>' for tag, msg in alerts)
        if alerts
        else '<li class="ok-li">Nenhuma anomalia detectada neste lote.</li>'
    )

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<title>Dossiê do Lote {esc(b['display_key'])} · C.Vale</title>
<style>
  @page {{ size: A4; margin: 12mm 11mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: {TEXT};
    background: #ffffff;
    font-size: 9pt;
    line-height: 1.38;
    margin: 0;
  }}
  .header {{
    background: linear-gradient(135deg, {COBALT_DARK} 0%, {COBALT} 58%, {CYAN} 100%);
    border-bottom: 4px solid {GOLD};
    color: #ffffff;
    padding: 14px 18px;
    border-radius: 9px;
    display: flex;
    align-items: center;
    gap: 14px;
    margin-bottom: 12px;
  }}
  .logo-box {{
    background: #ffffff;
    border-radius: 8px;
    padding: 5px;
    width: 56px;
    height: 56px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}
  .logo-box img {{ width: 46px; height: 46px; object-fit: contain; }}
  .logo-fallback {{ color: {COBALT}; font-weight: 900; font-size: 10pt; }}
  .header h1 {{ margin: 0 0 3px; font-size: 16pt; letter-spacing: -0.2px; }}
  .header .sub {{ font-size: 8.5pt; color: #E0F4FD; }}
  .header .meta-right {{ margin-left: auto; text-align: right; font-size: 8pt; color: #E0F4FD; }}
  .gold-pill {{
    display: inline-block;
    background: {GOLD};
    color: #ffffff;
    font-size: 7.2pt;
    font-weight: 800;
    padding: 2px 7px;
    border-radius: 999px;
    margin-left: 4px;
  }}
  .kpis {{
    display: table;
    width: 100%;
    border-spacing: 6px 0;
    margin: 0 -6px 12px -6px;
  }}
  .kpi {{
    display: table-cell;
    background: {BG_ICE};
    border: 1px solid {BORDER};
    border-top: 3px solid {GOLD};
    border-radius: 7px;
    padding: 8px 9px;
    text-align: left;
  }}
  .kpi .k {{ font-size: 6.8pt; text-transform: uppercase; color: {MUTED}; font-weight: 700; }}
  .kpi .v {{ font-size: 13pt; font-weight: 800; color: {COBALT_DARK}; margin: 2px 0; }}
  .kpi .d {{ font-size: 7.2pt; color: {MUTED}; }}
  h2 {{
    font-size: 9.8pt;
    color: {COBALT};
    border-bottom: 2px solid {CYAN};
    padding-bottom: 3px;
    margin: 12px 0 6px;
    text-transform: uppercase;
    letter-spacing: 0.4px;
  }}
  .chart-card {{
    background: {BG_ICE};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 9px 11px;
    margin-bottom: 10px;
    page-break-inside: avoid;
  }}
  .legend {{ font-size: 7.4pt; color: {MUTED}; margin-top: 4px; }}
  .ln {{ display: inline-block; width: 14px; height: 2px; vertical-align: middle; margin-right: 4px; }}
  .stat-strip {{
    display: table;
    width: 100%;
    border-spacing: 5px 0;
    margin: 8px -5px 0;
  }}
  .stat-strip > div {{
    display: table-cell;
    background: #ffffff;
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 5px 7px;
    font-size: 7.5pt;
  }}
  .stat-strip span {{ display: block; color: {MUTED}; font-size: 6.8pt; text-transform: uppercase; }}
  .type-pill {{
    display: inline-block;
    background: #ffffff;
    border: 1px solid {CYAN};
    color: {COBALT_DARK};
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 7.4pt;
    margin-right: 5px;
  }}
  ul.alerts {{ margin: 4px 0 0; padding-left: 0; list-style: none; }}
  ul.alerts li {{
    background: {GOLD_SOFT};
    border-left: 3px solid {GOLD};
    padding: 5px 8px;
    margin-bottom: 4px;
    border-radius: 4px;
    font-size: 7.8pt;
  }}
  ul.alerts li.ok-li {{ background: #ECFDF5; border-left-color: #059669; color: #065F46; }}
  .alert-tag {{
    display: inline-block;
    background: {COBALT};
    color: #fff;
    font-size: 6.8pt;
    font-weight: 800;
    padding: 1px 5px;
    border-radius: 3px;
    margin-right: 5px;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 7.3pt; margin-bottom: 6px; }}
  th {{
    background: {COBALT};
    color: #ffffff;
    text-align: left;
    padding: 4.5px 5px;
    font-size: 6.8pt;
    text-transform: uppercase;
  }}
  td {{ padding: 3.8px 5px; border-bottom: 1px solid {BORDER}; }}
  tbody tr:nth-child(even) {{ background: {BG_ICE}; }}
  .muted-box {{ color: {MUTED}; font-size: 7.8pt; font-style: italic; margin: 4px 0; }}
  .footer {{
    margin-top: 12px;
    padding-top: 6px;
    border-top: 2px solid {GOLD};
    font-size: 7.2pt;
    color: {MUTED};
    text-align: center;
  }}
</style>
</head>
<body>
  <div class="header">
    {logo_html}
    <div>
      <h1>Dossiê 360° do Lote · {esc(b['display_key'])} {('<span class="gold-pill">EXT SPOT</span>' if b.get('is_spot_ext') else '')}</h1>
      <div class="sub">Estrutura: <strong>{esc(b['estrutura'])}</strong> · Lote: <strong>{esc(b['lote'])}</strong> · Núcleo: <strong>{esc(b['nucleo'] or '—')}</strong></div>
      <div class="sub">Variantes unificadas: <strong>{esc(', '.join(b.get('variants', [])))}</strong></div>
    </div>
    <div class="meta-right">
      <div>C.Vale · AgroCenter</div>
      <div>Integração MTech</div>
      <div>Gerado em {now_str}</div>
    </div>
  </div>

  <div class="chart-card" style="display:flex;align-items:center;gap:14px;margin-bottom:10px;">
    {health_svg}
    <div style="flex:1;">
      <div style="font-weight:800;color:{COBALT_DARK};font-size:10pt;">Score de Saúde dos Dados do Lote: {health['score']}/100 ({esc(health['label'])})</div>
      <div style="font-size:7.8pt;color:{MUTED};margin-top:2px;">
        Estágio do ciclo: <strong>{esc(health.get('lifecycle') or '—')}</strong> ·
        Preenchimento real dos campos: <strong>{_fmt_num((dossier.get('field_fill') or {}).get('pct', 0), 1)}% ({(dossier.get('field_fill') or {}).get('filled', 0)}/{(dossier.get('field_fill') or {}).get('total', 0)})</strong> ·
        Cadastro <code>/batch</code>: <strong>{'Recebido' if b.get('in_batch_route') else 'Ausente na janela'}</strong>
      </div>
      <div style="margin-top:6px;background:#E6EEF7;border-radius:4px;height:7px;overflow:hidden;display:flex;">
        <div style="width:{health.get('completeness', 0)}%;background:{COBALT};"></div>
        <div style="width:{health.get('integrity', 0)}%;background:{CYAN};"></div>
      </div>
      <div class="legend" style="margin-top:3px;">
        <span class="ln" style="background:{COBALT};height:7px;width:7px;border-radius:2px;"></span>Completude (cadastro + rotas) &nbsp;&nbsp;
        <span class="ln" style="background:{CYAN};height:7px;width:7px;border-radius:2px;"></span>Integridade (sem anomalias)
      </div>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi"><div class="k">Aves Previstas</div><div class="v">{_fmt_int(k['forecast_heads'])}</div><div class="d">{k['forecast_count']} reg.</div></div>
    <div class="kpi"><div class="k">Aves Alojadas</div><div class="v">{_fmt_int(k['accommodation_heads'])}</div><div class="d">mort: {_fmt_int(k['accommodation_mortality'])}</div></div>
    <div class="kpi"><div class="k">Ração Entregue</div><div class="v">{_fmt_int(k['food_delivered_kg'])} kg</div><div class="d">{k['food_deliveries_count']} entrega(s)</div></div>
    <div class="kpi"><div class="k">Abate Agendado</div><div class="v">{_fmt_int(k['slaughter_heads'])}</div><div class="d">{k['slaughter_count']} reg.</div></div>
    <div class="kpi"><div class="k">Peso Vivo Líq.</div><div class="v">{_fmt_int(k['weight_net_kg'])} kg</div><div class="d">{_fmt_int(k['weight_heads'])} aves</div></div>
    <div class="kpi"><div class="k">Peso Médio Pond.</div><div class="v" style="color:{GOLD};">{_fmt_num(k['weight_avg_kg'], 3)} kg</div><div class="d">DOA: {_fmt_int(k['weight_doa'])} ({_fmt_num(doa_pct, 2)}%)</div></div>
  </div>

  <h2>1. Fluxo de Aves do Lote (Previsto × Real)</h2>
  <div class="chart-card">
    {flow_svg}
    {f'<div class="legend">Relação Ração / Peso Vivo registrado (CA parcial): <strong>{_fmt_num(ca_est, 3)}</strong> (uso indicativo caso todas as entregas de ração e pesagens estejam nesta janela).</div>' if ca_est > 0 else ''}
  </div>

  <h2>2. Análise de Peso Médio por Entrega / Carga</h2>
  <div class="chart-card">
    {weight_svg}
    <div class="legend">
      <span class="ln" style="background:{COBALT};height:8px;width:8px;border-radius:2px;"></span>Peso médio da entrega &nbsp;&nbsp;
      <span class="ln" style="border-top:2px dashed {GOLD};"></span>Média ponderada do lote ({_fmt_num(k['weight_avg_kg'], 3)} kg) &nbsp;&nbsp;
      <span class="ln" style="border-top:2px dashed {CYAN};"></span>Peso médio projetado (agendamento de abate)
    </div>
    {weight_stats_html}
  </div>

  <h2>3. Entregas de Ração por Data e Tipo</h2>
  <div class="chart-card">
    {food_svg}
    {food_types_html}
  </div>

  {f'<h2>4. DOA por Carga (Mortalidade no Transporte)</h2><div class="chart-card">{doa_svg}</div>' if doa_svg else ''}

  <h2>5. Alertas e Qualidade de Dados do Lote</h2>
  <ul class="alerts">{alerts_html}</ul>

  <h2>6. Detalhamento por Rota</h2>
  <h3 style="color:{COBALT};font-size:8.4pt;margin:6px 0 3px;">Previsão de Alojamento (/forecastaccommodation)</h3>
  {_table_html([("complex_entity_no", "Chave"), ("date_moved_in", "Data Prev."), ("time_moved_in_fmt", "Hora"), ("head_placed", "Aves Prev.")], r.get("forecast_accommodations", []))}

  <h3 style="color:{COBALT};font-size:8.4pt;margin:6px 0 3px;">Alojamento Real (/accommodationdata)</h3>
  {_table_html([("complex_entity_no", "Chave"), ("trans_date", "Data"), ("hatchery", "Incubatório"), ("breed_name", "Linhagem"), ("head_placed", "Aves"), ("mortality", "Mort."), ("chick_weight_g_fmt", "Peso Pint."), ("age", "Idade Matriz (sem.)")], r.get("accommodation_data", []))}

  <h3 style="color:{COBALT};font-size:8.4pt;margin:6px 0 3px;">Entregas de Ração (/fooddelivery)</h3>
  {_table_html([("complex_entity_no", "Chave"), ("delivery_date", "Data"), ("feed_type_no", "Tipo"), ("feed_type_name", "Descrição"), ("delivered_weight", "Peso (kg)"), ("vehicle_no", "Placa")], r.get("food_deliveries", []))}

  <h3 style="color:{COBALT};font-size:8.4pt;margin:6px 0 3px;">Vacinação / Medicação (/vaccinationmedication)</h3>
  {_table_html([("complex_entity_no", "Chave"), ("product_type", "Tipo"), ("product_sku", "Produto"), ("quantity", "Qtd"), ("lot_no", "Lote"), ("withdrawal_days", "Carência"), ("treatment_date_range_fmt", "Período")], r.get("vaccination_medications", []))}

  <h3 style="color:{COBALT};font-size:8.4pt;margin:6px 0 3px;">Agendamentos de Abate (/scheduledslaughter)</h3>
  {_table_html([("complex_entity_no", "Chave"), ("date_sold", "Abate"), ("start_date_catch", "Apanha"), ("gta_number", "GTA"), ("gta_series", "Série"), ("head_count", "Aves"), ("projected_average_weight_fmt", "Peso Proj. (kg)")], r.get("scheduled_slaughters", []))}

  <h3 style="color:{COBALT};font-size:8.4pt;margin:6px 0 3px;">Pesagens de Frango Vivo (/livechickenweight)</h3>
  {_table_html([("complex_entity_no", "Chave"), ("fiscal_note", "NF"), ("drive_to_farm_vehicle_no", "Placa"), ("farm_head_count", "Aves"), ("doa", "DOA"), ("farm_gross_weight", "Bruto"), ("farm_net_weight", "Líq. (kg)"), ("farm_average_weight_fmt", "Médio (kg)")], r.get("live_chicken_weights", []))}

  <div class="footer">C.Vale · Cooperativa Agroindustrial · Dossiê do Lote {esc(b['display_key'])} · Gerado automaticamente em {now_str}</div>
</body>
</html>"""


def export_dossier_pdf(dossier):
    os.makedirs(EXPORT_DIR, exist_ok=True)
    display_key = dossier["batch"]["display_key"]
    safe_key = re.sub(r"[^A-Za-z0-9_\-]+", "_", display_key).strip("_") or "lote"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(EXPORT_DIR, f"dossie_lote_{safe_key}_{ts}.pdf")
    html_str = build_dossier_html(dossier)

    try:
        import weasyprint
        weasyprint.HTML(string=html_str).write_pdf(out_path)
    except Exception as exc:
        return {"ok": False, "err": f"Falha ao gerar PDF (verifique weasyprint no .venv): {exc}"}

    sz = os.path.getsize(out_path)
    return {
        "ok": True,
        "path": out_path,
        "filename": os.path.basename(out_path),
        "size_fmt": _human_bytes(sz),
        "message": f"PDF do dossiê {display_key} gerado ({_human_bytes(sz)})",
    }
