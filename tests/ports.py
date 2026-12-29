"""Exercise install.sh without starting containers or touching a real .env."""

import json
import os
import pty
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKER = """#!/usr/bin/env bash
set -e
case "$1 $2" in
  'compose version'|'info ') exit 0 ;;
  'volume inspect') exit 1;;
  'compose port') echo "${MAPPING:-}";;
  'ps --format') echo "${PUBLISHED:-}";;
  'compose --env-file')
    if [[ -n ${COMPOSE_BIN:-} ]]; then shift; "$COMPOSE_BIN" "$@"; fi;;
  'compose up')
    printf '%s' "$PORT" > selected
    exit "${UP_STATUS:-0}";;
  'compose exec') exit 1;;
  *) exit 70;;
esac
"""


class PortTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        for file in ("install.sh", "compose.yaml"):
            shutil.copy(ROOT / file, self.path / file)
        docker = self.path / "docker"
        docker.write_text(DOCKER)
        docker.chmod(0o755)
        self.env = self.path / ".env"

    def invoke(self, *args, status=0, answers=None, **extra):
        env = dict(os.environ)
        for name in ("PORT", "BIND", "COMPOSE_FILE", "COMPOSE_PROJECT_NAME"):
            env.pop(name, None)
        env.update(extra, PATH=f"{self.path}:{env['PATH']}")
        stdin = subprocess.DEVNULL
        if answers is not None:
            master, stdin = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, stdin)
            os.write(master, answers.encode())
        p = subprocess.run(
            ["bash", "install.sh", *args],
            cwd=self.path,
            env=env,
            stdin=stdin,
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
        self.assertEqual(p.returncode, status, p.stderr)
        if not status:
            self.assertIn(
                "PORT=" + (self.path / "selected").read_text() + "\n",
                self.env.read_text(),
            )
        return p

    def test_interactive_and_upgrade(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            busy = listener.getsockname()[1]
            self.invoke("--port", str(busy), status=2)
            self.assertFalse(self.env.exists())
            with socket.socket() as other:
                other.bind(("127.0.0.1", 0))
                chosen = other.getsockname()[1]
            self.invoke(answers=f"70000\n{busy}\n{chosen}\n")
            self.assertIn(f"PORT={chosen}\n", self.env.read_text())
            self.invoke("--port", str(busy), MAPPING=f"127.0.0.1:{busy}")
            self.invoke(MAPPING=f"127.0.0.1:{busy}")
            self.assertIn(f"PORT={busy}\n", self.env.read_text())

    def test_change_and_failure(self):
        self.invoke("--port", "9090")
        with self.env.open("a") as f:
            f.write("SECURE_COOKIE=1\n# preserve\n")
        old = self.env.read_bytes()
        self.invoke("--port", "9091", status=2, PUBLISHED="0.0.0.0:9091->80/tcp")
        self.invoke("--port", "9091", status=37, UP_STATUS="37")
        self.assertEqual(old, self.env.read_bytes())
        self.invoke(PORT="9092")
        self.invoke()
        expected = old.replace(b"PORT=9090\n", b"") + b"PORT=9092\n"
        self.assertEqual(expected, self.env.read_bytes())
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)

    def test_default_and_mapping(self):
        self.invoke(answers="\n")
        self.assertIn("PORT=8080\n", self.env.read_text())
        self.invoke("--port=19090")
        if os.environ.get("COMPOSE_BIN"):
            data = subprocess.check_output(
                [os.environ["COMPOSE_BIN"], "config", "--format", "json"],
                cwd=self.path,
                env={k: v for k, v in os.environ.items() if k not in ("PORT", "BIND")},
            )
            ports = json.loads(data)["services"]["app"]["ports"]
            self.assertEqual(len(ports), 1)
            self.assertEqual(ports[0]["host_ip"], "127.0.0.1")
            self.assertEqual(int(ports[0]["published"]), 19090)
            self.assertEqual(ports[0]["target"], 8080)

    def test_invalid(self):
        for value in ("0", "65536", "-1", "", "12.3", "90xx", "1 2"):
            self.invoke("--port", value, status=2)
        self.assertFalse(self.env.exists())


if __name__ == "__main__":
    unittest.main()
