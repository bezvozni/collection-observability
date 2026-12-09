"""Move the state of Grafana and autostart out of a copy of the code, once (issue #6, D-069).

    python -X utf8 -B startup/move_state.py            # the plan: what goes where, files and bytes
    python -X utf8 -B startup/move_state.py --apply    # move, then compare files and bytes

Before D-069 the state lived in the main copy: earnings/fl-parsing/grafana-demo/state (Grafana: runtime,
grafana.db, plugins, logs, the admin password), grafana-demo/logs (the autostart output of manage.py),
startup/state and startup/logs. It goes to runner.DATA, the same root for every copy of the code.

A folder is renamed, not copied: the code and DATA are on one disk, so nothing is duplicated and a half-done
copy cannot happen. --apply is refused (exit 2) while Grafana answers on its port; both are refused when a
target already exists or there is nothing to move. A file held open by a running process makes the rename fail before anything else.
"""
from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path

import runner

PORT = 8890


def moves(project: Path = runner.PROJECT, data: Path = runner.DATA):
    demo = project / "earnings" / "fl-parsing" / "grafana-demo"
    return [
        (demo / "state", data / "grafana"),
        (project / "startup" / "state", data / "startup" / "state"),
        (project / "startup" / "logs", data / "startup" / "logs"),
        (demo / "logs" / "autostart.stdout.log", data / "startup" / "logs" / "grafana.stdout.log"),
        (demo / "logs" / "autostart.stderr.log", data / "startup" / "logs" / "grafana.stderr.log"),
    ]


def measure(path: Path):
    if path.is_file():
        return {"files": 1, "bytes": path.stat().st_size}
    files = [p for p in path.rglob("*") if p.is_file()]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files)}


def grafana_answers(port: int = PORT):
    with socket.socket() as sock:
        sock.settimeout(.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def taken(present):
    """Targets that exist now, or will once an earlier folder of this run is moved there."""
    found = [target for _, target in present if target.exists()]
    for source, target in present:
        for folder, moved in ((s, t) for s, t in present if s.is_dir() and target.is_relative_to(t) and target != t):
            if (folder / target.relative_to(moved)).exists():
                found.append(target)
    return [str(target) for target in found]


def main(argv=None, pairs=None, port=PORT):
    argv = sys.argv[1:] if argv is None else argv
    pairs = moves() if pairs is None else pairs
    present = [(source, target) for source, target in pairs if source.exists()]
    if not present:
        print(json.dumps({"refused": "nothing to move: no state in this copy of the code"}, ensure_ascii=False))
        return 2
    exist = taken(present)
    if exist:
        print(json.dumps({"refused": "target exists, nothing is merged", "targets": exist}, ensure_ascii=False))
        return 2
    apply, running = "--apply" in argv, grafana_answers(port)
    if apply and running:
        print(json.dumps({"refused": f"Grafana answers on {port}: manage.py stop first"}, ensure_ascii=False))
        return 2
    before = {str(source): measure(source) for source, _ in present}
    report = {"apply": apply, "grafana_answers": running,
              "moves": [{"from": str(s), "to": str(t), **before[str(s)]} for s, t in present]}
    if not apply:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    for source, target in present:
        target.parent.mkdir(parents=True, exist_ok=True)
        os.rename(source, target)  # one disk: a rename, never a copy
    # Totals: the autostart logs land inside the startup/logs moved just before them.
    tops = [t for _, t in present if not any(t.is_relative_to(o) and t != o for _, o in present)]
    after = [measure(t) for t in tops]
    report["same"] = all(sum(m[k] for m in after) == sum(m[k] for m in before.values()) for k in ("files", "bytes"))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["same"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
