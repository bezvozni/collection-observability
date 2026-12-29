"""Checks the pinned images and lets each of them validate its own inline config (D-036).

Run after editing stack/compose.yaml: python -X utf8 -B stack/check_configs.py
Needs the images already pulled. Starts only throwaway containers without network
(`docker run --rm --network none`); the stack itself is not touched.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKS = {
    # service: (file name, path in the container, entrypoint, arguments)
    "loki": ("loki.yaml", "/etc/loki/config.yaml", None, ["-verify-config", "-config.file=/etc/loki/config.yaml"]),
    "alloy": ("config.alloy", "/etc/alloy/config.alloy", None, ["validate", "/etc/alloy/config.alloy"]),
    "prometheus": ("prometheus.yml", "/etc/prometheus/prometheus.yml", "/bin/promtool",
                   ["check", "config", "/etc/prometheus/prometheus.yml"]),
    "tempo": ("tempo.yaml", "/etc/tempo/config.yaml", None,
              ["-target=all", "-config.file=/etc/tempo/config.yaml", "-config.verify=true"]),
    "door": ("nginx.conf", "/etc/nginx/nginx.conf", "nginx", ["-t"]),
}


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def main():
    result = run("docker", "compose", "-f", str(HERE / "compose.yaml"), "config", "--format", "json")
    if result.returncode:
        print(result.stderr)
        return 1
    config = json.loads(result.stdout)
    failures = 0
    with tempfile.TemporaryDirectory() as folder:
        for service, (name, target, entrypoint, arguments) in CHECKS.items():
            image = config["services"][service]["image"]
            pinned = image.split("@", 1)[1]
            digests = run("docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image)
            present = digests.returncode == 0 and any(d.endswith("@" + pinned) for d in json.loads(digests.stdout))
            if not present:
                print(f"FAIL {service}: image {image} is not pulled")
                failures += 1
                continue
            path = Path(folder) / name
            path.write_text(config["configs"][service]["content"].replace("$$", "$"), encoding="utf-8", newline="\n")
            command = ["docker", "run", "--rm", "--network", "none", "-v", f"{path}:{target}:ro"]
            command += ["--add-host", "alloy:127.0.0.1", "--add-host", "host.docker.internal:127.0.0.1"]
            command += ["--entrypoint", entrypoint] if entrypoint else []
            checked = run(*command, image, *arguments)
            output = (checked.stdout + checked.stderr).strip().splitlines()
            print(("ok  " if checked.returncode == 0 else "FAIL") + f" {service}: {output[-1] if output else ''}")
            failures += checked.returncode != 0
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
