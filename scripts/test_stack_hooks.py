"""Offline tests of the telemetry deploy hooks: a loopback HTTP server stands in for the stack."""
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import deploy
import stack_hooks as hooks

GRAFANA = hooks.GRAFANA


class Plan(unittest.TestCase):
    def test_same_commit_recreates_stack_and_restarts_grafana(self):
        # The first deploy into a new run copy and an explicit redeploy: everything moves to this copy.
        self.assertEqual(hooks.plan("a", "a", []), {"recreate_stack": True, "restart_grafana": True})

    def test_compose_change_recreates_only_the_stack(self):
        self.assertEqual(hooks.plan("a", "b", ["stack/compose.yaml", "stack/README.md"]),
                         {"recreate_stack": True, "restart_grafana": False})

    def test_grafana_start_files_restart_grafana(self):
        for path in (f"{GRAFANA}/grafana.ini", f"{GRAFANA}/provisioning/datasources/sqlite.yaml",
                     f"{GRAFANA}/manage.py"):
            with self.subTest(path=path):
                self.assertEqual(hooks.plan("a", "b", [path]), {"recreate_stack": False, "restart_grafana": True})

    def test_dashboards_and_docs_restart_nothing(self):
        # Provisioning rereads dashboards every 10 s; code that only builds them does not run in Grafana.
        files = [f"{GRAFANA}/dashboards/now.json", f"{GRAFANA}/boards/now.py", "README.md",
                 f"{GRAFANA}/provisioning.md"]
        self.assertEqual(hooks.plan("a", "b", files), {"recreate_stack": False, "restart_grafana": False})


class Restart(unittest.TestCase):
    def ran(self, previous, target, changed, fail=None):
        seen = []

        def run(command):
            seen.append([str(c) for c in command])
            return 1 if fail and fail in seen[-1] else 0

        with mock.patch.object(hooks, "changed", return_value=changed), mock.patch.object(hooks, "run", run):
            code = hooks.restart({"DEPLOY_SHA": target, "DEPLOY_PREVIOUS": previous})
        return code, seen

    def test_switch_recreates_from_this_copy(self):
        code, seen = self.ran("a", "a", [])
        self.assertEqual(code, 0)
        self.assertEqual(seen[0][:2] + seen[0][3:], ["docker", "compose", str(hooks.ROOT / hooks.COMPOSE),
                                                     "up", "-d", "--force-recreate"])
        self.assertEqual([c[-1] for c in seen[1:3]], ["stop", "start"])
        self.assertTrue(all(c[-2] == str(hooks.ROOT / GRAFANA / "manage.py") for c in seen[1:3]))
        self.assertEqual([c[-1] for c in seen[3:]], [str(hooks.ROOT / GRAFANA / "publish.py")])

    def test_plain_up_when_nothing_of_the_stack_changed(self):
        code, seen = self.ran("a", "b", ["README.md"])
        self.assertEqual((code, len(seen)), (0, 2))  # and the public pages, which a new Grafana does not have
        self.assertNotIn("--force-recreate", seen[0])
        self.assertEqual(seen[0][-2:], ["up", "-d"])

    def test_stops_at_the_first_failure(self):
        code, seen = self.ran("a", "a", [], fail="stop")
        self.assertEqual(code, 1)
        self.assertEqual(seen[-1][-1], "stop")


class Stack(BaseHTTPRequestHandler):
    answers = {
        "/api/health": (200, '{"database": "ok", "version": "13.3.1"}'),
        "/grafana-db-down": (200, '{"database": "failing"}'),
        "/ready": (200, "ready"),
        "/-/ready": (200, "Prometheus Server is Ready."),
        "/starting": (503, "Ingester not ready: waiting for 15s after being ready"),
    }

    def do_GET(self):
        status, body = self.answers.get(self.path, (404, "not found"))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class Health(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Stack)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_every_service_ready(self):
        services = {"grafana": self.base + "/api/health", "loki": self.base + "/ready",
                    "prometheus": self.base + "/-/ready"}
        with mock.patch("builtins.print"):
            self.assertEqual(hooks.health(services), 0)

    def test_not_ready_service_and_grafana_without_database(self):
        self.assertEqual(hooks.probe("loki", self.base + "/starting"), {"ok": False, "status": 503})
        self.assertEqual(hooks.probe("grafana", self.base + "/grafana-db-down")["ok"], False)
        with mock.patch("builtins.print"):
            self.assertEqual(hooks.health({"loki": self.base + "/starting", "tempo": self.base + "/ready"}), 1)

    def test_closed_port_is_not_ready(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Stack) as closed:
            url = f"http://127.0.0.1:{closed.server_address[1]}/ready"
        self.assertFalse(hooks.probe("alloy", url, timeout=2)["ok"])

    def test_health_watches_the_whole_stack(self):
        self.assertEqual(set(hooks.SERVICES), {"grafana", "loki", "prometheus", "tempo", "alloy", "door"})
        self.assertTrue(all(url.startswith("http://127.0.0.1:") for url in hooks.SERVICES.values()))


class ExampleConfig(unittest.TestCase):
    def test_example_is_a_valid_deploy_config(self):
        path = Path(__file__).with_name("deploy.example.json")
        cfg = deploy.load(str(path))  # refuses a journal inside the run copy
        self.assertEqual(Path(cfg["run"]).parent.name, "collection-observability.run")  # worktrees.py: RUN or DRIFT
        self.assertEqual(Path(cfg["run"]).name, "prod")
        for hook, command in (("install", "check"), ("restart", "restart"), ("health", "health")):
            self.assertTrue(cfg[hook].endswith(f"scripts/stack_hooks.py {command}"), hook)
        self.assertFalse(Path(cfg["log"]).is_relative_to(Path(cfg["repo"])))

    def test_hook_suites_exist(self):
        for folder, pattern in hooks.SUITES:
            self.assertTrue(list((hooks.ROOT / folder).glob(pattern)), (folder, pattern))


if __name__ == "__main__":
    unittest.main()
