import contextlib
import json
import os
import resource
import sys

resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
resource.setrlimit(resource.RLIMIT_AS, (160 << 20, 160 << 20))
resource.setrlimit(resource.RLIMIT_FSIZE, (192 << 10, 192 << 10))
resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))
resource.setrlimit(resource.RLIMIT_NOFILE, (24, 24))


class Context:
    def __init__(self, data):
        self.event = data["event"]
        self.config = data["config"]
        self.storage = data["storage"]
        self.actions = []
        self.text = self.event.get("text", "")
        parts = self.text.lstrip("/").split()
        self.command = parts[0] if parts else ""
        self.args = parts[1:]

    def reply(self, content):
        self.actions.append(["reply", content])

    def log(self, message):
        self.actions.append(["log", str(message)])

    def recall(self):
        self.actions.append(["recall", ""])

    def mute(self, seconds):
        self.actions.append(["mute", seconds])

    def flag(self, reason):
        self.actions.append(["flag", str(reason)])

    def manage(self, action, target, seconds=600, request_id=""):
        self.actions.append(
            [
                "manage",
                {
                    "action": action,
                    "target": target,
                    "seconds": seconds,
                    "request_id": request_id,
                },
            ]
        )


def run():
    data = json.load(sys.stdin)
    c = Context(data)
    ns = {"__name__": "plugin"}
    with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
        exec(compile(data["source"], "plugin.py", "exec"), ns)  # noqa: S102 - isolated plugin entry point
        if not callable(ns.get("handle")):
            raise TypeError("缺少 handle(ctx)")
        if not data.get("validate"):
            ns["handle"](c)
    return {"actions": c.actions, "storage": c.storage}


try:
    print(json.dumps(run(), ensure_ascii=False, allow_nan=False))
except Exception as exc:  # noqa: BLE001 - convert plugin errors to the runner protocol
    print(
        json.dumps(
            {"error": type(exc).__name__ + " " + str(exc)[:160]}, ensure_ascii=False
        )
    )
