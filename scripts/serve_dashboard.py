"""ArcVault AI demo dashboard: static frontend + minimal allowlisted proxy to the local n8n webhooks.

Run:  .venv\\Scripts\\python.exe scripts\\serve_dashboard.py      ->  http://127.0.0.1:8090

Security (demo scope):
- binds to 127.0.0.1 only; Host + Origin are validated (blocks other sites and DNS rebinding)
- only 3 static files and 6 API routes exist; anything else is 404
- tokens are read from .env on the server and never sent to the browser; the browser picks a
  *demo profile name* from a fixed allowlist
- the pending-reviews query is read-only, parameterized, and returns only demo fields
- upstream/DB errors are reported as short generic messages (no stack traces, no secrets)
No business logic lives here: every decision is made by the n8n workflows.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT  # noqa: E402

HOST, PORT = "127.0.0.1", 8090
N8N = ENV.get("N8N_BASE_URL", "http://localhost:5678").rstrip("/")
FRONTEND = ROOT / "frontend"
STATIC = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/style.css": ("style.css", "text/css"), "/app.js": ("app.js", "application/javascript")}
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
ALLOWED_ORIGINS = {f"http://{h}" for h in ALLOWED_HOSTS}
MAX_BODY = 16 * 1024

# Demo identity profiles -> .env token names (tokens stay server-side).
PROFILES = {
    "ARCVAULT_CUSTOMER": "TOKEN_ARCVAULT_CUSTOMER",
    "ARCVAULT_EMPLOYEE": "TOKEN_ARCVAULT_EMPLOYEE",
    "ARCVAULT_FINANCE": "TOKEN_ARCVAULT_FINANCE",
    "NORTHWIND_FINANCE": "TOKEN_NORTHWIND_FINANCE",
}
SOURCES = {"Email", "Web Form", "Support Portal"}
DECISIONS = {"APPROVED", "REJECTED", "REASSIGNED", "RESOLVED"}

PENDING_SQL = ("SELECT review_id, company_id, origin_workflow, severity, assigned_team, request_id, "
               "review_reasons, escalation_rule_ids, created_at FROM review_queue "
               "WHERE review_status = 'PENDING' AND company_id = %s ORDER BY created_at DESC LIMIT 25")


def n8n_post(path, token_env, payload):
    """POST to an allowlisted n8n webhook; returns (status, body, duration_ms)."""
    token = ENV.get(token_env, "")
    if not token:
        return 500, {"error": "server_config", "detail": f"{token_env} is not set in .env"}, None
    req = urllib.request.Request(N8N + path, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-ArcVault-Token": token})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return 502, {"error": "n8n_unreachable", "detail": "n8n did not respond. Is the Docker container running?"}, None
    ms = round((time.perf_counter() - t0) * 1000)
    try:
        body = json.loads(raw or b"null")
    except ValueError:
        body = {"error": "non_json_response", "detail": raw[:200].decode("utf-8", "replace")}
    return status, body, ms


def pending_reviews():
    import pymysql  # existing dependency (requirements.txt)
    try:
        conn = pymysql.connect(host=ENV.get("MYSQL_HOST_LOCAL", "localhost"), port=int(ENV.get("MYSQL_PORT", 3306)),
                               user=ENV["MYSQL_USER"], password=ENV["MYSQL_PASSWORD"], database=ENV["MYSQL_DATABASE"],
                               connect_timeout=5, cursorclass=pymysql.cursors.DictCursor)
        try:
            with conn.cursor() as cur:
                cur.execute(PENDING_SQL, ("ARCVAULT",))  # the demo reviewer token belongs to ARCVAULT
                rows = cur.fetchall()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - never leak driver messages
        return 503, {"error": "database_unavailable", "detail": "MySQL is not reachable. Is the MySQL80 service running?"}
    for r in rows:
        for k in ("review_reasons", "escalation_rule_ids"):
            try:
                r[k] = json.loads(r[k]) if isinstance(r[k], str) else r[k]
            except ValueError:
                r[k] = []
        r["created_at"] = r["created_at"].isoformat() + "Z" if r["created_at"] else None
    return 200, {"company_id": "ARCVAULT", "items": rows}


def health():
    out = {}
    for name, url in (("n8n", N8N + "/healthz"), ("qdrant", "http://localhost:6333/readyz")):
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                out[name] = r.status == 200
        except Exception:  # noqa: BLE001
            out[name] = False
    out["mysql"] = pending_reviews()[0] == 200
    return 200, out


def samples():
    d = json.loads((ROOT / "data" / "original_sample_requests.json").read_text(encoding="utf-8"))
    return 200, {"label_note": d.get("label_note"), "requests": [
        {"request_id": r["request_id"], "source": r["source"], "message": r["message"], "expected": r["expected"]}
        for r in d["requests"]]}


class Handler(BaseHTTPRequestHandler):
    server_version = "ArcVaultDemo"
    sys_version = ""

    def log_message(self, fmt, *args):  # concise log, no bodies
        sys.stderr.write(f"{self.command} {self.path.split('?')[0]} -> {args[1] if len(args) > 1 else ''}\n")

    def send_json(self, status, body, extra=None):
        data = json.dumps({**body, **(extra or {})} if isinstance(body, dict) else {"data": body, **(extra or {})}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self):
        return self.headers.get("Host", "") in ALLOWED_HOSTS

    def do_GET(self):
        if not self.host_ok():
            return self.send_json(403, {"error": "forbidden_host"})
        path = self.path.split("?")[0]
        if path in STATIC:
            name, ctype = STATIC[path]
            data = (FRONTEND / name).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'")
            self.end_headers()
            return self.wfile.write(data)
        routes = {"/api/health": health, "/api/reviews": pending_reviews, "/api/samples": samples}
        if path in routes:
            return self.send_json(*routes[path]())
        self.send_json(404, {"error": "not_found"})

    def do_POST(self):
        if not self.host_ok() or self.headers.get("Origin") not in ALLOWED_ORIGINS:
            return self.send_json(403, {"error": "forbidden_origin"})
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.send_json(415, {"error": "json_required"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self.send_json(413, {"error": "body_size", "detail": f"Body must be 1..{MAX_BODY} bytes"})
        try:
            body = json.loads(self.rfile.read(length))
            assert isinstance(body, dict)
        except Exception:  # noqa: BLE001
            return self.send_json(400, {"error": "invalid_json"})
        msg = body.get("message")
        path = self.path.split("?")[0]

        if path == "/api/triage":  # original assessment: WF-01 directly
            if body.get("source") not in SOURCES or not isinstance(msg, str):
                return self.send_json(400, {"error": "invalid_input", "detail": "source must be Email/Web Form/Support Portal; message a string"})
            payload = {"source": body["source"], "message": msg}
            if isinstance(body.get("source_event_id"), str):
                payload["source_event_id"] = body["source_event_id"][:64]
            s, b, ms = n8n_post("/webhook/arcvault/triage", "WEBHOOK_AUTH_TOKEN", payload)
        elif path == "/api/request":  # enterprise: WF-00 master router
            if body.get("profile") not in PROFILES or not isinstance(msg, str):
                return self.send_json(400, {"error": "invalid_input", "detail": "unknown demo profile or missing message"})
            s, b, ms = n8n_post("/webhook/arcvault/request", PROFILES[body["profile"]], {"message": msg})
        elif path == "/api/review/decision":  # WF-06 decision webhook
            rid, dec, notes = body.get("review_id"), body.get("decision"), body.get("notes")
            if not isinstance(rid, int) or dec not in DECISIONS or (notes is not None and not isinstance(notes, str)):
                return self.send_json(400, {"error": "invalid_input", "detail": "review_id int, decision in allowlist, notes string"})
            s, b, ms = n8n_post("/webhook/arcvault/review/decision", "TOKEN_REVIEWER",
                                {"review_id": rid, "decision": dec, "notes": (notes or "")[:2000] or None})
        else:
            return self.send_json(404, {"error": "not_found"})
        self.send_json(s, {"upstream_status": s, "duration_ms": ms, "response": b})


if __name__ == "__main__":
    print(f"ArcVault demo dashboard on http://{HOST}:{PORT}  (n8n: {N8N}; Ctrl+C to stop)")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
