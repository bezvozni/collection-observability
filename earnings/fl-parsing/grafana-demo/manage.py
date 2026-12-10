"""Grafana demo (D-032): setup, start, stop and status of this folder's own Grafana.

    python -X utf8 -B manage.py setup [--from DIR]   # unpack the verified archives into state/
    python -X utf8 -B manage.py start                # http://127.0.0.1:8890/
    python -X utf8 -B manage.py status
    python -X utf8 -B manage.py stop

Nothing is downloaded. `setup` takes grafana.tar.gz and sqlite-plugin.zip from DIR
(default: the old pilot's ignored state/downloads), checks their SHA-256 against
DOWNLOAD.json and unpacks them into this folder's ignored state/. The Logs and Metrics
Drilldown apps are copied from the old pilot's state/plugins after their MANIFEST.txt
matches DOWNLOAD.json (D-038). Without the sources it stops and names them: downloading
needs the user's consent.

The state is outside the code (issue #6, D-069): STATE is D:/coding-agents/collection-observability.data/grafana
whichever copy of the code runs this, so stop in one copy and start in another act on the same Grafana.
grafana.ini holds no paths: start passes them as cfg: arguments, state from STATE, provisioning and
the home page from this copy, and runs Grafana in this folder for the relative dashboards path.

`start` creates Grafana through WMI (Win32_Process.Create, as startup/runner.py does),
so the server is not a member of the caller's job object and survives the Claude app
quitting. Grafana logs into STATE/logs. `stop` ends only the recorded process after
checking its image path and creation time. No Windows service, no autostart entry.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import json
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[2]

sys.path.insert(0, str(PROJECT / "startup"))
import runner  # noqa: E402  DATA; start_outside_job: WMI launch outside the caller's job

STATE = runner.DATA / "grafana"
RUNTIME = STATE / "runtime"
PLUGINS = STATE / "plugins"
RECORD = STATE / "process.json"
PASSWORD = STATE / "admin-password.txt"
# The old pilot folder ../grafana that held the archives went to the Recycle Bin in D-042: setup takes them
# from STATE/downloads (or --from) and the Drilldown folders from STATE/downloads/plugins.
PILOT_DOWNLOADS = STATE / "downloads"
PILOT_PLUGINS = STATE / "downloads" / "plugins"
PORT = 8890
URL = f"http://127.0.0.1:{PORT}"
# Before D-069 the state lived in this folder. After a pull and before startup/move_state.py the running
# Grafana is still recorded there: stop and status find it, start names the move (issue #6).
LEGACY_STATE = ROOT / "state"


def own(path: Path) -> Path:
    path = path.resolve()
    if not path.is_relative_to(STATE.resolve()):
        raise RuntimeError(f"write path escapes the Grafana state folder: {path}")
    return path


def manifest():
    return json.loads((ROOT / "DOWNLOAD.json").read_text(encoding="utf-8"))


def home():
    return RUNTIME / f"grafana-{manifest()['grafana']['version']}"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def setup(source: Path):
    info = manifest()
    archives = {"grafana": source / info["grafana"]["file"], "sqlite_plugin": source / info["sqlite_plugin"]["file"]}
    missing = [f"{p.name} ({info[k]['url']}, {info[k]['size']} байт)" for k, p in archives.items() if not p.exists()]
    if missing:
        raise SystemExit("Нет архивов, их нужно скачать с согласия пользователя: " + "; ".join(missing))
    for key, path in archives.items():
        actual = sha256(path)
        if actual != info[key]["sha256"]:
            raise SystemExit(f"SHA-256 не совпадает: {path} {actual}")
    for path in (STATE, RUNTIME, PLUGINS, STATE / "data", STATE / "logs"):
        own(path).mkdir(parents=True, exist_ok=True)
    if not (home() / "bin" / "grafana.exe").exists():
        with tarfile.open(archives["grafana"]) as tar:
            tar.extractall(own(RUNTIME), filter="data")
    plugin_dir = PLUGINS / info["sqlite_plugin"]["folder"]
    if not plugin_dir.exists():
        with zipfile.ZipFile(archives["sqlite_plugin"]) as archive:
            for name in archive.namelist():
                own(PLUGINS / name)
            archive.extractall(own(PLUGINS))
    for folder, app in info["drilldown_apps"]["folders"].items():
        target = own(PLUGINS / folder)
        if target.exists():
            continue
        source = PILOT_PLUGINS / folder
        if not (source / "MANIFEST.txt").exists():
            raise SystemExit(f"Нет {source}: приложение {folder} {app['version']} нужно скачать с согласия пользователя")
        if sha256(source / "MANIFEST.txt") != app["manifest_sha256"]:
            raise SystemExit(f"SHA-256 MANIFEST.txt не совпадает: {source}")
        shutil.copytree(source, target)
    if not PASSWORD.exists():
        own(PASSWORD).write_text(secrets.token_urlsafe(32), encoding="utf-8")
    version = (home() / "VERSION").read_text(encoding="utf-8").strip()
    plugin = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))["info"]["version"]
    print(json.dumps({"grafana": version, "sqlite_plugin": plugin, "state": str(STATE)}, ensure_ascii=False))


def identity(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                  ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return {"pid": pid, "image": str(Path(buffer.value).resolve()),
                "created": (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime}
    finally:
        kernel.CloseHandle(handle)


def record():
    for path in (RECORD, LEGACY_STATE / "process.json"):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def owned(rec):
    return bool(rec) and identity(rec["pid"]) == rec


def occupied():
    with socket.socket() as sock:
        sock.settimeout(.3)
        return sock.connect_ex(("127.0.0.1", PORT)) == 0


def health():
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=3) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def command():
    """grafana-server with every path as a cfg: argument (D-069): grafana.ini has none, so it serves every copy."""
    return [home() / "bin" / "grafana.exe", "server", "--homepath", home(), "--config", ROOT / "grafana.ini",
            f"cfg:paths.data={(STATE / 'data').as_posix()}",
            f"cfg:paths.logs={(STATE / 'logs').as_posix()}",
            f"cfg:paths.plugins={PLUGINS.as_posix()}",
            f"cfg:paths.provisioning={(ROOT / 'provisioning').as_posix()}",
            # The path, not the password, is on the command line; Grafana reads the file itself.
            f"cfg:security.admin_password=$__file{{{PASSWORD.as_posix()}}}",
            f"cfg:dashboards.default_home_dashboard_path={(ROOT / 'dashboards' / 'now.json').as_posix()}"]


def status():
    rec = record()
    return {"url": URL, "process": rec, "alive": owned(rec), "port_open": occupied(), "health": health()}


def start():
    rec = record()
    if owned(rec) and health():
        print(json.dumps({"url": URL, "already_running": True, "pid": rec["pid"]}))
        return
    if owned(rec):
        raise SystemExit(f"Процесс записан и жив, но не отвечает: проверьте {STATE / 'logs'}, затем stop")
    if occupied():
        raise SystemExit(f"Порт {PORT} занят чужим процессом")
    binary = home() / "bin" / "grafana.exe"
    if not binary.exists() and LEGACY_STATE.exists():
        raise SystemExit(f"Состояние ещё в {LEGACY_STATE}: сначала python -X utf8 -B startup/move_state.py --apply")
    if not binary.exists() or not PASSWORD.exists():
        raise SystemExit("Нет runtime: сначала manage.py setup")
    # Working folder: this grafana-demo, where the dashboards provider's relative path points (monitors.yaml).
    pid = runner.start_outside_job(command(), ROOT)
    rec = identity(pid)
    if not rec or Path(rec["image"]) != binary.resolve():
        raise SystemExit(f"Процесс {pid} завершился сразу: см. {STATE / 'logs' / 'grafana.log'}")
    own(RECORD).write_text(json.dumps(rec, indent=2), encoding="utf-8")
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if not owned(rec):
            raise SystemExit(f"Grafana завершилась при запуске: см. {STATE / 'logs' / 'grafana.log'}")
        state = health()
        if state and state.get("database") == "ok":
            print(json.dumps({"url": URL, "pid": pid, "health": state}, ensure_ascii=False))
            return
        time.sleep(.5)
    raise SystemExit(f"Grafana не ответила за 300 с: см. {STATE / 'logs' / 'grafana.log'}")


def stop():
    rec = record()
    if not owned(rec):
        print(json.dumps({"stopped": True, "was_running": False}))
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    # The whole tree: plugin processes (gpx_*) did not always exit after Grafana; 15 starts left 225 of
    # them running with the databases open (found 07.12.2026, D-042).
    if owned(rec):
        subprocess.run(["taskkill", "/PID", str(rec["pid"]), "/T", "/F"], capture_output=True, timeout=60)
    handle = kernel.OpenProcess(1 | 0x1000, False, rec["pid"])
    try:
        if handle and owned(rec):
            kernel.TerminateProcess(handle, 0)
    finally:
        if handle:
            kernel.CloseHandle(handle)
    deadline = time.monotonic() + 15
    while owned(rec) and time.monotonic() < deadline:
        time.sleep(.1)
    if owned(rec):
        raise SystemExit("Grafana не завершилась")
    # Plugin processes inherit the listening socket and exit a few seconds after Grafana: until then
    # the port looks taken and an immediate start would refuse it.
    deadline = time.monotonic() + 30
    while occupied() and time.monotonic() < deadline:
        time.sleep(.2)
    print(json.dumps({"stopped": True, "was_running": True, "pid": rec["pid"], "port_open": occupied()}))


def main(argv):
    command = argv[0] if argv else "status"
    if command == "setup":
        source = Path(argv[argv.index("--from") + 1]) if "--from" in argv else PILOT_DOWNLOADS
        setup(source)
    elif command == "start":
        start()
    elif command == "stop":
        stop()
    elif command == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=2))
    else:
        raise SystemExit("Команды: setup [--from DIR], start, stop, status")


if __name__ == "__main__":
    main(sys.argv[1:])
