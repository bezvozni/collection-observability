import ctypes
import io
import json
import socket
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from ctypes import wintypes
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import runner  # noqa: E402
import move_state  # noqa: E402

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
        # The runner writes only under its state root: here a temporary one, not the real one outside the code.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # A temp folder may come as a short 8.3 name (C:\Users\RUNNER~1 on GitHub): own() resolves it.
        moved = patch.object(runner, "STATE_ROOT", Path(folder.name) / "startup")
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

    def test_state_is_outside_the_code(self):
        # Issue #6, D-069: a deploy moves the run copy to another commit; the state must not be in it.
        self.assertEqual(runner.DATA.name, "collection-observability.data")
        self.assertFalse(runner.DATA.resolve().is_relative_to(runner.PROJECT.resolve()))
        with self.assertRaises(ValueError):
            runner.own("../outside")

    def test_monitor_output_goes_to_the_state_root(self):
        process = unittest.mock.Mock(pid=7, returncode=None)
        process.poll.return_value = None
        with patch.object(runner, "healthy", side_effect=[False, True]), \
                patch.object(runner, "port_used", return_value=False), \
                patch.object(runner.subprocess, "Popen", return_value=process) as spawn:
            self.assertEqual(runner.launch(entry())["result"], "started")
        self.assertEqual(spawn.call_args.kwargs["cwd"], runner.PROJECT / "earnings/fl-parsing/grafana-demo")
        for stream in ("stdout", "stderr"):
            self.assertTrue(runner.own(f"logs/grafana.{stream}.log").is_file(), stream)

    def test_monitor_id_must_be_a_plain_name(self):
        item = entry()
        item["id"] = "../grafana"
        with self.assertRaises(ValueError):
            runner.validate(item)

    def test_external_producer_script_cannot_be_registered_as_monitor(self):
        item = entry()
        item["startup"]["script"] = "../earnings/session_provider/vpn_hub/server.py"
        with self.assertRaises(ValueError):
            runner.validate(item)

    def test_concurrent_startup_is_locked(self):
        runner.own("state").mkdir(parents=True, exist_ok=True)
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
        runner.own("state").mkdir(parents=True)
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



class MoveStateTests(unittest.TestCase):
    """startup/move_state.py: the state of a copy goes to DATA once, by rename, or not at all (issue #6)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project, self.data = Path(folder.name) / "code", Path(folder.name) / "data"
        demo = self.project / "earnings/fl-parsing/grafana-demo"
        for name, text in {"state/data/grafana.db": "db", "state/runtime/bin/grafana.exe": "exe",
                           "logs/autostart.stdout.log": "out", "logs/autostart.stderr.log": ""}.items():
            (demo / name).parent.mkdir(parents=True, exist_ok=True)
            (demo / name).write_text(text, encoding="utf-8")
        for name in ("startup/state/last-start.json", "startup/logs/startup.jsonl"):
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text("{}", encoding="utf-8")
        self.pairs = move_state.moves(self.project, self.data)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        self.free_port = listener.getsockname()[1]  # bound, not listening: nothing answers there

    def run_main(self, *argv, port=None):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            code = move_state.main(list(argv), self.pairs, self.free_port if port is None else port)
        return code, json.loads(out.getvalue())

    def test_plan_moves_nothing(self):
        code, report = self.run_main()
        self.assertEqual((code, report["apply"]), (0, False))
        self.assertEqual(len(report["moves"]), 5)
        self.assertTrue((self.project / "earnings/fl-parsing/grafana-demo/state/data/grafana.db").exists())
        self.assertFalse(self.data.exists())

    def test_apply_moves_everything_and_compares(self):
        code, report = self.run_main("--apply")
        self.assertEqual((code, report["same"]), (0, True))
        self.assertEqual((self.data / "grafana/data/grafana.db").read_text(encoding="utf-8"), "db")
        self.assertEqual((self.data / "startup/logs/grafana.stdout.log").read_text(encoding="utf-8"), "out")
        self.assertTrue((self.data / "startup/logs/startup.jsonl").exists())
        self.assertTrue((self.data / "startup/state/last-start.json").exists())
        self.assertFalse((self.project / "earnings/fl-parsing/grafana-demo/state").exists())
        self.assertEqual(self.run_main("--apply")[0], 2, "a second run has nothing to move")

    def test_back_returns_everything_to_the_copy(self):
        self.assertEqual(self.run_main("--back", "--apply")[0], 2, "nothing in DATA yet")
        self.assertEqual(self.run_main("--apply")[0], 0)
        code, report = self.run_main("--back", "--apply")
        self.assertEqual((code, report["back"], report["same"]), (0, True, True))
        demo = self.project / "earnings/fl-parsing/grafana-demo"
        self.assertEqual((demo / "state/data/grafana.db").read_text(encoding="utf-8"), "db")
        self.assertEqual((demo / "logs/autostart.stdout.log").read_text(encoding="utf-8"), "out")
        self.assertTrue((self.project / "startup/logs/startup.jsonl").exists())
        self.assertTrue((self.project / "startup/state/last-start.json").exists())
        self.assertFalse((self.project / "startup/logs/grafana.stdout.log").exists(), "the log went back to grafana-demo")
        self.assertFalse((self.data / "grafana").exists() or (self.data / "startup/logs").exists())

    def test_existing_target_is_not_merged(self):
        (self.data / "grafana").mkdir(parents=True)
        code, report = self.run_main("--apply")
        self.assertEqual(code, 2)
        self.assertIn(str(self.data / "grafana"), report["targets"])
        self.assertTrue((self.project / "startup/state/last-start.json").exists(), "nothing moved")

    def test_running_grafana_is_not_moved(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            code, report = self.run_main("--apply", port=server.getsockname()[1])
        self.assertEqual(code, 2)
        self.assertIn("manage.py stop", report["refused"])
        self.assertFalse(self.data.exists())

    def test_real_targets_are_outside_the_code(self):
        for source, target in move_state.moves():
            self.assertTrue(source.is_relative_to(runner.PROJECT), source)
            self.assertTrue(target.is_relative_to(runner.DATA), target)

if __name__ == "__main__":
    unittest.main()
