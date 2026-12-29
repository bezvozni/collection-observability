"""Telemetry hooks for scripts/deploy.py (issue #5, D-068): check, restart, health.

deploy.py runs them in the run copy D:/coding-agents/collection-observability.run/prod with DEPLOY_SHA and
DEPLOY_PREVIOUS set (scripts/deploy.example.json):

    python -X utf8 -B scripts/stack_hooks.py check    # install: generated files and offline tests of this commit
    python -X utf8 -B scripts/stack_hooks.py restart  # restart: the Docker stack, Grafana, the public pages
    python -X utf8 -B scripts/stack_hooks.py health   # health: Grafana, Loki, Prometheus, Tempo, Alloy, door

restart always runs `docker compose up -d`: it starts what is missing and changes nothing else. Compose
does not see a change of an inline config (stack/README.md), so the stack is recreated with
--force-recreate when stack/compose.yaml changed between the two commits. Grafana is restarted
(manage.py stop, then start) when grafana.ini, provisioning/ or manage.py changed; dashboards are files it
rereads every 10 s. Then publish.py switches the public pages on (D-074). Deploying the commit that already runs (DEPLOY_SHA == DEPLOY_PREVIOUS, also the first
deploy into a new run copy) is the explicit restart: both are recreated, so the containers and Grafana
then run from this copy. Data stays in the Docker volumes and outside the copy.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = "stack/compose.yaml"
GRAFANA = "earnings/fl-parsing/grafana-demo"
# What a running Grafana reads only at start; dashboards/ is reread by provisioning.
GRAFANA_START = (f"{GRAFANA}/grafana.ini", f"{GRAFANA}/provisioning/", f"{GRAFANA}/manage.py")

# Readiness endpoints of stack/README.md and Grafana's /api/health; all on loopback.
SERVICES = {
    "grafana": "http://127.0.0.1:8890/api/health",
    "loki": "http://127.0.0.1:3100/ready",
    "prometheus": "http://127.0.0.1:9090/-/ready",
    "tempo": "http://127.0.0.1:3200/ready",
    "alloy": "http://127.0.0.1:12345/-/ready",
    # Through nginx to Grafana, as a guest: the proxy works and the pages are switched on (D-074).
    "door": "http://127.0.0.1:8891/api/public/dashboards/00000000000000000000000000000001",
}

# The offline checks CI runs (.github/workflows/tests.yml), on this PC's Python, before anything restarts.
SUITES = (
    (f"{GRAFANA}", "test_build.py"),
    ("stack", "test_stack.py"),
    ("startup", "test_startup.py"),
    ("scripts", "test_*.py"),
    (".", "test_readme.py"),
)


def plan(previous: str, target: str, changed: list[str]) -> dict:
    """What restart does for a deploy from previous to target, given the files changed between them."""
    again = previous == target
    return {
        "recreate_stack": again or COMPOSE in changed,
        "restart_grafana": again or any(f == p or (p.endswith("/") and f.startswith(p))
                                        for f in changed for p in GRAFANA_START),
    }


def changed(previous: str, target: str) -> list[str]:
    if previous == target:
        return []
    out = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", previous, target],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return [line for line in out.splitlines() if line]


def run(command: list) -> int:
    print("[run] " + " ".join(str(c) for c in command), flush=True)
    return subprocess.run([str(c) for c in command], cwd=ROOT).returncode


def commands(steps: dict) -> list[list]:
    compose = ["docker", "compose", "-f", ROOT / COMPOSE, "up", "-d"]
    if steps["recreate_stack"]:
        compose.append("--force-recreate")
    out = [compose]
    if steps["restart_grafana"]:
        manage = ROOT / GRAFANA / "manage.py"
        out += [[sys.executable, "-X", "utf8", "-B", manage, "stop"],
                [sys.executable, "-X", "utf8", "-B", manage, "start"]]
    return out + [[sys.executable, "-X", "utf8", "-B", ROOT / GRAFANA / "publish.py"]]


def restart(env=os.environ) -> int:
    target = env.get("DEPLOY_SHA") or "HEAD"
    previous = env.get("DEPLOY_PREVIOUS") or target
    steps = plan(previous, target, changed(previous, target))
    print(json.dumps(steps), flush=True)
    for command in commands(steps):
        if run(command):
            return 1
    return 0


def probe(name: str, url: str, timeout: float = 5) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = response.read(4096).decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as error:
        return {"ok": False, "status": error.code}
    except OSError as error:
        return {"ok": False, "error": type(error).__name__}
    if name == "grafana":
        try:
            ok = json.loads(body).get("database") == "ok"
        except ValueError:
            ok = False
    elif name == "door":
        ok = '"dashboard"' in body
    else:
        ok = "ready" in body.lower()
    return {"ok": status == 200 and ok, "status": status}


def health(services: dict = SERVICES) -> int:
    report = {name: probe(name, url) for name, url in services.items()}
    print(json.dumps(report), flush=True)
    return 0 if all(r["ok"] for r in report.values()) else 1


def check() -> int:
    py = [sys.executable, "-X", "utf8", "-B"]
    if run(py + [ROOT / GRAFANA / "build.py", "--check"]):
        return 1
    for folder, pattern in SUITES:
        if run(py + ["-m", "unittest", "discover", "-s", folder, "-p", pattern]):
            return 1
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    work = {"check": check, "restart": restart, "health": health}
    if len(argv) != 1 or argv[0] not in work:
        print("usage: stack_hooks.py check|restart|health", file=sys.stderr)
        return 2
    return work[argv[0]]()


if __name__ == "__main__":
    sys.exit(main())
