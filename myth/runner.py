"""No network, database connection or bot keys in this container."""

import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time

SPOOL = pathlib.Path(os.getenv("SPOOL", "/jobs"))
BASE = pathlib.Path(__file__).resolve().parent


def execute(data):
    opts = (
        {"user": 10002, "group": 10002, "extra_groups": []} if os.geteuid() == 0 else {}
    )
    with tempfile.TemporaryFile() as output:
        p = subprocess.Popen(
            [sys.executable, "-I", "-B", str(BASE / "worker.py")],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.DEVNULL,
            env={"LANG": "C.UTF-8"},
            cwd="/tmp",
            start_new_session=True,
            **opts,
        )
        try:
            p.communicate(data, timeout=3)
            if p.returncode:
                raise ValueError
            output.seek(0)
            result = json.loads(output.read(196608))
            if not isinstance(result, dict):
                raise TypeError
            return result
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            return {"error": "插件执行超时"}
        except (OSError, ValueError, TypeError, RecursionError):
            return {"error": "插件输出无效或超出限制"}


def main():
    beat = 0
    while True:
        if time.monotonic() >= beat:
            (SPOOL / "alive").touch()
            beat = time.monotonic() + 2
        for job in SPOOL.glob("*.job"):
            try:
                data = job.read_bytes()
                job.unlink()
                if time.time() - json.loads(data)["stamp"] > 6:
                    continue
                result = execute(data)
                tmp = job.with_suffix(".tmp")
                tmp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False))
                tmp.replace(job.with_suffix(".out"))
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                RecursionError,
                subprocess.SubprocessError,
            ) as ex:
                print("插件任务异常", type(ex).__name__, file=sys.stderr)
        for f in SPOOL.glob("*.out"):
            try:
                if time.time() - f.stat().st_mtime > 60:
                    f.unlink(missing_ok=True)
            except OSError:
                pass
        time.sleep(0.035)


if __name__ == "__main__":
    main()
