"""Offline acceptance check for the local native distribution."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from build import ROOT
from desktop import APP, TARGET, VERSION, WINDOWS, digest, launcher, validate


def run_launcher(directory, label, command, env):
    name, expected = launcher(label, command)
    if (directory / name).read_bytes() != expected:
        raise ValueError(f"损坏的入口 {name}")
    args = ["cmd.exe", "/d", "/c", name] if WINDOWS else ["./" + name]
    subprocess.run(args, cwd=directory, input=b"\r\n", check=True, env=env, timeout=180)


def check():
    dist = ROOT / "dist"
    data = json.loads((dist / f"latest-{TARGET}.json").read_bytes())
    validate(data)
    archive = dist / f"bookgate-{VERSION}-{TARGET}.zip"
    if data["version"] != VERSION or digest(archive) != data["sha256"]:
        raise ValueError("版本或压缩包摘要不符")
    with tempfile.TemporaryDirectory(prefix="中文 路径 ") as tmp:
        directory = Path(tmp)
        home = directory / "我的 Bookgate"
        env = dict(os.environ, BOOKGATE_HOME=str(home), BOOKGATE_NO_UPDATE="1")
        with zipfile.ZipFile(archive) as package:
            name, _ = launcher("安装", "install")
            for member in (APP, name):
                path = Path(package.extract(member, directory))
                path.chmod(package.getinfo(member).external_attr >> 16)
        run_launcher(directory, "安装", "install", env)
        run_launcher(home, "自检", "verify", env)
        store = home / ".desktop"
        binary = store / (store / "current").read_text().strip() / APP
        if digest(binary) != digest(directory / APP):
            raise ValueError("已安装程序与包内容不一致")
        for command in ("find", "wizard", "translate", "notes"):
            subprocess.run([str(binary), command, "--help"], cwd=home, env=env,
                           stdout=subprocess.DEVNULL, check=True, timeout=60)
    print(f"PASS {VERSION} {TARGET}")


if __name__ == "__main__":
    check()
