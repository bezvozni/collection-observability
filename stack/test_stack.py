"""stack/compose.yaml as Compose normalizes it (`docker compose config`): no container starts (D-036)."""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "earnings/fl-parsing/grafana-demo"))
from boards.public import PAGES  # noqa: E402

IMAGES = {
    "door": "nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de",
    "funnel": "tailscale/tailscale:stable@sha256:72c1e19e0aedca96b8533bbb0b4368564410ff20b17e53b804eb6c1f04a31be4",
    "alloy": "grafana/alloy:v1.22.0@sha256:9acc2529bc1edb7f5b2bd801dd8334ebc80c158e3a9e5526ecd7c9a273d43189",
    "loki": "grafana/loki:3.7.11@sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e",
    "prometheus": "prom/prometheus:v3.16.0@sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06",
    "tempo": "grafana/tempo:3.1.1@sha256:64e2fbd56d9c2b3412a4b430a58ea59e91a670b1e75f920a0c702213ad145044",
}
PORTS = {"alloy": {4318, 12345}, "loki": {3100}, "prometheus": {9090}, "tempo": {3200}, "door": {8080},
         "funnel": set()}
PUBLISHED = {"door": {8891}}  # where the port on the PC is another one
DATA = {"alloy": "/var/lib/alloy/data", "loki": "/loki", "prometheus": "/prometheus", "tempo": "/var/tempo", "funnel": "/var/lib/tailscale"}


class StackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("docker"):
            raise unittest.SkipTest("docker CLI is not installed")
        result = subprocess.run(["docker", "compose", "-f", str(HERE / "compose.yaml"), "config", "--format", "json"],
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.config = json.loads(result.stdout)
        cls.services = cls.config["services"]
        cls.content = {name: item["content"] for name, item in cls.config["configs"].items()}

    def test_project_images_and_restart(self):
        self.assertEqual(self.config["name"], "collection-observability")  # D-070: named after the repository
        self.assertEqual({name: s["image"] for name, s in self.services.items()}, IMAGES)
        for service in self.services.values():
            self.assertEqual(service["restart"], "unless-stopped")
            self.assertEqual(service["pull_policy"], "never")

    def test_ports_are_published_on_loopback_only(self):
        for name, service in self.services.items():
            ports = service.get("ports", [])
            self.assertLessEqual({p["host_ip"] for p in ports}, {"127.0.0.1"}, name)
            self.assertEqual({p["target"] for p in ports}, PORTS[name])
            self.assertEqual({int(p["published"]) for p in ports}, PUBLISHED.get(name, PORTS[name]))

    def test_no_container_refers_to_a_host_path(self):
        # The project folder may be renamed: data in named volumes, configs copied in from inline content.
        for name, service in self.services.items():
            self.assertEqual([(v["type"], v["target"]) for v in service.get("volumes", [])],
                             [("volume", DATA[name])] if name in DATA else [])
            self.assertEqual([c["source"] for c in service["configs"]], [name])
        # D-070: the volumes keep the names, and the data, of the project's first name.
        self.assertEqual({v["name"] for v in self.config["volumes"].values()},
                         {"telemetry_alloy", "telemetry_loki", "telemetry_prometheus", "telemetry_tempo", "telemetry_funnel"})
        for name, item in self.config["configs"].items():
            self.assertEqual(set(item) - {"name"}, {"content"}, name)
        text = (HERE / "compose.yaml").read_text(encoding="utf-8")
        self.assertNotIn("$", text.replace("$$", ""), "Compose would interpolate it")

    def test_retention(self):
        command = self.services["prometheus"]["command"]
        self.assertIn("--web.enable-otlp-receiver", command)
        self.assertIn("--storage.tsdb.path=/prometheus", command)
        # Prometheus 3.16 deprecates the --storage.tsdb.retention.* flags in favour of the config file.
        self.assertFalse([flag for flag in command if "retention" in flag])
        # D-059: the stack keeps under 5 GB; metrics 30 days or 3 GB, logs 90 days, traces 3 days.
        self.assertRegex(self.content["prometheus"], r"(?m)^    retention:\n      time: 30d\n      size: 3GB$")
        loki = self.content["loki"]
        for line in ("retention_period: 2160h","retention_enabled: true", "delete_request_store: filesystem"):
            self.assertRegex(loki, r"(?m)^\s+" + re.escape(line) + "$")

    def test_loki_settings_for_otlp_and_drilldown(self):
        loki = self.content["loki"]
        for line in ("allow_structured_metadata: true", "volume_enabled: true", "discover_log_levels: true",
                     "ignore_defaults: true", "- action: index_label", "schema: v13", "reporting_enabled: false"):
            self.assertRegex(loki, r"(?m)^\s+" + re.escape(line) + "$")
        self.assertRegex(loki, r"(?m)^pattern_ingester:\n  enabled: true$")
        labels = re.search(r"attributes:\n((?:\s+- .+\n)+)", loki).group(1)
        self.assertEqual(re.findall(r"- (\S+)", labels), ["service.name", "service.namespace"])

    def test_loki_grpc_messages_fit_large_results(self):
        # D-039: 5000 lines of about 3 KB (15 MB) passed the 4 MiB server default and ended in 504.
        server = re.search(r"(?m)^server:\n((?:  .+\n)+)", self.content["loki"]).group(1)
        for key in ("grpc_server_max_recv_msg_size", "grpc_server_max_send_msg_size"):
            self.assertRegex(server, r"(?m)^  " + key + r": 104857600$")

    def test_prometheus_settings_for_otlp(self):
        prometheus = self.content["prometheus"]
        self.assertRegex(prometheus, r"(?m)^\s+out_of_order_time_window: 30m$")
        self.assertRegex(prometheus, r"(?m)^otlp:\n  promote_resource_attributes:\n    - service\.name$")
        self.assertEqual(set(re.findall(r"targets: \[(\S+)\]", prometheus)), {"localhost:9090", "loki:3100", "alloy:12345"})

    def test_alloy_pipeline(self):
        command = self.services["alloy"]["command"]
        for flag in ("--server.http.listen-addr=0.0.0.0:12345", "--storage.path=/var/lib/alloy/data", "--disable-reporting"):
            self.assertIn(flag, command)
        alloy = self.content["alloy"]
        self.assertIn('endpoint = "0.0.0.0:4318"', alloy)
        self.assertIn('timeout = "200ms"', alloy)
        self.assertIn('endpoint = "http://loki:3100/otlp"', alloy)
        self.assertIn('endpoint = "http://prometheus:9090/api/v1/otlp"', alloy)
        self.assertIn("logs    = [otelcol.exporter.otlphttp.loki.input]", alloy)
        self.assertIn("metrics = [otelcol.exporter.otlphttp.prometheus.input]", alloy)

    def test_traces_reach_tempo(self):
        # D-046: Alloy batches traces into Tempo inside the stack network; Tempo's metrics generator writes
        # the service graph and span metrics to Prometheus, which accepts remote write and exemplars.
        alloy = self.content["alloy"]
        self.assertIn("traces  = [otelcol.processor.batch.kit.input]", alloy)
        self.assertIn("traces  = [otelcol.exporter.otlphttp.tempo.input]", alloy)
        self.assertIn('endpoint = "http://tempo:4318"', alloy)
        self.assertEqual(self.services["tempo"]["command"], ["-target=all", "-config.file=/etc/tempo/config.yaml"])
        tempo = self.content["tempo"]
        self.assertRegex(tempo, r"(?m)^\s+endpoint: 0\.0\.0\.0:4318$")
        self.assertRegex(tempo, r"(?m)^\s+- url: http://prometheus:9090/api/v1/write$")
        self.assertRegex(tempo, r"(?m)^\s+processors: \[service-graphs, span-metrics\]$")
        self.assertRegex(tempo, r"(?m)^backend_worker:\n  compaction:\n    block_retention: 72h$")
        self.assertRegex(tempo, r"(?m)^backend_scheduler:\n  provider:\n    compaction:\n      compaction:\n"
                                r"        block_retention: 72h$")
        self.assertRegex(tempo, r"(?m)^usage_report:\n  reporting_enabled: false$")
        command = self.services["prometheus"]["command"]
        self.assertIn("--web.enable-remote-write-receiver", command)
        self.assertIn("--enable-feature=exemplar-storage", command)

    def test_guests_get_only_the_public_pages(self):
        # D-074: Grafana's anonymous viewer may run any query, so nginx passes a list of addresses and refuses the rest.
        door = self.content["door"].replace("$$", "$")
        for page in PAGES:
            self.assertIn(f'/public-dashboards/{page.token} "{page.title}";', door)
            self.assertRegex(door, rf"location = {re.escape(page.path)}\s+{{ return 302 /public-dashboards/{page.token}; }}")
        self.assertIn(f"0{{31}}[1-{len(PAGES)}]", door)
        self.assertEqual(set(re.findall(r"proxy_pass (\S+);", door)), {"http://grafana$uri"})  # without the guest's query
        self.assertRegex(door, r"location / {\n\s+access_log [^\n]+\n\s+return 404;")
        self.assertIn("proxy_pass_request_headers off;", door)
        self.assertEqual(door.count("listen "), 1)
        # Grafana's page names the files of its databases: each folder of the sources is cut out.
        sources = HERE.parent / "earnings/fl-parsing/grafana-demo/provisioning/datasources/sqlite.yaml"
        folders = {path.rsplit("/", 1)[0] + "/" for path in re.findall(r"path: (D:\S+)", sources.read_text("utf-8"))}
        self.assertEqual(folders, {f for f in re.findall(r'sub_filter "([^"]+)" ""', door) if f.startswith("D:")})
        # Funnel lets in to nginx alone, and the visits go to Loki under a name of their own.
        funnel = json.loads(self.content["funnel"].replace("$$", "$"))
        self.assertEqual([h["Proxy"] for w in funnel["Web"].values() for h in w["Handlers"].values()], ["http://door:8080"])
        self.assertIn('service_name = "door"', self.content["alloy"])


if __name__ == "__main__":
    unittest.main()
