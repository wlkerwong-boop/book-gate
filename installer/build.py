"""Build a native one-file Bookgate and a deterministic ZIP envelope."""
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import tomli

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from desktop import APP, TARGET, VERSION, digest, launcher, validate


def build():
    os.chdir(ROOT)
    version = tomli.loads(Path("pyproject.toml").read_text("utf-8"))["project"]["version"]
    if version != VERSION:
        raise ValueError("pyproject.toml 与 bookgate.__version__ 不一致")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--onefile",
        "--python-option=X utf8", "--noupx", "--log-level=WARN", "--specpath=build", "--paths=.",
        "--name=Bookgate", "installer/desktop.py",
    ], check=True, env=dict(os.environ, PYTHONHASHSEED="0"))
    out = Path("dist")
    binary = out / APP
    name, script = launcher("安装", "install")
    archive = out / f"bookgate-{version}-{TARGET}.zip"
    with zipfile.ZipFile(archive, "w") as package:
        for filename, data in [(APP, binary.read_bytes()), (name, script),
                               ("LICENSE", Path("LICENSE").read_bytes())]:
            entry = zipfile.ZipInfo(filename)
            entry.create_system = 3
            entry.external_attr = 0o100755 << 16
            package.writestr(entry, data)
    manifest = dict(schema=1, version=version, target=TARGET, sha256=digest(archive))
    validate(manifest)
    metadata = out / f"latest-{TARGET}.json"
    metadata.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(archive, metadata)


if __name__ == "__main__":
    build()
