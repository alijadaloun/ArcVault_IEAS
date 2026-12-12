"""Bootstrap arcvault_ai: create/reset least-privilege user from .env, then apply schema + seed.

Run it yourself in a terminal (asks for the MySQL root password with hidden input;
nothing is stored or printed):
    .venv\\Scripts\\python scripts/initialize_database.py
Non-destructive: CREATE ... IF NOT EXISTS, INSERT IGNORE, no DROP.
"""
import getpass
import re
import sys
from pathlib import Path

import pymysql

sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT  # noqa: E402


def statements(path):
    sql = re.sub(r"^\s*--.*$", "", (ROOT / path).read_text(encoding="utf-8"), flags=re.M)
    return [s.strip() for s in sql.split(";") if s.strip()]


TOKENS = {  # .env key -> (company_id, role)
    "TOKEN_ARCVAULT_EMPLOYEE": ("ARCVAULT", "EMPLOYEE"), "TOKEN_ARCVAULT_FINANCE": ("ARCVAULT", "FINANCE"),
    "TOKEN_ARCVAULT_CUSTOMER": ("ARCVAULT", "CUSTOMER"), "TOKEN_NORTHWIND_FINANCE": ("NORTHWIND", "FINANCE"),
    "TOKEN_REVIEWER": ("ARCVAULT", "REVIEWER"),
}
SKIP = {1050, 1060, 1061, 1062, 1826}  # already exists / duplicate -> migration is re-runnable


def ensure_tokens():
    """Append missing API tokens to .env (never overwrites, never prints values)."""
    import secrets
    env_path = ROOT / ".env"
    missing = [k for k in TOKENS if not ENV.get(k)]
    if missing:
        with env_path.open("a", encoding="utf-8") as f:
            f.write("\n# Company API tokens (WF-00 / WF-06); only SHA-256 hashes are stored in MySQL\n")
            for k in missing:
                ENV[k] = secrets.token_urlsafe(32)
                f.write(f"{k}={ENV[k]}\n")
        print("generated tokens:", ", ".join(missing))


def migrate(cur):
    import hashlib
    for s in statements("database/migrations/002_enterprise.sql"):
        try:
            cur.execute(s)
        except pymysql.err.MySQLError as e:
            if e.args[0] not in SKIP:
                raise
    ensure_tokens()
    for k, (company, role) in TOKENS.items():
        cur.execute("INSERT IGNORE INTO company_api_tokens (token_sha256, company_id, role, label) VALUES (%s,%s,%s,%s)",
                    (hashlib.sha256(ENV[k].encode()).hexdigest(), company, role, k))
    print("applied database/migrations/002_enterprise.sql")


def main():
    do_migrate = "--migrate" in sys.argv
    host, port = ENV.get("MYSQL_HOST_LOCAL", "localhost"), int(ENV.get("MYSQL_PORT", 3306))
    app_user, app_pwd = ENV["MYSQL_USER"], ENV["MYSQL_PASSWORD"]
    admin = input("MySQL admin user [root]: ").strip() or "root"
    conn = pymysql.connect(host=host, port=port, user=admin, password=getpass.getpass("Admin password: "), autocommit=True)
    with conn.cursor() as cur:
        cur.execute("CREATE DATABASE IF NOT EXISTS arcvault_ai CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
        for h in ("localhost", "127.0.0.1"):
            cur.execute("CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s", (app_user, h, app_pwd))
            cur.execute("ALTER USER %s@%s IDENTIFIED BY %s", (app_user, h, app_pwd))
            cur.execute(f"GRANT SELECT, INSERT, UPDATE ON arcvault_ai.* TO %s@%s", (app_user, h))
        for f in ("database/schema.sql", "database/seed.sql"):
            for s in statements(f):
                cur.execute(s)
            print("applied", f)
        if do_migrate:
            migrate(cur)
    conn.close()
    test = pymysql.connect(host=host, port=port, user=app_user, password=app_pwd, database="arcvault_ai")
    with test.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM routing_policies WHERE is_active = 1")
        print("app user login OK; active policies:", cur.fetchone()[0])
    test.close()


if __name__ == "__main__":
    main()
