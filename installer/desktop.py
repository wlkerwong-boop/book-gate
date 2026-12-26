"""Native bundle entry point. The pip CLI has no update or install side effects."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile


from bookgate import __version__ as VERSION, cli, selftest, wizard

WINDOWS = os.name == "nt"
APP = "Bookgate.exe" if WINDOWS else "Bookgate"
SYSTEM = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
ARCH = platform.machine().lower().replace("amd64", "x86_64")
TARGET = f"{SYSTEM}-{ARCH}"
HOME = Path(wizard.HOME).resolve()
STORE = HOME / ".desktop"
CURRENT = STORE / "current"
SOURCE = "https://github.com/wlkerwong-boop/book-gate/releases"
LIMIT = 256 * 1024 * 1024
ENTRIES = {"找书": "find", "开始翻译": "wizard", "读书笔记": "notes",
           "自检": "verify", "检查更新": "update"}


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("版本应为 X.Y.Z")
    return tuple(map(int, value.split(".")))


def validate(data):
    if (not isinstance(data, dict) or set(data) != {"schema", "version", "target", "sha256"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or data["target"] != TARGET or not isinstance(data["sha256"], str)
            or not re.fullmatch("[0-9a-f]{64}", data["sha256"])):
        raise ValueError("更新清单格式或平台错误")
    return version_tuple(data["version"])


def launcher(label, command):
    installing = command == "install"
    if WINDOWS:
        prefix = "" if installing else 'set /p "release="<".desktop\\current"\n'
        path = APP if installing else f".desktop\\%release%\\{APP}"
        script = ('@echo off\nchcp 65001 >nul\nsetlocal DisableDelayedExpansion\n'
                  'cd /d "%~dp0" || exit /b 1\n' + prefix +
                  f'"%~dp0{path}" {command}\nset "result=%errorlevel%"\npause\nexit /b %result%\n')
        return label + ".bat", script.replace("\n", "\r\n").encode("ascii")
    path = APP if installing else f'.desktop/$(cat .desktop/current)/{APP}'
    script = ('#!/bin/bash\ncd "$(dirname "$0")" || exit 1\n'
              f'"./{path}" {command}\nresult=$?\nread -r -p "按回车关闭…" _\nexit "$result"\n')
    return label + ".command", script.encode()


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        temp.chmod(0o755)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def check_launchers():
    for label, command in ENTRIES.items():
        name, expected = launcher(label, command)
        path = HOME / name
        if path.read_bytes() != expected or not os.access(path, os.X_OK):
            raise ValueError(f"入口损坏：{name}")


def verify(expected, active=True):
    import fitz
    from PIL import Image

    binary = Path(sys.executable).resolve()
    if active:
        check_launchers()
        if STORE / CURRENT.read_text().strip() / APP != binary:
            raise ValueError("当前版本指针错误")
    receipt = json.loads((binary.parent / "receipt.json").read_bytes())
    validate(receipt)
    if VERSION != expected or receipt["version"] != VERSION or receipt["sha256"] != digest(binary):
        raise ValueError("安装文件校验失败或版本不符")
    if not all(map(callable, [cli.main, wizard.main, fitz.open, Image.open])):
        raise ValueError("入口或依赖不可用")
    if selftest.run():
        raise RuntimeError("离线自检失败")
    print(f"Bookgate {VERSION} {TARGET} 安装完整")


def activate(source, version, initial=False):
    version_tuple(version)
    STORE.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=version + "-", dir=STORE))
    try:
        binary = folder / APP
        shutil.copyfile(source, binary)
        binary.chmod(0o755)
        checksum = digest(source)
        if digest(binary) != checksum:
            raise ValueError("复制校验失败")
        receipt = dict(schema=1, version=version, target=TARGET, sha256=checksum)
        (folder / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
        subprocess.run([str(binary), "probe", version], check=True, timeout=120,
                       env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
        if initial:
            for label, command in ENTRIES.items():
                name, data = launcher(label, command)
                atomic_write(HOME / name, data)
        check_launchers()
        if not initial and CURRENT.read_text().strip() != Path(sys.executable).resolve().parent.name:
            raise RuntimeError("当前版本已改变，请重新检查更新")
        atomic_write(CURRENT, (folder.name + "\n").encode())
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    print(f"已安装 {version}，下次从 {HOME} 双击入口使用。")


def download(url, output, limit, timeout):
    import certifi

    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(url, timeout=timeout, context=context) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("更新源需要 HTTPS")
        while block := response.read(1024 * 128):
            limit -= len(block)
            if limit < 0:
                raise ValueError("下载超出大小限制")
            output.write(block)


def apply_update(data):
    if validate(data) <= version_tuple(VERSION):
        raise ValueError("拒绝相同或更旧的版本")
    version = data["version"]
    url = f"{SOURCE}/download/v{version}/bookgate-{version}-{TARGET}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "update.zip"
        with archive.open("wb") as output:
            download(url, output, LIMIT, 60)
        if digest(archive) != data["sha256"]:
            raise ValueError("更新包 SHA-256 不符")
        candidate = Path(tmp) / APP
        with zipfile.ZipFile(archive) as package:
            if package.namelist().count(APP) != 1 or package.getinfo(APP).file_size > LIMIT:
                raise ValueError("更新包内容错误")
            with package.open(APP) as src, candidate.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        activate(candidate, version)


def update(automatic=False):
    from io import BytesIO

    stamp = STORE / "last-check"
    if automatic:
        if os.getenv("BOOKGATE_NO_UPDATE") == "1":
            return
        if stamp.exists() and time.time() - stamp.stat().st_mtime < 86400:
            return
        stamp.touch()
    buffer = BytesIO()
    download(f"{SOURCE}/latest/download/latest-{TARGET}.json", buffer, 4096, 4)
    data = json.loads(buffer.getvalue())
    if validate(data) > version_tuple(VERSION):
        if input(f"发现新版 {data['version']}，下载并安装？[y/N] ").lower() == "y":
            apply_update(data)
    elif not automatic:
        print(f"当前版本 {VERSION}，没有更新。")


def main(args):
    import certifi

    wizard._console_utf8()
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    if args == ["install"]:
        activate(Path(sys.executable), VERSION, initial=True)
    elif args == ["verify"]:
        verify(VERSION)
    elif args[:1] == ["probe"]:
        verify(args[1], active=False)
    elif args == ["update"]:
        update()
    else:
        if len(args) == 1 and args[0] in ("find", "wizard", "notes") and sys.stdin.isatty():
            try:
                update(automatic=True)
            except Exception as exc:
                print(f"更新检查未完成，继续使用当前版本：{exc}")
        return cli.main(args)


if __name__ == "__main__":
    if not getattr(sys, "frozen", False):
        sys.exit("请运行打包后的程序")
    try:
        sys.exit(main(sys.argv[1:]) or 0)
    except Exception as exc:
        sys.exit(f"操作失败：{exc}")
