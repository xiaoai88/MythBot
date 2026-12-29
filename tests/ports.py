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
  'compose ps') exit 0;;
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
        for file in ("install.sh", "compose.yaml", "manage.py", "cleanup.sh"):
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

    def test_restart_after_tcp_close(self):
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            self.invoke("--port", str(port), status=2)
            with socket.create_connection(listener.getsockname()) as client:
                conn, _ = listener.accept()
                conn.close()
                self.assertEqual(client.recv(1), b"")
        self.invoke("--port", str(port))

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
        self.assertEqual(
            sorted(old.replace(b"PORT=9090", b"PORT=9092").splitlines()),
            sorted(self.env.read_bytes().splitlines()),
        )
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
            services = json.loads(data)["services"]
            self.assertEqual(set(services), {"app", "runner"})
            self.assertEqual(services["app"]["network_mode"], "host")
            self.assertEqual(services["app"]["environment"]["PORT"], "19090")

    def test_missing_redis(self):
        with socket.socket() as blocked:
            blocked.bind(("127.0.0.1", 0))
            p = self.invoke("--redis-port", str(blocked.getsockname()[1]), status=1)
            self.assertIn("宝塔", p.stderr)
            self.assertFalse(self.env.exists())
            self.assertFalse((self.path / "selected").exists())

    def test_old_partial_install(self):
        self.env.write_text(
            "DB_ROOT=old\nCACHE_PASSWORD=old\nDB_PASSWORD=old\nSETUP_TOKEN=keep\nMASTER_KEY="
            + "ab" * 32
            + "\nPORT=8081\nBIND=127.0.0.1\n"
        )
        self.invoke()
        self.assertNotIn("old", self.env.read_text())
        self.assertIn("SETUP_TOKEN=keep", self.env.read_text())
        self.assertIn("PORT=8081", self.env.read_text())
        (self.path / ".env.backup").write_text("keep")
        (self.path / ".env.mythbot.123456").touch()
        subprocess.run(["bash", "cleanup.sh"], cwd=self.path, check=True)
        self.assertTrue((self.path / ".env.backup").exists())
        self.assertFalse((self.path / ".env.mythbot.123456").exists())
        self.assertTrue(self.env.exists())

    def test_invalid(self):
        for value in ("0", "65536", "-1", "", "12.3", "90xx", "1 2"):
            self.invoke("--port", value, status=2)
        self.assertFalse(self.env.exists())


if __name__ == "__main__":
    unittest.main()
