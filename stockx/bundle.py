"""The online version: the same Python code, running in the visitor's browser with Pyodide.

`python -m stockx.bundle dist` writes it as plain files that any web host can serve.
"""
import io
import shutil
import sys
import zipfile
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@cache
def code():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted([*(ROOT / "stockx").glob("*.py"), *(ROOT / "my_strategies").glob("*.py")]):
            z.writestr(zipfile.ZipInfo(f.relative_to(ROOT).as_posix()), f.read_bytes(), zipfile.ZIP_DEFLATED)
    return out.getvalue()


def index():
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    here = '<script src="app.js"></script>'
    assert here in page
    return page.replace(here, '<script src="browser.js"></script>\n' + here).encode()


def extra(path):
    """The two files that exist only online, as (bytes, type), or None."""
    return {"/": lambda: (index(), "text/html"), "/index.html": lambda: (index(), "text/html"),
            "/code.zip": lambda: (code(), "application/zip")}.get(path, lambda: None)()


def write(out):
    shutil.copytree(ROOT / "web", out, dirs_exist_ok=True)
    (out / "index.html").write_bytes(index())
    (out / "code.zip").write_bytes(code())


if __name__ == "__main__":
    write(Path(sys.argv[1]))
