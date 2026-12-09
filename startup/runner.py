"""Start registered monitors at Windows sign-in. Never starts or stops data producers.
Every pass and its outcome goes to logs/startup.jsonl, the last report also to state/last-start.json, both
under STATE_ROOT outside the code (D-069)."""
import contextlib
import ctypes
from ctypes import wintypes
import json
import msvcrt
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
# Everything that is not code lives outside the code folder (issue #6, D-069): one root for every copy of the
# code, so a deploy that moves the run copy to another commit leaves it alone. Grafana keeps its state in
# DATA / "grafana" (manage.py), the deploy its config and journal in DATA itself (scripts/deploy.py).
DATA = Path(r"D:\coding-agents\collection-observability.data")
STATE_ROOT = DATA / "startup"
PYTHON = Path(r"D:\coding-agents\tools\python311\python.exe")
PYTHONW = PYTHON.with_name("pythonw.exe")
POWERSHELL = (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0"
              / "powershell.exe")
# Marks the registry pass that already runs outside the caller's job object.
DETACHED = "--outside-caller-job"
# Win32_Process.Create makes the process for us, so it is not a member of the job object
# of whoever called the runner. An agent shell inside an MSIX app (the Claude desktop app)
# is in the app's job: quitting the app ends every process of that job, including monitors
# started from the shell. CREATE_BREAKAWAY_FROM_JOB is refused there (no BREAKAWAY_OK).
WMI_CREATE = (
    "$startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow = [uint16]0}; "
    "$created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments "
    "@{CommandLine = $env:TELEMETRY_COMMAND; CurrentDirectory = $env:TELEMETRY_CWD; "
    "ProcessStartupInformation = $startup}; "
    "Write-Output ('{0} {1}' -f $created.ReturnValue, $created.ProcessId)"
)
SYNCHRONIZE = 0x00100000


def own(relative):
    root = STATE_ROOT.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("startup write escapes its state folder")
    return path


class StartupLock:
    def __enter__(self):
        self.file = own("state/start.lock").open("a+b")
        if self.file.seek(0, 2) == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            self.acquired = True
        except OSError:
            self.acquired = False
        return self.acquired

    def __exit__(self, *args):
        if self.acquired:
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        self.file.close()


def validate(entry):
    if not re.fullmatch(r"[a-z0-9-]+", str(entry.get("id", ""))):
        raise ValueError("monitor id must be lowercase letters, digits and hyphens: it names its log files")
    config = entry["startup"]
    script = (PROJECT / config["script"]).resolve()
    if not script.is_relative_to(PROJECT) or not script.is_file() or script.suffix != ".py":
        raise ValueError("startup script must be a Python file inside the telemetry project")
    port = config["port"]
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid monitor port")
    probe = config["probe"]
    if not probe.startswith("/api/") or "?" in probe or ".." in probe:
        raise ValueError("probe must be a read-only local API path")
    args = config.get("args", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError("startup args must be a list of strings")
    return config, script


def healthy(config):
    url = "http://127.0.0.1:" + str(config["port"]) + config["probe"]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=2) as response:
            data = json.load(response)
        return (isinstance(data, dict) and all(data.get(k) == value for k, value in config.get("expect", {}).items())
                and all(k in data for k in config.get("keys", [])))
    except (OSError, ValueError, urllib.error.URLError):
        return False


