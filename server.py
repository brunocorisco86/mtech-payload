#!/usr/bin/env python3
"""Zero-dependency local web server for MTech Payload Inspector.

Usage:
    python3 server.py [--host 127.0.0.1] [--port 8765] [--open]
"""

import argparse
import io
import json
import mimetypes
import os
import sys
import threading
import urllib.parse
import webbrowser
from contextlib import redirect_stdout
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT_DIR, "web")
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mtech_payload import cli, data_catalog, db, der_export, dossier_pdf, report_zip  # noqa: E402


def _capture_json(fn, args):
    buf = io.StringIO()
    with redirect_stdout(buf):
        fn(args)
    raw = buf.getvalue().strip()
    if not raw:
        return {"ok": False, "err": "Resposta vazia do backend."}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        return {"ok": False, "err": f"JSON inválido do backend: {exc}", "raw": raw[:300]}


def _safe_export_path(filename):
    if not filename:
        return None
    base = os.path.basename(filename)
    export_real = os.path.realpath(cli.EXPORT_DIR)
    target = os.path.realpath(os.path.join(export_real, base))
    if not target.startswith(export_real + os.sep) or not os.path.isfile(target):
        return None
    return target


def _list_exports():
    cli.ensure_dirs()
    items = []
    try:
        entries = list(os.scandir(cli.EXPORT_DIR))
    except OSError:
        return items
    for e in entries:
        if not e.is_file():
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        items.append({
            "name": e.name,
            "size": st.st_size,
            "size_fmt": cli.human_bytes(st.st_size),
            "mtime": int(st.st_mtime),
            "mtime_fmt": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M:%S"),
            "download_url": f"/api/download?file={urllib.parse.quote(e.name)}",
        })
    items.sort(key=lambda x: -x["mtime"])
    return items


