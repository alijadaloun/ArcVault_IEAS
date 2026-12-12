"""Back up arcvault_ai, then clear execution-generated records (database/reset_operational_data.sql).

Usage:  .venv\\Scripts\\python.exe scripts\\reset_operational_data.py
- backup: mysqldump (app user, --single-transaction) -> backups/arcvault_ai_<UTC timestamp>.sql
- reset: needs DELETE, which arcvault_app does not have -> asks for the MySQL admin password (getpass, never stored)
- prints row counts before and after; aborts if the backup fails
"""
import datetime
import getpass
import os
import subprocess
import sys
from pathlib import Path

import pymysql

sys.path.insert(0, str(Path(__file__).parent))
from arcvault_common import ENV, ROOT  # noqa: E402

DB = ENV["MYSQL_DATABASE"]
HOST, PORT = ENV.get("MYSQL_HOST_LOCAL", "localhost"), int(ENV.get("MYSQL_PORT", 3306))
MYSQLDUMP = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe"
TABLES = ["inbound_requests", "support_tickets", "queue_dispatches", "review_queue", "llm_calls", "reports",
          "companies", "company_api_tokens", "routing_policies", "ai_budgets", "fin_budgets", "fin_transactions", "invoices"]


def counts(cur):
    out = {}
    for t in TABLES:
        cur.execute(f"SELECT COUNT(*) FROM `{t}`")
        out[t] = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM llm_calls WHERE cost_type = 'SIMULATED'")
    out["llm_calls (seeded SIMULATED)"] = cur.fetchone()[0]
    return out


def main():
    backup_dir = ROOT / "backups"
    backup_dir.mkdir(exist_ok=True)
    path = backup_dir / f"{DB}_{datetime.datetime.utcnow():%Y%m%dT%H%M%SZ}.sql"
    env = dict(os.environ, MYSQL_PWD=ENV["MYSQL_PASSWORD"])  # not on the command line
    with open(path, "wb") as f:
        r = subprocess.run([MYSQLDUMP, f"--host={HOST}", f"--port={PORT}", f"--user={ENV['MYSQL_USER']}",
                            "--single-transaction", "--no-tablespaces", "--skip-triggers", DB],
                           stdout=f, stderr=subprocess.PIPE, env=env)
    if r.returncode != 0 or path.stat().st_size < 1000:
        print("BACKUP FAILED, nothing deleted:", r.stderr.decode(errors="replace")[:300])
        sys.exit(1)
    print(f"Backup written: {path} ({path.stat().st_size:,} bytes)")

    admin = input("MySQL admin user [root]: ").strip() or "root"
    conn = pymysql.connect(host=HOST, port=PORT, user=admin, password=getpass.getpass(f"Password for {admin}: "), database=DB)
    try:
        with conn.cursor() as cur:
            before = counts(cur)
            sql = (ROOT / "database" / "reset_operational_data.sql").read_text(encoding="utf-8")
            stmts = [s.strip() for s in "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--")).split(";")]
            for s in stmts:
                if s and s.upper() not in ("START TRANSACTION", "COMMIT"):
                    cur.execute(s)
            conn.commit()
            after = counts(cur)
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        print("RESET FAILED and was rolled back:", type(e).__name__, str(e)[:200])
        sys.exit(1)
    finally:
        conn.close()
    print(f"\n{'table':32} {'before':>7} {'after':>7}")
    for t in before:
        print(f"{t:32} {before[t]:>7} {after[t]:>7}")
    print(f"\nRestore if needed: mysql -u {admin} -p {DB} < \"{path}\"")


if __name__ == "__main__":
    main()
