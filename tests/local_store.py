"""Check that a restart needs only the local files, original key and external Redis."""

import json
import os
import secrets
import tarfile
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from myth.store import Store, day


def test_local():
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(os.environ, DATA_DIR=tmp, MASTER_KEY=secrets.token_hex(32)),
    ):
        root = Path(tmp)
        (root / "legacy.json").write_text(
            json.dumps(
                {
                    "records": {
                        "admin": {"name": "legacy"},
                        "group:100:G": {"name": "测试群"},
                        "data:sample:1:g:id": {"counter": 2},
                    },
                    "totals": {day(): [30, 20, 1]},
                    "logs": [
                        {
                            "id": 1,
                            "kind": "系统",
                            "text": "旧日志",
                            "time": int(time.time()),
                        }
                    ],
                }
            )
        )
        db = Store()
        assert (root / ".imported").exists() and not (root / "legacy.json").exists()
        assert db.get("admin")["name"] == "legacy"
        assert db.logs()[0]["text"] == "旧日志"
        prior = db.get("admin")
        prior["name"] = "mutated"
        assert db.get("admin")["name"] == "legacy"
        db.put("bot:100", {"secret": db.seal("sensitive")})
        db.delete_prefix("data:sample:")
        db.count("hits")
        for i in range(120):
            db.log("检查", str(i) + "文" * 300)
        assert len(db.logs()) == 100 and len(db.logs(before=db.logs()[-1]["id"])) == 21
        job = {
            "t": "GROUP_MESSAGE_CREATE",
            "d": {"group_openid": "G", "id": "123", "content": "my-private-packet"},
        }
        db.enqueue("100", job)
        db.enqueue("100", job)
        assert len(db.pending) == 1
        assert "my-private-packet" not in db.pending[0].read_text()
        db.cleanup()
        db.close()
        db = Store()
        assert db.get("data:sample:1:g:id") is None
        assert db.stats()[-1][1:] == [30, 20, 2]
        assert db.items("group:")["100:G"]["name"] == "测试群"
        assert db.open(db.get("bot:100")["secret"]) == "sensitive"
        assert json.loads(db.open(db.claim()[1])) == job
        assert db.claim() is None
        db.close()
        with (
            tempfile.TemporaryDirectory() as target,
            patch.dict(os.environ, DATA_DIR=target),
        ):
            with tarfile.open(next((root / "snapshots").glob("*.tar.gz"))) as tar:
                tar.extractall(target, filter="data")
            restored = Store()
            assert restored.open(restored.get("bot:100")["secret"]) == "sensitive"
            assert restored.get("admin")["name"] == "legacy"
            restored.close()
    print(
        "PASS legacy import, encrypted queue, log pagination, restart and snapshot restore"
    )


if __name__ == "__main__":
    test_local()
