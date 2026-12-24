"""Packs Python for the demo in the browser. Runs inside Pyodide, after the build has tried out the app there.

Pyodide and the packages come as source, and compiling that took more than half of the start-up time on every visit. So
the modules the app has loaded by now go in compiled. All the others stay as they are, in case something needs them.
"""
import shutil
import sys
from pathlib import Path
from py_compile import PycInvalidationMode, compile
from site import getsitepackages
from zipfile import ZIP_DEFLATED, ZipFile


def pack(folder: Path, installed_as: str) -> bytes:
    loaded = {getattr(module, "__file__", None) for module in list(sys.modules.values())}
    out, compiled = Path("/tmp/packed.zip"), "/tmp/compiled.pyc"
    with ZipFile(out, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for file in sorted(folder.rglob("*")):
            name = file.relative_to(folder)
            if f"{installed_as}/{name}" in loaded and file.suffix == ".py":
                compile(file, compiled, dfile=str(name), doraise=True, invalidation_mode=PycInvalidationMode.UNCHECKED_HASH)
                archive.write(compiled, name.with_suffix(".pyc"))
            elif file.suffix in (".py", ".so") or name.parts[0].endswith(".dist-info"):  # no headers or type stubs
                archive.write(file, name)
    return out.read_bytes()


def library() -> bytes:
    archive = next(path for path in sys.path if path.endswith(".zip"))
    shutil.unpack_archive(archive, "/tmp/library")
    return pack(Path("/tmp/library"), archive)


def packages() -> bytes:
    folder = getsitepackages()[0]
    return pack(Path(folder), folder)
