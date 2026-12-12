"""Import + publish every workflows/*.json into the local n8n container, restart, wait until healthy.

Usage: .venv\\Scripts\\python scripts/deploy_workflows.py
Workflows keep their fixed ids, so re-running updates them in place. No secrets involved.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
C = "arcvault-n8n"
ENVX = dict(os.environ, MSYS_NO_PATHCONV="1")


def sh(*args):
    p = subprocess.run(list(args), capture_output=True, text=True, env=ENVX)
    if p.returncode:
        sys.exit(f"failed: {' '.join(args)}\n{p.stderr[-400:]}")
    return p.stdout


def main():
    files = sorted((ROOT / "workflows").glob("*.json"))
    wfs = []
    for f in files:
        wf = json.loads(f.read_text(encoding="utf-8"))
        sh("docker", "cp", str(f), f"{C}:/tmp/{f.name}")
        sh("docker", "exec", C, "n8n", "import:workflow", f"--input=/tmp/{f.name}")
        wfs.append(wf)
    # Publish only workflows with an ENABLED activating trigger (disabled schedules stay unpublished),
    # callee sub-workflows before callers (n8n refuses to publish a caller of an unpublished workflow).
    active = lambda wf: [n for n in wf["nodes"] if n["type"].endswith(("webhook", "executeWorkflowTrigger", "scheduleTrigger"))
                         and not n.get("disabled")]
    calls = lambda wf: sum(n["type"].endswith("executeWorkflow") for n in wf["nodes"])
    for wf in sorted([w for w in wfs if active(w)], key=calls):
        sh("docker", "exec", C, "n8n", "publish:workflow", f"--id={wf['id']}")
    print("deployed", len(wfs), "workflows;", "published:", ", ".join(w["name"] for w in wfs if active(w)).encode("ascii", "replace").decode())
    sh("docker", "compose", "-f", str(ROOT / "docker-compose.yml"), "restart", "n8n")
    for _ in range(60):
        try:
            if urllib.request.urlopen("http://localhost:5678/healthz", timeout=3).status == 200:
                time.sleep(8)  # webhooks register shortly after health turns green
                print("n8n healthy")
                return
        except Exception:
            pass
        time.sleep(3)
    sys.exit("n8n did not become healthy")


if __name__ == "__main__":
    main()
