"""ArcVault AI — read-only environment check.

Checks prerequisites without changing anything and without printing secrets.
Standard library only, so it runs before the virtual environment exists.
If PyMySQL is installed, it also attempts an application-user login.

Usage (PowerShell, from the project root):
    python scripts/check_environment.py
"""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_ENV = [
    "COMPANY_ID", "N8N_VERSION", "N8N_PORT", "N8N_ENCRYPTION_KEY", "WEBHOOK_AUTH_TOKEN",
    "MYSQL_HOST_LOCAL", "MYSQL_PORT", "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD",
    "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL", "OPENROUTER_TRIAGE_MODEL",
]
results: list[tuple[str, str, str]] = []


def record(name: str, ok: bool | None, detail: str) -> None:
    results.append(("OK" if ok else "WARN" if ok is None else "FAIL", name, detail))


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def run(cmd: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, type(exc).__name__


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def main() -> int:
    record("python", sys.version_info >= (3, 11), sys.version.split()[0])

    env_path = ROOT / ".env"
    env: dict[str, str] = {}
    if env_path.exists():
        env = load_env(env_path)
        missing = [k for k in REQUIRED_ENV if not env.get(k)]
        record(".env", not missing, "all required keys set" if not missing else "empty: " + ", ".join(missing))
        record("ALLOW_PAID_MODELS", env.get("ALLOW_PAID_MODELS", "false").lower() == "false",
               "false (free models only)" if env.get("ALLOW_PAID_MODELS", "false").lower() == "false" else "PAID MODELS ENABLED")
    else:
        record(".env", False, "missing — copy .env.example to .env")

    if shutil.which("docker"):
        code, out = run(["docker", "version", "--format", "{{.Server.Version}}"])
        engine_ok = code == 0
        record("docker engine", engine_ok, out if engine_ok else "engine not reachable — start Docker Desktop")
        code, out = run(["docker", "compose", "version", "--short"])
        record("docker compose", code == 0, out)
        if engine_ok:
            code, out = run(["docker", "ps", "--filter", "name=arcvault-n8n", "--format", "{{.Status}}"])
            record("n8n container", bool(out) if code == 0 else None, out or "not running")
    else:
        record("docker", False, "docker CLI not found")

    mysql_host = env.get("MYSQL_HOST_LOCAL", "localhost")
    mysql_port = int(env.get("MYSQL_PORT", "3306") or 3306)
    mysql_up = port_open(mysql_host, mysql_port)
    record("mysql port", mysql_up, f"{mysql_host}:{mysql_port} " + ("listening" if mysql_up else "not reachable (is MySQL80 started?)"))

    if mysql_up and env.get("MYSQL_PASSWORD"):
        try:
            import pymysql  # type: ignore
        except ImportError:
            record("mysql login", None, "skipped — PyMySQL not installed yet")
        else:
            try:
                conn = pymysql.connect(host=mysql_host, port=mysql_port, user=env["MYSQL_USER"],
                                       password=env["MYSQL_PASSWORD"], database=env["MYSQL_DATABASE"],
                                       connect_timeout=5)
                with conn.cursor() as cur:
                    cur.execute("SELECT VERSION(), (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE())")
                    version, tables = cur.fetchone()
                conn.close()
                record("mysql login", True, f"MySQL {version}, {tables} tables in {env['MYSQL_DATABASE']}")
            except Exception as exc:  # report class only — messages can echo connection details
                record("mysql login", False, f"{type(exc).__name__} (code {getattr(exc, 'args', ['?'])[0]})")

    n8n_port = int(env.get("N8N_PORT", "5678") or 5678)
    try:
        with urllib.request.urlopen(f"http://localhost:{n8n_port}/healthz", timeout=3) as r:
            record("n8n health", r.status == 200, f"http://localhost:{n8n_port}/healthz -> {r.status}")
    except Exception:
        record("n8n health", None, f"not reachable on localhost:{n8n_port}")

    width = max(len(n) for _, n, _ in results)
    for status, name, detail in results:
        print(f"[{status:<4}] {name:<{width}}  {detail}")
    return 1 if any(s == "FAIL" for s, _, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
