"""Pack a two-file plugin without importing its code."""

import argparse
import json
import re
import zipfile
from pathlib import Path

args = argparse.ArgumentParser(description="MythBot 插件打包")
args.add_argument("folder", type=Path)
folder = args.parse_args().folder
manifest = (folder / "manifest.json").read_bytes()
info = json.loads(manifest)
code = (folder / "plugin.py").read_bytes()
if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", info["id"]) or not re.fullmatch(
    r"\d+\.\d+\.\d+", info["version"]
):
    raise SystemExit("插件 ID 或版本无效")
if len(manifest) + len(code) > 131072:
    raise SystemExit("插件超过 128 KiB")
compile(code.decode("utf-8-sig"), "plugin.py", "exec")
target = Path(f"{info['id']}-{info['version']}.zip")
with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", manifest)
    z.writestr("plugin.py", code)
print(target)
