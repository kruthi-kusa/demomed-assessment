"""A real local HTTP server that misbehaves on a script.

`faults` maps a GET request's ordinal (0, 1, 2...) to a fault, so failures land
in known places and tests stay deterministic.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse


def make_patients(count):
    return [
        {"patient_id": f"DEMO{i:03}", "blood_pressure": "120/80",
         "temperature": 98.6, "age": 45}
        for i in range(1, count + 1)
    ]


class FakeApi:
    def __init__(self, patients, faults=None, submit_statuses=(200,)):
        self.patients = patients
        self.faults = faults or {}
        self.submit_statuses = list(submit_statuses)
        self.pages, self.submissions, self.keys = [], [], []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                query = parse_qs(urlparse(self.path).query)
                page, limit = int(query["page"][0]), int(query["limit"][0])
                fault = api.faults.get(len(api.pages))
                api.pages.append(page)
                api.keys.append(self.headers.get("x-api-key"))
                self.reply(*api.page_response(page, limit, fault))

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                api.submissions.append(json.loads(body))
                self.reply(api.submit_statuses.pop(0), {"success": True}, {})

            def reply(self, status, body, headers):
                payload = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def page_response(self, page, limit, fault):
        if isinstance(fault, int):
            headers = {"Retry-After": "7"} if fault == 429 else {}
            return fault, {"error": "simulated"}, headers
        rows = self.patients[(page - 1) * limit : page * limit]
        total_pages = -(-len(self.patients) // limit)
        info = {"page": page, "limit": limit, "total": len(self.patients),
                "totalPages": total_pages, "hasNext": page < total_pages}
        bodies = {
            None: {"data": rows, "pagination": info},
            "not_json": b"<html>oops</html>",
            "error_in_200": {"error": "temporarily unavailable"},
            "null_data": {"data": None, "pagination": info},
            "empty_page": {"data": [], "pagination": info},
            "missing_id": {"data": [{"age": 5}, *rows[1:]], "pagination": info},
            "short_page": {"data": rows[:-1], "pagination": info},
            "patients_key": {"patients": rows, "pagination": info},
            "bare_list": rows,
            "no_pagination": {"data": rows},
        }
        return 200, bodies[fault], {}

    def __enter__(self):
        threading.Thread(
            target=self._server.serve_forever, args=(0.01,), daemon=True
        ).start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
