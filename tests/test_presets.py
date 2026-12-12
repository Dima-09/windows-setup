import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from workstation_setup.core.config import SetupError
from workstation_setup.core.preset_store import load_presets, save_presets
from workstation_setup.core.presets import Preset, merge_presets


@pytest.fixture
def preset():
    return Preset(
        uuid4(),
        "Отдел",
        "Для оператора",
        frozenset({("applications", "a"), ("printers", "a")}),
    )


def test_portable_roundtrip(tmp_path, monkeypatch, preset):
    root = tmp_path / "Комплект 1"
    root.mkdir()
    path = root / "presets.json"
    monkeypatch.chdir(tmp_path)
    assert load_presets(path, missing_ok=True) == ()
    assert not path.exists()
    with pytest.raises(SetupError):
        load_presets(path)
    save_presets(path, (preset,))
    assert json.loads(path.read_bytes()) == {
        "schema_version": 1,
        "presets": [
            {
                "id": str(preset.id),
                "name": preset.name,
                "description": preset.description,
                "tasks": [
                    {"module": "applications", "id": "a"},
                    {"module": "printers", "id": "a"},
                ],
            }
        ],
    }
    moved = root.rename(tmp_path / "Комплект 2")
    assert load_presets(moved / path.name) == (preset,)


def test_duplicate_and_import_conflicts(preset):
    copy = preset.duplicate({preset.name.casefold()})
    assert copy.id != preset.id and copy.name == "Отдел (2)"
    assert copy.tasks == preset.tasks and copy.description == preset.description
    assert merge_presets((preset,), (preset,)) == (preset,)
    edited = replace(preset, description="Импорт")
    conflicting_name = replace(copy, name="ОТДЕЛ")
    local, imported, another = merge_presets((preset,), (edited, conflicting_name))
    assert local == preset
    assert imported.id != local.id and imported.description == "Импорт"
    assert another.id == conflicting_name.id
    assert len({p.name.casefold() for p in (local, imported, another)}) == 3


@pytest.mark.parametrize(
    "raw",
    [
        b"broken",
        b"\xff",
        b"[]",
        b'{"schema_version":1,"schema_version":1,"presets":[]}',
        b'{"schema_version":true,"presets":[]}',
        b'{"schema_version":2,"presets":[]}',
        b'{"schema_version":1,"presets":[],"command":"bad"}',
        b'{"schema_version":1,"presets":[false]}',
    ],
)
def test_bad_file_is_never_an_empty_catalog(tmp_path, raw):
    path = tmp_path / "presets.json"
    path.write_bytes(raw)
    with pytest.raises(SetupError):
        load_presets(path, missing_ok=True)
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    "patch",
    [
        {"id": "broken"},
        {"name": "  "},
        {"description": 0},
        {"script": "test.ps1"},
        {"tasks": ["applications:a"]},
        {"tasks": [{"module": "system", "id": "a", "args": []}]},
        {"tasks": [{"module": "system", "id": "C:/test.ps1"}]},
        {"tasks": [{"module": "system", "id": "a"}] * 2},
    ],
)
def test_invalid_import_record(tmp_path, patch, preset):
    path = tmp_path / "import.json"
    save_presets(path, (preset,))
    data = json.loads(path.read_bytes())
    data["presets"][0].update(patch)
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SetupError):
        load_presets(path)


def test_atomic_replace_failure(tmp_path, preset, monkeypatch):
    path = tmp_path / "presets.json"
    save_presets(path, (preset,))

    def deny(source, target):
        assert source.parent == target.parent == tmp_path
        assert load_presets(source) == ()
        raise PermissionError

    monkeypatch.setattr(Path, "replace", deny)
    with pytest.raises(SetupError, match="Не удалось сохранить"):
        save_presets(path, ())
    assert load_presets(path) == (preset,)
    assert list(tmp_path.iterdir()) == [path]
