"""Build the Grafana pages and alert rules of the earnings collectors (D-032): dashboards/*.json and
provisioning/alerting/rules.yaml, from the package boards/ (a module per page or family of pages).

    python -X utf8 -B build.py          # write the generated files
    python -X utf8 -B build.py --check  # exit 1 if a committed file is stale

All SQL only reads. Parser databases are small (tens of thousands of rows): Python's sqlite3 runs every
query in under a second, the plugin's Go SQLite in 0.02-3 s; the heavier panels sit in collapsed rows and
run only when opened.
"""
import sys
from pathlib import Path

from boards.site import render

ROOT = Path(__file__).resolve().parent


def stale_files(texts):
    """The generated files whose committed text differs from `texts`, or that are missing."""
    return [name for name, text in texts.items()
            if not (ROOT / name).exists() or (ROOT / name).read_text(encoding="utf-8") != text]


def main(argv):
    texts = render()
    if "--check" in argv:
        stale = stale_files(texts)
        if stale:
            print("stale: " + ", ".join(stale) + " (run build.py)")
            return 1
        print("generated files up to date")
        return 0
    for name, text in texts.items():
        (ROOT / name).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / name).write_text(text, encoding="utf-8", newline="\n")
    print("written: " + ", ".join(texts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
