"""Create a bytecode-only server zipapp with stable paths and no credentials."""

import py_compile
import sys
import tempfile
import zipfile
from pathlib import Path

if sys.version_info[:2] != (3, 12):
    raise SystemExit("Use CPython 3.12")
Path("release").mkdir(exist_ok=True)
with (
    tempfile.TemporaryDirectory() as work,
    zipfile.ZipFile("release/mythbot.pyz", "w") as archive,
):
    for src in sorted(Path("myth").glob("*.py")):
        if src.name == "worker.py":
            continue
        name = "__main__.pyc" if src.name == "__main__.py" else src.as_posix() + "c"
        target = Path(work) / src.name
        py_compile.compile(
            str(src),
            str(target),
            src.as_posix(),
            doraise=True,
            invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
        )
        archive.writestr(
            zipfile.ZipInfo(name),
            target.read_bytes(),
            compress_type=zipfile.ZIP_DEFLATED,
        )
