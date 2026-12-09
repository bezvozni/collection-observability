import ctypes
import json
import subprocess
import sys
import tempfile
import unittest
from ctypes import wintypes
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import runner  # noqa: E402

KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True) if sys.platform == "win32" else None


def own_job_pids():
    """PIDs of this process's immediate job object, or None outside any job."""
    KERNEL32.GetCurrentProcess.restype = wintypes.HANDLE
    KERNEL32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    KERNEL32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                   ctypes.c_void_p]
    member = wintypes.BOOL()
    KERNEL32.IsProcessInJob(KERNEL32.GetCurrentProcess(), None, ctypes.byref(member))
    if not member.value:
        return None
    size = 8 + 8 * 8192
    buffer = ctypes.create_string_buffer(size)
    if not KERNEL32.QueryInformationJobObject(None, 3, buffer, size, None):  # JobObjectBasicProcessIdList
        raise OSError(ctypes.get_last_error())
    listed = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD))[1]
    return set(ctypes.cast(ctypes.byref(buffer, 8), ctypes.POINTER(ctypes.c_size_t))[0:listed])


def terminate(pid):
    KERNEL32.OpenProcess.restype = wintypes.HANDLE
    KERNEL32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    KERNEL32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = KERNEL32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
    if handle:
        KERNEL32.TerminateProcess(handle, 0)
        KERNEL32.CloseHandle(handle)


def entry():
    return {"id": "grafana", "startup": {"enabled": True, "script": "earnings/fl-parsing/grafana-demo/manage.py",
                                         "args": ["start"], "port": 8890, "probe": "/api/health"}}


