"""Exercise updates with an in-memory release, without GitHub or a frozen runtime."""
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from installer import desktop as app


@pytest.fixture
def release(tmp_path, monkeypatch):
    store = tmp_path / ".desktop"
    current = store / "current"
    old = store / "old" / app.APP
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    current.write_text("old\n")
    monkeypatch.setattr(app, "HOME", tmp_path)
    monkeypatch.setattr(app, "STORE", store)
    monkeypatch.setattr(app, "CURRENT", current)
    monkeypatch.setattr(sys, "executable", str(old))
    monkeypatch.setattr(app, "VERSION", "1.9.0")
    for label, command in app.ENTRIES.items():
        name, script = app.launcher(label, command)
        app.atomic_write(tmp_path / name, script)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(app.APP, b"new")
    data = dict(schema=1, version="1.10.0", target=app.TARGET,
                sha256=hashlib.sha256(buf.getvalue()).hexdigest())

    def download(url, output, limit, timeout):
        if url.endswith(".json"):
            output.write(json.dumps(data).encode())
        else:
            assert url == f"{app.SOURCE}/download/v1.10.0/bookgate-1.10.0-{app.TARGET}.zip"
            output.write(buf.getvalue())

    monkeypatch.setattr(app, "download", download)
    return data


@pytest.mark.parametrize("change", [
    {"schema": True}, {"version": "../1"}, {"target": "other"}, {"sha256": "x"},
    {"url": "https://example.org"}, {"version": "1.9.0"}, {"version": "1.8.9"},
    {"sha256": "0" * 64},
])
def test_invalid_update_keeps_old(release, change):
    with pytest.raises(ValueError):
        app.apply_update({**release, **change})
    assert app.CURRENT.read_text().strip() == "old"


def test_failed_probe_keeps_old(release, monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "probe")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        app.apply_update(release)
    assert app.CURRENT.read_text().strip() == "old"
    assert set(app.STORE.iterdir()) == {app.CURRENT, app.STORE / "old"}


def test_confirm_and_check_once_per_day(release, monkeypatch):
    def probe(args, **kwargs):
        assert args[1:] == ["probe", "1.10.0"]
        assert Path(args[0]).read_bytes() == b"new"
        assert app.CURRENT.read_text().strip() == "old"

    monkeypatch.delenv("BOOKGATE_NO_UPDATE", raising=False)
    monkeypatch.setattr(subprocess, "run", probe)
    answers = iter(["n", "y"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    app.update(automatic=True)
    app.update(automatic=True)
    assert app.CURRENT.read_text().strip() == "old"
    app.update()
    active = app.STORE / app.CURRENT.read_text().strip()
    assert (active / app.APP).read_bytes() == b"new"
    assert Path(sys.executable).read_bytes() == b"old"
