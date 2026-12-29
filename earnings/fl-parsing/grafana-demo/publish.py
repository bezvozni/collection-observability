"""Switches on the public dashboards of boards/public.py in a running Grafana (D-074), and off any other.

    python -X utf8 -B publish.py

Provisioning cannot do it: Grafana keeps them in its database. It asks as the admin whose password manage.py setup
wrote; the password is neither printed nor put on a command line. Running it again changes nothing. Dashboards
are read by Grafana every 10 s, so a new page is waited for."""

import base64
import json
import time
import urllib.error
import urllib.request

from boards.public import PAGES

ADMIN = "demo-admin"  # grafana.ini
WANTED = {"isEnabled": True, "annotationsEnabled": False, "timeSelectionEnabled": False, "share": "public"}


class Grafana:
    def __init__(self, url, password):
        self.url = url
        self.headers = {"Content-Type": "application/json",
                        "Authorization": "Basic " + base64.b64encode(f"{ADMIN}:{password}".encode()).decode()}

    def ask(self, method, path, body=None):
        """(status, answer); the network's errors are raised."""
        request = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(),
                                         self.headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or "{}")
        except urllib.error.HTTPError as error:
            return error.code, {}


def changes(existing):
    """What to do about the public dashboards Grafana has: (method, path, body) each."""
    pages = {p.uid: p for p in PAGES}
    out = []
    kept = set()
    for item in existing:
        page = pages.get(item["dashboardUid"])
        path = f"/api/dashboards/uid/{item['dashboardUid']}/public-dashboards/{item['uid']}"
        if page and item["accessToken"] == page.token:
            kept.add(page.uid)
            if any(item.get(key) != value for key, value in WANTED.items()):
                out.append(("PATCH", path, WANTED))
        else:  # not ours, or ours under an address the proxy does not pass
            out.append(("DELETE", path, None))
    return out + [("POST", f"/api/dashboards/uid/{p.uid}/public-dashboards",
                   {"uid": p.uid, "accessToken": p.token, **WANTED}) for p in PAGES if p.uid not in kept]


def existing(grafana):
    status, listed = grafana.ask("GET", "/api/dashboards/public-dashboards?perpage=1000")
    if status != 200:
        raise SystemExit(f"publish: Grafana answered {status} to the list of public dashboards")
    out = []
    for item in listed.get("publicDashboards", []):
        status, whole = grafana.ask("GET", f"/api/dashboards/uid/{item['dashboardUid']}/public-dashboards")
        if status == 200:
            out.append(whole)
    return out


def publish(grafana, wait=60):
    deadline = time.monotonic() + wait
    for page in PAGES:
        while grafana.ask("GET", f"/api/dashboards/uid/{page.uid}")[0] != 200:
            if time.monotonic() > deadline:
                raise SystemExit(f"publish: Grafana has no page {page.uid}")
            time.sleep(1)
    todo = changes(existing(grafana))
    for method, path, body in todo:
        status, _ = grafana.ask(method, path, body)
        if status != 200:
            raise SystemExit(f"publish: {method} {path}: {status}")
    print(json.dumps({"public_pages": len(PAGES), "changed": len(todo)}))


if __name__ == "__main__":
    import manage
    publish(Grafana(manage.URL, manage.PASSWORD.read_text(encoding="utf-8").strip()))
