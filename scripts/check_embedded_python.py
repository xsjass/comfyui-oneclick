"""Verify the portable-Python bootstrap used by the installer (safe, runs in a temp dir)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.downloader import download


def main():
    tmp = Path(tempfile.mkdtemp(prefix="embed_check_"))
    print(f"Workspace: {tmp}")
    try:
        zip_path = tmp / "embed.zip"
        print("Downloading embeddable Python...")
        download(config.EMBED_PYTHON_URL, zip_path)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(tmp)

        pth = next(tmp.glob("python*._pth"))
        lines = []
        for line in pth.read_text().splitlines():
            lines.append("import site" if line.strip() == "#import site" else line)
        if not any(l.strip().replace("/", "\\").lower() == "lib\\site-packages" for l in lines):
            lines.append("Lib\\site-packages")
        pth.write_text("\n".join(lines) + "\n")

        py = tmp / "python.exe"
        res = subprocess.run(
            [str(py), "-c", "import ssl, sqlite3, zlib; print('ssl:', ssl.OPENSSL_VERSION)"],
            capture_output=True,
            text=True,
        )
        print("stdlib check:", res.returncode, (res.stdout or res.stderr).strip())
        if res.returncode != 0:
            return 1

        get_pip = tmp / "get-pip.py"
        print("Bootstrapping pip...")
        download(config.GET_PIP_URL, get_pip)
        res = subprocess.run(
            [str(py), str(get_pip), "--no-warn-script-location"], capture_output=True, text=True
        )
        print("get-pip exit code:", res.returncode)
        if res.returncode != 0:
            print(res.stderr[-800:] if res.stderr else "")
            return 1

        res = subprocess.run([str(py), "-m", "pip", "--version"], capture_output=True, text=True)
        print("pip:", (res.stdout or res.stderr).strip())
        return 0 if res.returncode == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