def port_used(port):
    with socket.socket() as sock:
        sock.settimeout(.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def launch(entry):
    config, script = validate(entry)
    if healthy(config):
        return {"id": entry["id"], "result": "already_running", "port": config["port"]}
    if port_used(config["port"]):
        return {"id": entry["id"], "result": "port_occupied_or_not_ready", "port": config["port"]}
    # stdout and stderr belong to the monitor being launched, not its producer; outside the code, like the rest.
    monitor = script.parent.resolve()
    logs = own("logs")
    logs.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    command = [str(PYTHON), "-X", "utf8", "-B", str(script), *config.get("args", [])]
    name = entry["id"]
    with (logs / f"{name}.stdout.log").open("ab") as stdout, (logs / f"{name}.stderr.log").open("ab") as stderr:
        process = subprocess.Popen(command, cwd=monitor, env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                                   stderr=stderr, creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if healthy(config):
            return {"id": entry["id"], "result": "started", "port": config["port"], "launcher_pid": process.pid}
        if process.poll() is not None and process.returncode != 0:
            return {"id": entry["id"], "result": "launcher_failed", "exit_code": process.returncode}
        time.sleep(.2)
    return {"id": entry["id"], "result": "readiness_timeout", "port": config["port"]}


def start_outside_job(command, cwd):
    """Create a hidden process through WMI and return its PID; it does not join the caller's job."""
    env = os.environ.copy()
    env["TELEMETRY_COMMAND"] = subprocess.list2cmdline([str(part) for part in command])
    env["TELEMETRY_CWD"] = str(cwd)
    done = subprocess.run([str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command", WMI_CREATE],
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                          creationflags=subprocess.CREATE_NO_WINDOW,
                          # A localized error comes in the OEM code page: decoding must not raise.
                          text=True, errors="replace")
    answer = done.stdout.split()
    if done.returncode != 0 or len(answer) != 2 or answer[0] != "0" or not answer[1].isdigit():
        raise OSError("Win32_Process.Create failed: " + " ".join((done.stdout + done.stderr).split())[:200])
    return int(answer[1])


def wait_exit(pid, timeout):
    """Wait for a process that is not our child; True when it has ended."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return True
    try:
        return kernel32.WaitForSingleObject(handle, int(timeout * 1000)) == 0
    finally:
        kernel32.CloseHandle(handle)


def last_report():
    try:
        return json.loads(own("state/last-start.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def enabled_entries():
    entries = json.loads((PROJECT / "registry.json").read_text(encoding="utf-8"))
    return [entry for entry in entries if entry.get("startup", {}).get("enabled", False)]


def journal(event):
    """Append a line to logs/startup.jsonl. Every pass leaves one, also when the lock is taken, the outside pass
    leaves no report or the runner fails: under pythonw at sign-in there is no console, and the three sign-ins
    after 06.12.2026 left no trace at all (N8)."""
    line = {"at": datetime.now(timezone.utc).isoformat(), "pid": os.getpid(), **event}
    with own("logs/startup.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(line, ensure_ascii=False) + "\n")


def start_all(launch_context):
    with StartupLock() as acquired:
        if not acquired:
            journal({"event": "lock_busy", **launch_context})
            return None
        results = []
        for entry in enabled_entries():
            try:
                results.append(launch(entry))
            except Exception as error:
                results.append({"id": entry.get("id"), "result": "error", "error": type(error).__name__})
        report = {"at": datetime.now(timezone.utc).isoformat(), "trigger": "Windows sign-in or manual invocation",
                  **launch_context, "results": results}
        pending = own("state/last-start.tmp")
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(own("state/last-start.json"))
        journal(report)
        return report


def relaunch():
    """Run the registry pass in a WMI-created runner so monitors outlive the caller; return its report."""
    since = datetime.now(timezone.utc)
    try:
        pid = start_outside_job([PYTHONW, "-X", "utf8", "-B", Path(__file__).resolve(), DETACHED], PROJECT)
    except (OSError, subprocess.SubprocessError) as error:
        # Without WMI the monitors still start, but they live only as long as the caller's job.
        return start_all({"launch": "caller_job", "detach_error": str(error)[:200]})
    ended = wait_exit(pid, 30 * (len(enabled_entries()) + 1))
    report = last_report()
    if report and datetime.fromisoformat(report["at"]) >= since:
        return report
    journal({"event": "no_report", "outside_pid": pid, "outside_ended": ended})
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    for relative in ("state", "logs"):
        own(relative).mkdir(parents=True, exist_ok=True)
    detached = DETACHED in argv
    journal({"event": "begin", "pass": "outside_caller_job" if detached else "caller", "cwd": os.getcwd(),
             "console": sys.stdout is not None})
    if detached:
        return start_all({"launch": "outside_caller_job"})
    return relaunch()


def run():
    """The command line. A failure is journaled before it propagates: pythonw has nowhere to print it."""
    try:
        report = main()
    except Exception:
        with contextlib.suppress(OSError):
            journal({"event": "crash", "error": traceback.format_exc()[-4000:]})
        raise
    if sys.stdout is not None:
        print(json.dumps(report, ensure_ascii=False) if report
              else "no new report: another pass holds the lock or is still running; see logs/startup.jsonl")


if __name__ == "__main__":
    run()