class MTechHandler(BaseHTTPRequestHandler):
    server_version = "MTechPayloadInspector/1.0"

    def log_message(self, format, *args):  # noqa: A002
        # Keep console output concise and clean
        sys.stderr.write(f"[{self.log_date_time_string()}] {format % args}\n")

    def _send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, as_attachment=False):
        ctype, _ = mimetypes.guess_type(path)
        ctype = ctype or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        st = os.stat(path)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(st.st_size))
        if as_attachment:
            fname = os.path.basename(path).replace('"', "_")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            return json.loads(body.decode("utf-8")), None
        except Exception:
            return None, "JSON inválido no corpo da requisição."

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        def q(key, default=""):
            vals = qs.get(key)
            return vals[0] if vals else default

        if route in ("/", "/index.html"):
            index_path = os.path.join(WEB_DIR, "index.html")
            if not os.path.isfile(index_path):
                self._send_json({"ok": False, "err": "web/index.html não encontrado."}, HTTPStatus.NOT_FOUND)
                return
            self._send_file(index_path)
            return

        if route.startswith("/assets/"):
            rel = os.path.basename(route[len("/assets/"):])
            asset_real = os.path.realpath(os.path.join(WEB_DIR, "assets", rel))
            assets_dir_real = os.path.realpath(os.path.join(WEB_DIR, "assets"))
            if not asset_real.startswith(assets_dir_real + os.sep) or not os.path.isfile(asset_real):
                self._send_json({"ok": False, "err": "Asset não encontrado."}, HTTPStatus.NOT_FOUND)
                return
            self._send_file(asset_real)
            return

        if route == "/api/files":
            files = cli.discover_files()
            self._send_json({
                "ok": True,
                "files": files,
                "export_dir": cli.EXPORT_DIR,
                "data_raw_dir": cli.DATA_RAW_DIR,
            })
            return

        if route == "/api/exports":
            self._send_json({
                "ok": True,
                "export_dir": cli.EXPORT_DIR,
                "exports": _list_exports(),
            })
            return

        if route == "/api/db/mer":
            self._send_json(db.get_mer_stats())
            return

        if route == "/api/db/completeness":
            self._send_json(db.compute_dataset_completeness())
            return

        if route == "/api/catalog":
            self._send_json(data_catalog.build_live_catalog())
            return

        if route == "/api/catalog/markdown":
            md_path = data_catalog.save_integration_handbook_md()
            self._send_file(md_path, as_attachment=True)
            return

        if route == "/api/catalog/pdf":
            res = data_catalog.export_handbook_pdf()
            if not res.get("ok"):
                self._send_json(res, HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self._send_file(res["path"], as_attachment=True)
            return

        if route == "/api/db/der.svg":
            svg_bytes = der_export.build_der_svg().encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(svg_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(svg_bytes)
            return

        if route == "/api/db/der.pdf":
            res = der_export.export_der_pdf()
            if not res.get("ok"):
                self._send_json(res, HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self._send_file(res["path"], as_attachment=True)
            return

        if route == "/api/batches/canonical":
            exclude_batch_ext = q("exclude_batch_ext", "1").lower() in ("1", "true", "yes", "on")
            exclude_matrix = q("exclude_matrix", "1").lower() in ("1", "true", "yes", "on")
            res = db.list_canonical_batches(
                q=q("q", ""),
                nucleo=q("nucleo", ""),
                min_routes=int(q("min_routes", "1") or 1),
                exclude_batch_ext=exclude_batch_ext,
                exclude_matrix=exclude_matrix,
                sort_by=q("sort_by", "health"),
                min_health=int(q("min_health", "0") or 0),
                page=int(q("page", "1") or 1),
                per_page=int(q("per_page", "25") or 25),
            )
            self._send_json(res)
            return

        if route.startswith("/api/batches/dossier/"):
            key = urllib.parse.unquote(route[len("/api/batches/dossier/"):].strip("/"))
            res = db.get_batch_dossier(key)
            self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND)
            return

        if route.startswith("/api/db/tables/"):
            rest = route[len("/api/db/tables/"):].strip("/")
            parts = rest.split("/", 1)
            table = urllib.parse.unquote(parts[0])
            if len(parts) == 2 and parts[1]:
                pk_val = urllib.parse.unquote(parts[1])
                res = db.get_row(table, pk_val)
                self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND)
                return
            exclude_batch_ext = q("exclude_batch_ext", "1").lower() in ("1", "true", "yes", "on")
            exclude_matrix = q("exclude_matrix", "0").lower() in ("1", "true", "yes", "on")
            res = db.list_rows(
                table=table,
                q=q("q", ""),
                page=int(q("page", "1") or 1),
                per_page=int(q("per_page", "25") or 25),
                exclude_batch_ext=exclude_batch_ext,
                exclude_matrix=exclude_matrix,
            )
            self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/download":
            fname = q("file")
            target = _safe_export_path(fname)
            if not target:
                self._send_json({"ok": False, "err": "Arquivo não encontrado."}, HTTPStatus.NOT_FOUND)
                return
            self._send_file(target, as_attachment=True)
            return

        if route == "/api/view":
            req_path = q("path")
            status_flt = q("status", "ALL").upper()
            route_flt = q("route", "ALL")
            date_flt = q("date", "ALL")
            query = q("q", "").strip().lower()
            exclude_batch_ext = q("exclude_batch_ext", "1").lower() in ("1", "true", "yes", "on")
            try:
                page = max(1, int(q("page", "1")))
            except ValueError:
                page = 1
            try:
                per_page = min(200, max(10, int(q("per_page", "25"))))
            except ValueError:
                per_page = 25

            files = cli.discover_files()
            selected_path = cli.pick_default_file(req_path, files)
            if not selected_path:
                self._send_json({
                    "ok": False,
                    "err": "Nenhum arquivo JSON encontrado em data/raw, ~/JSON ou ~/Downloads.",
                    "files": files,
                    "selected_path": "",
                    "summary": {},
                    "records": [],
                    "pagination": {"page": 1, "pages": 1, "total": 0, "showing": 0, "start": 0, "end": 0},
                })
                return

            idx_data = cli.build_index(selected_path)
            if not idx_data.get("ok"):
                self._send_json({
                    "ok": False,
                    "err": idx_data.get("err", "Erro ao ler arquivo."),
                    "files": files,
                    "selected_path": selected_path,
                    "name": os.path.basename(selected_path),
                    "size_fmt": idx_data.get("size_fmt", ""),
                })
                return

            summary = dict(idx_data["summary"])
            score = report_zip._compute_health_score(summary)
            label_txt, label_color = report_zip._score_label(score)
            summary["health_score"] = score
            summary["health_label"] = label_txt
            summary["health_color"] = label_color

            recs = idx_data["records"]
            batch_ext_excluded = 0
            filtered = []
            for r in recs:
                if exclude_batch_ext and r.get("is_batch_ext"):
                    batch_ext_excluded += 1
                    continue
                if status_flt == "EXEC" and not r["executed"]:
                    continue
                if status_flt == "PEND" and r["executed"]:
                    continue
                if status_flt == "ALERT" and not r["has_alert"]:
                    continue
                if status_flt == "PDF" and not r["has_pdf"]:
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

            summary["exclude_batch_ext"] = exclude_batch_ext
            summary["batch_ext_excluded"] = batch_ext_excluded
            summary["visible_total"] = len(recs) - batch_ext_excluded

            total_f = len(filtered)
            pages = max(1, (total_f + per_page - 1) // per_page)
            page = min(page, pages)
            start = (page - 1) * per_page
            end = start + per_page

            page_items = [
                {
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
                    "alerts": r["alerts"],
                    "alerts_count": len(r["alerts"]),
                    "is_spot_ext": r.get("is_spot_ext", False),
                    "is_batch_ext": r.get("is_batch_ext", False),
                }
                for r in filtered[start:end]
            ]

            self._send_json({
                "ok": True,
                "files": files,
                "selected_path": selected_path,
                "name": idx_data["name"],
                "size_fmt": idx_data["size_fmt"],
                "root_key": idx_data["root_key"],
                "export_dir": cli.EXPORT_DIR,
                "summary": summary,
                "records": page_items,
                "pagination": {
                    "page": page,
                    "pages": pages,
                    "per_page": per_page,
                    "total": total_f,
                    "showing": len(page_items),
                    "start": start + 1 if total_f else 0,
                    "end": min(end, total_f),
                },
            })
            return

        if route == "/api/detail":
            path = q("path")
            idx_str = q("idx")
            if not path or not idx_str:
                self._send_json({"ok": False, "err": "Parâmetros 'path' e 'idx' obrigatórios."}, HTTPStatus.BAD_REQUEST)
                return
            res = _capture_json(cli.cmd_detail, [path, idx_str])
            if res.get("ok"):
                # Attach raw record JSON (with PDF64 truncated if present) for inspection
                try:
                    rec_idx = int(idx_str)
                    with open(path, "r", encoding="utf-8-sig") as f:
                        root_data = json.load(f)
                    _, raw_list = cli.extract_records_list(root_data)
                    if raw_list and 0 <= rec_idx < len(raw_list):
                        raw_rec = dict(raw_list[rec_idx])
                        rd = raw_rec.get("document")
                        if isinstance(rd, str):
                            try:
                                rd = json.loads(rd)
                            except Exception:
                                pass
                        if isinstance(rd, dict) and isinstance(rd.get("Data"), list):
                            for d_item in rd["Data"]:
                                if isinstance(d_item, dict) and isinstance(d_item.get("PDF64"), str) and len(d_item["PDF64"]) > 120:
                                    d_item["PDF64"] = f"[PDF Base64 omitido: {len(d_item['PDF64'])} chars]"
                        raw_rec["document"] = rd
                        res["raw_json"] = raw_rec
                except Exception:
                    pass
            self._send_json(res)
            return

        self._send_json({"ok": False, "err": f"Rota não encontrada: {route}"}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        payload, err = self._read_json_body()
        if err:
            self._send_json({"ok": False, "err": err}, HTTPStatus.BAD_REQUEST)
            return

        if parsed.path.startswith("/api/batches/dossier/") and parsed.path.endswith("/pdf"):
            key_part = parsed.path[len("/api/batches/dossier/"):-len("/pdf")].strip("/")
            key = urllib.parse.unquote(key_part)
            dossier = db.get_batch_dossier(key)
            if not dossier.get("ok"):
                self._send_json(dossier, HTTPStatus.NOT_FOUND)
                return
            res = dossier_pdf.export_dossier_pdf(dossier)
            if res.get("ok") and res.get("filename"):
                res["download_url"] = f"/api/download?file={urllib.parse.quote(res['filename'])}"
            self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if parsed.path == "/api/db/import":
            path = payload.get("path", "")
            if not path or not os.path.isfile(path):
                files = cli.discover_files()
                path = cli.pick_default_file("", files)
            if not path or not os.path.isfile(path):
                self._send_json({"ok": False, "err": "Nenhum arquivo JSON encontrado para importar."}, HTTPStatus.BAD_REQUEST)
                return
            res = db.import_json_to_db(path)
            self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if parsed.path.startswith("/api/db/tables/"):
            table = urllib.parse.unquote(parsed.path[len("/api/db/tables/"):].strip("/"))
            res = db.create_row(table, payload)
            self._send_json(res, HTTPStatus.CREATED if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if parsed.path != "/api/export":
            self._send_json({"ok": False, "err": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
            return

        kind = payload.get("kind", "")
        path = payload.get("path", "")
        rec_idx = payload.get("idx", -1)

        if not path or not os.path.isfile(path):
            self._send_json({"ok": False, "err": "Arquivo de entrada inválido ou não encontrado."}, HTTPStatus.BAD_REQUEST)
            return

        handlers = {
            "audit_zip": (cli.cmd_export_audit_zip, [path]),
            "csv": (cli.cmd_export_csv, [path]),
            "issue_md": (cli.cmd_export_issue_md, [path, str(rec_idx) if rec_idx is not None and int(rec_idx) >= 0 else "-1"]),
            "clean_json": (cli.cmd_export_clean, [path]),
            "extract_pdfs": (cli.cmd_extract_all_pdfs, [path]),
        }
        if kind not in handlers:
            self._send_json({"ok": False, "err": f"Tipo de exportação desconhecido: {kind}"}, HTTPStatus.BAD_REQUEST)
            return

        fn, args = handlers[kind]
        res = _capture_json(fn, args)
        out_path = res.get("path", "")
        if res.get("ok") and out_path and os.path.isfile(out_path):
            res["filename"] = os.path.basename(out_path)
            res["download_url"] = f"/api/download?file={urllib.parse.quote(res['filename'])}"
        self._send_json(res)

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        if not parsed.path.startswith("/api/db/tables/"):
            self._send_json({"ok": False, "err": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
            return
        parts = parsed.path[len("/api/db/tables/"):].strip("/").split("/", 1)
        if len(parts) != 2:
            self._send_json({"ok": False, "err": "Informe /api/db/tables/<tabela>/<pk>."}, HTTPStatus.BAD_REQUEST)
            return
        payload, err = self._read_json_body()
        if err:
            self._send_json({"ok": False, "err": err}, HTTPStatus.BAD_REQUEST)
            return
        res = db.update_row(urllib.parse.unquote(parts[0]), urllib.parse.unquote(parts[1]), payload)
        self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        if not parsed.path.startswith("/api/db/tables/"):
            self._send_json({"ok": False, "err": "Rota não encontrada."}, HTTPStatus.NOT_FOUND)
            return
        parts = parsed.path[len("/api/db/tables/"):].strip("/").split("/", 1)
        if len(parts) != 2:
            self._send_json({"ok": False, "err": "Informe /api/db/tables/<tabela>/<pk>."}, HTTPStatus.BAD_REQUEST)
            return
        res = db.delete_row(urllib.parse.unquote(parts[0]), urllib.parse.unquote(parts[1]))
        self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND)


def main():
    parser = argparse.ArgumentParser(description="Servidor web local do MTech Payload Inspector")
    parser.add_argument("--host", default="127.0.0.1", help="Endereço de bind (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Porta HTTP (padrão: 8765)")
    parser.add_argument("--open", action="store_true", help="Abrir automaticamente no navegador")
    args = parser.parse_args()

    cli.ensure_dirs()
    httpd = ThreadingHTTPServer((args.host, args.port), MTechHandler)
    url = f"http://{args.host}:{args.port}"
    print(f"MTech Payload Inspector rodando em {url}")
    print(f"  data/raw: {cli.DATA_RAW_DIR}")
    print(f"  exports : {cli.EXPORT_DIR}")
    print("Pressione Ctrl+C para encerrar.")

    if args.open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando servidor...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
