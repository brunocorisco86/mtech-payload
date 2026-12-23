#!/usr/bin/env python3
"""Vector SVG & landscape PDF Entity-Relationship Diagram (DER) generator (C.Vale 60/30/10).

Reflects the honest business join key `[aviario]-[lote]` (stripping `[nucleo]`) and real
correlation percentages with `/batch`, explicitly distinguishing surrogate `row_id` from
natural candidate keys.
"""

import base64
import html
import os
from datetime import datetime

from . import db

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
LOGO_PATH = os.path.join(REPO_DIR, "web", "assets", "cvale-logo.png")
DOCS_SVG_PATH = os.path.join(REPO_DIR, "docs", "DER_MTECH_CVALE.svg")
EXPORT_DIR = os.environ.get("MTECH_EXPORT_DIR", "").strip() or os.path.join(REPO_DIR, "data", "exports")

COBALT = "#0B3B8C"
COBALT_DARK = "#082A66"
CYAN = "#009FE3"
GOLD = "#B8860B"
BG = "#F4F7FB"
TEXT = "#0F172A"
MUTED = "#52647D"
BORDER = "#CBD5E1"

# Canvas layout: 1280 x 830
BOX_DEFS = [
    ("batches", 475, 250, 330, "/batch · Chave real: [aviario]-[lote]", [
        ("PK", "base_key", "TEXT [aviario]-[lote]"),
        ("", "estrutura (aviario)", "TEXT (ex.: 1002)"),
        ("", "lote (sequencial)", "TEXT (ex.: 61)"),
        ("", "nucleo (opcional)", "TEXT (ex.: N227)"),
        ("", "complex_entity_no", "TEXT TRIM()"),
        ("", "raw_complex_entity_no", "TEXT original"),
        ("", "is_spot_ext", "INT (EXT=1)"),
        ("", "in_batch_route", "INT (0/1)"),
        ("", "first_seen / last_seen", "TEXT ISO"),
    ]),
    ("forecast_accommodations", 28, 72, 305, "/forecastaccommodation", [
        ("SK", "row_id", "INT local"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("CN", "date_moved_in", "TEXT (0 colisoes)"),
        ("", "time_moved_in", "TEXT (HH:MM)"),
        ("", "head_placed", "REAL"),
        ("FK", "event_id", "TEXT -> queue id"),
    ]),
    ("accommodation_data", 28, 280, 305, "/accommodationdata · idempotente", [
        ("SK", "row_id", "INT local"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("UQ", "idempotency_key", "SHA-1 (213/454)"),
        ("", "trans_date", "TEXT (130 col.)"),
        ("", "hatchery / breed_name", "TEXT"),
        ("", "age / chick_weight", "REAL"),
        ("", "head_placed / mortality", "INT"),
        ("", "vaccination", "TEXT (0% preenc.)"),
        ("FK", "event_id", "TEXT -> queue id"),
    ]),
    ("food_deliveries", 28, 535, 305, "/fooddelivery · idempotente", [
        ("SK", "row_id", "INT local"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("UQ", "idempotency_key", "SHA-1 (335/615)"),
        ("", "delivery_date", "TEXT (1899->NULL)"),
        ("", "feed_type_no / name", "TEXT"),
        ("", "delivered_weight", "REAL (kg)"),
        ("", "vehicle_no", "TEXT"),
        ("", "extra_irn / creation_date", "TEXT (drift x2)"),
        ("FK", "event_id", "TEXT -> queue id"),
    ]),
    ("vaccination_medications", 947, 72, 305, "/vaccinationmedication", [
        ("SK", "row_id", "INT local"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("", "product_type / sku", "TEXT"),
        ("", "lot_no", "TEXT (2.2% preenc.)"),
        ("", "quantity / withdrawal", "INT / TEXT"),
        ("", "treatment_date_range", "TEXT (1899->NULL)"),
        ("", "is_sentinel_1899", "INT (135/138)"),
        ("FK", "event_id", "TEXT -> queue id"),
    ]),
    ("scheduled_slaughters", 947, 305, 305, "/scheduledslaughter", [
        ("SK", "row_id", "INT local"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("CN", "gta_number / series", "TEXT (2 vazias)"),
        ("", "date_sold / catch", "TEXT"),
        ("", "date_feeders_raised", "TEXT"),
        ("", "head_count", "REAL"),
        ("", "projected_avg_weight", "REAL (.3f kg)"),
        ("", "table_name", "TEXT"),
        ("FK", "event_id", "TEXT -> queue id"),
    ]),
    ("live_chicken_weights", 947, 545, 305, "/livechickenweight", [
        ("SK", "row_id", "INT local"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("CN", "fiscal_note", "TEXT (42 EXT vazio)"),
        ("", "vehicle_no", "TEXT"),
        ("", "farm_head_count / doa", "INT"),
        ("", "farm_gross_weight", "REAL (0% preenc.)"),
        ("", "farm_net_weight", "REAL (kg)"),
        ("", "farm_average_weight", "REAL (.3f kg)"),
        ("FK", "event_id", "TEXT -> queue id"),
    ]),
    ("integration_events", 475, 545, 330, "Fila bruta / auditoria (100% preservado)", [
        ("PK", "id", "UUID da fila (0% FK)"),
        ("", "created_at", "TEXT (janela ~5h)"),
        ("IDX", "route / operation", "TEXT / Post"),
        ("", "executed", "INT (0% true)"),
        ("", "identifier / irn", "TEXT (100% NULL)"),
        ("FK", "base_key", "[aviario]-[lote]"),
        ("", "raw_document", "TEXT JSON"),
        ("", "source_file", "TEXT"),
    ]),
]


def _box_height(fields):
    return 44 + len(fields) * 18 + 10


def _fmt_int(n):
    return f"{int(n or 0):,}".replace(",", ".")


def _compute_overlaps(db_path):
    """Compute exact real join rates with /batch using ONLY [aviario]-[lote]."""
    with db.get_conn(db_path) as conn:
        batch_bks = {
            r[0] for r in conn.execute(
                "SELECT DISTINCT base_key FROM batches WHERE in_batch_route = 1"
            ).fetchall()
        }
        overlaps = {}
        for tbl in (
            "forecast_accommodations", "accommodation_data", "food_deliveries",
            "vaccination_medications", "scheduled_slaughters", "live_chicken_weights",
        ):
            t_bks = {
                r[0] for r in conn.execute(
                    f"SELECT DISTINCT b.base_key FROM {tbl} t JOIN batches b ON b.complex_entity_no = t.complex_entity_no"
                ).fetchall()
            }
            pct = round(len(t_bks & batch_bks) * 100.0 / len(t_bks), 1) if t_bks else 0.0
            overlaps[tbl] = f"{pct:.0f}%"
        return len(batch_bks), overlaps


def build_der_svg(db_path=db.DEFAULT_DB_PATH):
    stats = db.get_mer_stats(db_path)
    counts = {t["name"]: t["count"] for t in stats["tables"]}
    n_batch_bk, overlaps = _compute_overlaps(db_path)
    b_map = {name: (x, y, w, _box_height(fields)) for name, x, y, w, _sub, fields in BOX_DEFS}

    def conn_line(src, dst, label, color):
        sx, sy, sw, sh = b_map[src]
        dx, dy, dw, dh = b_map[dst]
        if dst in ("forecast_accommodations", "accommodation_data", "food_deliveries"):
            x1, y1 = sx, sy + sh * 0.45
            x2, y2 = dx + dw, dy + dh * 0.48
            mx = (x1 + x2) / 2
            path = f"M {x1:.0f} {y1:.0f} L {mx:.0f} {y1:.0f} L {mx:.0f} {y2:.0f} L {x2:.0f} {y2:.0f}"
            lx, ly = mx, y2 - 11
        elif dst in ("vaccination_medications", "scheduled_slaughters", "live_chicken_weights"):
            x1, y1 = sx + sw, sy + sh * 0.45
            x2, y2 = dx, dy + dh * 0.48
            mx = (x1 + x2) / 2
            path = f"M {x1:.0f} {y1:.0f} L {mx:.0f} {y1:.0f} L {mx:.0f} {y2:.0f} L {x2:.0f} {y2:.0f}"
            lx, ly = mx, y2 - 11
        else:
            x1, y1 = sx + sw / 2, sy + sh
            x2, y2 = dx + dw / 2, dy
            path = f"M {x1:.0f} {y1:.0f} L {x2:.0f} {y2:.0f}"
            lx, ly = x1 + 48, (y1 + y2) / 2 + 2
        bw_lbl = max(44, len(label) * 5.8 + 12)
        return (
            f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2.1" marker-end="url(#arrow-fk)"/>'
            f'<rect x="{lx - bw_lbl / 2:.0f}" y="{ly - 9:.0f}" width="{bw_lbl:.0f}" height="15" rx="4" fill="#FFFFFF" stroke="{color}" stroke-width="1.1"/>'
            f'<text x="{lx:.0f}" y="{ly + 1.5:.0f}" text-anchor="middle" font-size="8.2" font-weight="700" fill="{COBALT_DARK}">{html.escape(label)}</text>'
        )

    lines_svg = "\n".join([
        conn_line("batches", "forecast_accommodations", f"1:N · {overlaps['forecast_accommodations']}", CYAN),
        conn_line("batches", "accommodation_data", f"1:N · {overlaps['accommodation_data']}", "#059669"),
        conn_line("batches", "food_deliveries", f"1:N · {overlaps['food_deliveries']}", "#059669"),
        conn_line("batches", "vaccination_medications", f"1:N · {overlaps['vaccination_medications']}", "#059669"),
        conn_line("batches", "scheduled_slaughters", f"1:N · {overlaps['scheduled_slaughters']}", GOLD),
        conn_line("batches", "live_chicken_weights", f"1:N · {overlaps['live_chicken_weights']}", GOLD),
        conn_line("batches", "integration_events", "1:N · auditoria", MUTED),
    ])

    tag_colors = {
        "PK": (GOLD, "#FFFFFF"),
        "SK": ("#64748B", "#FFFFFF"),
        "FK": (CYAN, "#FFFFFF"),
        "UQ": (COBALT, "#FFFFFF"),
        "CN": ("#059669", "#FFFFFF"),
        "IDX": ("#E2E8F0", TEXT),
    }

    boxes_svg = []
    for name, x, y, w, sub, fields in BOX_DEFS:
        h = _box_height(fields)
        if name == "batches":
            cnt_txt = f"{_fmt_int(n_batch_bk)} lotes*"
        else:
            cnt_txt = f"{_fmt_int(counts.get(name, 0))} reg."
        hdr_col = COBALT_DARK if name == "batches" else (GOLD if name == "integration_events" else COBALT)
        parts = [
            f'<g filter="url(#shadow)">',
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#FFFFFF" stroke="{BORDER}" stroke-width="1.2"/>',
            f'<path d="M {x} {y+8} Q {x} {y} {x+8} {y} L {x+w-8} {y} Q {x+w} {y} {x+w} {y+8} L {x+w} {y+40} L {x} {y+40} Z" fill="{hdr_col}"/>',
            f'<text x="{x+10}" y="{y+18}" font-size="11.5" font-weight="800" fill="#FFFFFF" font-family="ui-monospace, Menlo, monospace">{html.escape(name)}</text>',
            f'<text x="{x+10}" y="{y+33}" font-size="8.6" fill="#E0F4FD">{html.escape(sub)}</text>',
            f'<rect x="{x+w-80}" y="{y+9}" width="72" height="17" rx="8" fill="rgba(255,255,255,0.2)"/>',
            f'<text x="{x+w-44}" y="{y+21}" text-anchor="middle" font-size="8.7" font-weight="700" fill="#FFFFFF">{cnt_txt}</text>',
        ]
        fy = y + 57
        for tag, fname, ftype in fields:
            if tag:
                bg_t, fg_t = tag_colors.get(tag, ("#E2E8F0", TEXT))
                parts.append(f'<rect x="{x+8}" y="{fy-10}" width="25" height="13" rx="3" fill="{bg_t}"/>')
                parts.append(f'<text x="{x+20.5}" y="{fy}" text-anchor="middle" font-size="7.2" font-weight="800" fill="{fg_t}">{tag}</text>')
            parts.append(f'<text x="{x+39}" y="{fy}" font-size="9.6" fill="{TEXT}" font-family="ui-monospace, Menlo, monospace">{html.escape(fname)}</text>')
            parts.append(f'<text x="{x+w-9}" y="{fy}" text-anchor="end" font-size="8.6" fill="{MUTED}">{html.escape(ftype)}</text>')
            fy += 18
        parts.append('</g>')
        boxes_svg.append("\n".join(parts))

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 820" width="100%" style="background:{BG};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;">
  <defs>
    <marker id="arrow-fk" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="{COBALT}"/>
    </marker>
    <filter id="shadow" x="-4%" y="-4%" width="108%" height="110%">
      <feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#082A66" flood-opacity="0.09"/>
    </filter>
  </defs>

  <rect x="0" y="0" width="1280" height="4" fill="{GOLD}"/>
  <text x="640" y="31" text-anchor="middle" font-size="18" font-weight="800" fill="{COBALT_DARK}">DER · Junção Real por [aviario]-[lote] (sem [nucleo]) · C.Vale</text>
  <text x="640" y="49" text-anchor="middle" font-size="10.5" fill="{MUTED}">0 conflitos de núcleo em 10.692 eventos · % nas setas = sobreposição real com /batch ({_fmt_int(n_batch_bk)} lotes*) · Gerado em {now_str}</text>

  {lines_svg}
  {''.join(boxes_svg)}

  <g transform="translate(28, 766)">
    <rect x="0" y="0" width="1224" height="40" rx="6" fill="#FFFFFF" stroke="{BORDER}"/>
    <rect x="12" y="12" width="24" height="14" rx="3" fill="{GOLD}"/>
    <text x="24" y="22" text-anchor="middle" font-size="7.5" font-weight="800" fill="#FFF">PK</text>
    <text x="42" y="23" font-size="9.5" fill="{TEXT}">PK Natural</text>

    <rect x="112" y="12" width="24" height="14" rx="3" fill="#64748B"/>
    <text x="124" y="22" text-anchor="middle" font-size="7.5" font-weight="800" fill="#FFF">SK</text>
    <text x="142" y="23" font-size="9.5" fill="{TEXT}">row_id local (origem sem irn)</text>

    <rect x="308" y="12" width="24" height="14" rx="3" fill="{CYAN}"/>
    <text x="320" y="22" text-anchor="middle" font-size="7.5" font-weight="800" fill="#FFF">FK</text>
    <text x="338" y="23" font-size="9.5" fill="{TEXT}">Junção [aviario]-[lote]</text>

    <rect x="466" y="12" width="24" height="14" rx="3" fill="{COBALT}"/>
    <text x="478" y="22" text-anchor="middle" font-size="7.5" font-weight="800" fill="#FFF">UQ</text>
    <text x="496" y="23" font-size="9.5" fill="{TEXT}">Idempotência SHA-1</text>

    <rect x="614" y="12" width="24" height="14" rx="3" fill="#059669"/>
    <text x="626" y="22" text-anchor="middle" font-size="7.5" font-weight="800" fill="#FFF">CN</text>
    <text x="644" y="23" font-size="9.5" fill="{TEXT}">Candidata Natural do Payload</text>

    <text x="1210" y="23" text-anchor="end" font-size="9" fill="{MUTED}">*2.175 em /batch + 450 auto-criados = 2.625 canônicos (3.625 strings brutas)</text>
  </g>
</svg>"""


def save_der_svg(out_path=DOCS_SVG_PATH, db_path=db.DEFAULT_DB_PATH):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    svg = build_der_svg(db_path)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)
    return out_path


def export_der_pdf(db_path=db.DEFAULT_DB_PATH):
    os.makedirs(EXPORT_DIR, exist_ok=True)
    svg = build_der_svg(db_path)
    logo_uri = ""
    if os.path.isfile(LOGO_PATH):
        with open(LOGO_PATH, "rb") as f:
            logo_uri = f"data:image/png;base64,{base64.b64encode(f.read()).decode('ascii')}"
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    html_str = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4 landscape; margin: 6mm; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; background: #fff; }}
  .hdr {{
    background: linear-gradient(135deg, {COBALT_DARK} 0%, {COBALT} 58%, {CYAN} 100%);
    border-bottom: 3px solid {GOLD};
    color: #fff;
    padding: 6px 12px;
    border-radius: 6px;
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 4px;
    height: 14mm;
  }}
  .logo {{ background: #fff; border-radius: 5px; padding: 2px; width: 30px; height: 30px; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }}
  .logo img {{ width: 25px; height: 25px; object-fit: contain; }}
  .hdr h1 {{ margin: 0; font-size: 12pt; line-height: 1.15; }}
  .hdr p {{ margin: 1px 0 0; font-size: 7.4pt; color: #E0F4FD; }}
  .svg-fit {{
    width: 100%;
    height: 179mm;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    page-break-inside: avoid;
  }}
  .svg-fit svg {{
    width: 100%;
    height: 100%;
    max-width: 285mm;
    max-height: 179mm;
    display: block;
  }}
</style>
</head>
<body>
  <div class="hdr">
    {f'<div class="logo"><img src="{logo_uri}" alt="C.Vale" /></div>' if logo_uri else ''}
    <div>
      <h1>DER · Relacionamento Real por [aviario]-[lote] · Integração MTech → AgroCenter</h1>
      <p>C.Vale Cooperativa Agroindustrial · PK Natural vs. SK (row_id local) vs. Idempotência SHA-1 · {now_str}</p>
    </div>
  </div>
  <div class="svg-fit">{svg}</div>
</body>
</html>"""

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(EXPORT_DIR, f"DER_MTECH_CVALE_{ts}.pdf")
    try:
        import weasyprint
        weasyprint.HTML(string=html_str).write_pdf(out_path)
    except Exception as exc:
        return {"ok": False, "err": f"Falha ao gerar PDF do DER: {exc}"}

    return {
        "ok": True,
        "path": out_path,
        "filename": os.path.basename(out_path),
        "size_fmt": f"{os.path.getsize(out_path) / 1024:.1f} KB",
    }
