from types import SimpleNamespace
from pathlib import Path

import pytest

from workstation_setup.core.config import Info, SetupError, load_catalog
from workstation_setup.core.paths import expand, external, inside, relative


def parse(row):
    return SimpleNamespace(info=Info.parse(row))


def test_catalog(tmp_path):
    path = tmp_path / "example.toml"
    for body in ("bad:", "schema_version=true", "schema_version=2", "schema_version=1\nunexpected=1"):
        path.write_text(body, encoding="utf-8")
        with pytest.raises(SetupError, match="example.toml"):
            load_catalog(path, "tasks", parse)
    row = '[[tasks]]\nid="a"\nname="Тест"\n'
    path.write_text("schema_version=1\n" + row * 2, encoding="utf-8")
    with pytest.raises(SetupError, match="повторяющийся"):
        load_catalog(path, "tasks", parse)
    path.write_text("schema_version=1\n" + row, encoding="utf-8")
    assert load_catalog(path, "tasks", parse)[0].info == Info("a", "Тест", False)


@pytest.mark.parametrize("bad", ["../other", "C:other", "C:/other", "//host/share/file", "/file", "file:data"])
def test_inner_paths(bad):
    with pytest.raises(SetupError):
        relative(bad)


def test_root_independent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path.parent)
    assert external(tmp_path, "путь с пробелом") == tmp_path / "путь с пробелом"
    assert inside(tmp_path, ".") == tmp_path
    assert expand("--p={source_root}", Path("A"), tmp_path) == f"--p={tmp_path}"
    with pytest.raises(SetupError):
        expand("{source_root.__class__}", tmp_path, tmp_path)


def test_junction_cannot_escape(tmp_path):
    import os
    import subprocess
    source = tmp_path / "source"
    source.mkdir()
    link = source / "outside"
    if os.name == "nt":
        subprocess.run(["cmd", "/d", "/c", "mklink", "/j", str(link), str(tmp_path)], check=True)
    else:
        link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(SetupError):
        inside(source, "outside/secret")