class StartupTests(unittest.TestCase):
    def setUp(self):
        # The runner writes only under its own folder: here a temporary one, not the repository's state/ and logs/.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # Resolved, like the real ROOT: a temp folder may come as a short 8.3 name (C:\Users\RUNNER~1 on GitHub).
        moved = patch.object(runner, "ROOT", Path(folder.name).resolve())
        moved.start()
        self.addCleanup(moved.stop)

    def journal(self):
        path = runner.own("logs/startup.jsonl")
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def test_running_monitor_is_not_launched_again(self):
        with patch.object(runner, "healthy", return_value=True), patch.object(runner.subprocess, "Popen") as spawn:
            self.assertEqual(runner.launch(entry())["result"], "already_running")
            spawn.assert_not_called()

    def test_foreign_occupied_port_is_not_taken_over(self):
        with patch.object(runner, "healthy", return_value=False), \
                patch.object(runner, "port_used", return_value=True), \
                patch.object(runner.subprocess, "Popen") as spawn:
            self.assertEqual(runner.launch(entry())["result"], "port_occupied_or_not_ready")
            spawn.assert_not_called()

    def test_external_producer_script_cannot_be_registered_as_monitor(self):
        item = entry()
        item["startup"]["script"] = "../earnings/session_provider/vpn_hub/server.py"
        with self.assertRaises(ValueError):
            runner.validate(item)

    def test_concurrent_startup_is_locked(self):
        runner.own("state").mkdir(exist_ok=True)
        with runner.StartupLock() as first:
            with runner.StartupLock() as second:
                self.assertTrue(first)
                self.assertFalse(second)

    def test_call_runs_registry_pass_in_wmi_created_runner(self):
        fresh = {"at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(), "launch": "outside_caller_job",
                 "results": []}
        with patch.object(runner, "start_outside_job", return_value=4242) as create, \
                patch.object(runner, "wait_exit", return_value=True) as wait, \
                patch.object(runner, "last_report", return_value=fresh), patch.object(runner, "start_all") as in_place:
            self.assertEqual(runner.main([]), fresh)
        command, cwd = create.call_args.args
        self.assertEqual((command[0], command[-1], cwd), (runner.PYTHONW, runner.DETACHED, runner.PROJECT))
        self.assertEqual(wait.call_args.args[0], 4242)
        in_place.assert_not_called()

    def test_stale_report_is_not_returned_as_this_pass(self):
        stale = {"at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), "results": []}
        with patch.object(runner, "start_outside_job", return_value=4242), \
                patch.object(runner, "wait_exit", return_value=False), \
                patch.object(runner, "last_report", return_value=stale):
            self.assertIsNone(runner.main([]))

    def test_detached_runner_starts_monitors_itself(self):
        with patch.object(runner, "start_outside_job") as create, \
                patch.object(runner, "start_all", return_value={"ok": 1}) as in_place:
            self.assertEqual(runner.main([runner.DETACHED]), {"ok": 1})
        create.assert_not_called()
        in_place.assert_called_once_with({"launch": "outside_caller_job"})

    def test_wmi_failure_starts_in_place_and_says_so(self):
        with patch.object(runner, "start_outside_job", side_effect=OSError("Win32_Process.Create failed: 9")), \
                patch.object(runner, "start_all", return_value={}) as in_place:
            runner.main([])
        context = in_place.call_args.args[0]
        self.assertEqual(context["launch"], "caller_job")
        self.assertIn("Win32_Process.Create failed", context["detach_error"])

    def test_every_pass_is_journaled_even_without_a_report(self):
        # N8: three sign-ins after 06.12.2026 left neither a report nor any other trace.
        stale = {"at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), "results": []}
        with patch.object(runner, "start_outside_job", return_value=4242), \
                patch.object(runner, "wait_exit", return_value=False), \
                patch.object(runner, "last_report", return_value=stale):
            runner.main([])
        begin, missing = self.journal()
        self.assertEqual((begin["event"], begin["pass"]), ("begin", "caller"))
        self.assertEqual((missing["event"], missing["outside_pid"], missing["outside_ended"]),
                         ("no_report", 4242, False))

    def test_report_goes_to_the_journal_and_the_last_start(self):
        with patch.object(runner, "enabled_entries", return_value=[]):
            report = runner.main([runner.DETACHED])
        self.assertEqual(runner.last_report(), report)
        begin, line = self.journal()
        self.assertEqual((begin["event"], begin["pass"]), ("begin", "outside_caller_job"))
        self.assertEqual((line["at"], line["launch"], line["results"]), (report["at"], "outside_caller_job", []))

    def test_a_pass_that_finds_the_lock_taken_says_so(self):
        runner.own("state").mkdir()
        runner.own("logs").mkdir()
        with runner.StartupLock():
            self.assertIsNone(runner.start_all({"launch": "outside_caller_job"}))
        self.assertEqual([(e["event"], e["launch"]) for e in self.journal()], [("lock_busy", "outside_caller_job")])

    def test_a_crash_is_journaled_before_it_propagates(self):
        with patch.object(runner, "relaunch", side_effect=RuntimeError("boom")), \
                patch.object(runner.sys, "argv", ["runner.py"]):
            with self.assertRaises(RuntimeError):
                runner.run()
        crash = self.journal()[-1]
        self.assertEqual(crash["event"], "crash")
        self.assertIn("RuntimeError: boom", crash["error"])

    @unittest.skipUnless(sys.platform == "win32", "Windows job objects")
    def test_wmi_process_is_outside_the_callers_job(self):
        # Popen children stay in the caller's job (how db-growth ended with the Claude app on 06.12.2026).
        # The interpreter running the tests: the shared runner.PYTHON exists only on the prototype's PC.
        sleeper = [sys.executable, "-X", "utf8", "-B", "-I", "-c", "import time; time.sleep(60)"]
        child = subprocess.Popen(sleeper, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        detached = None
        try:
            detached = runner.start_outside_job(sleeper, ROOT)
            members = own_job_pids()
            if members is None:
                self.skipTest("this test process is not in a job object")
            self.assertIn(child.pid, members)
            self.assertNotIn(detached, members)
            self.assertFalse(runner.wait_exit(detached, 0))
        finally:
            child.kill()
            child.wait(10)
            if detached:
                terminate(detached)


if __name__ == "__main__":
    unittest.main()
