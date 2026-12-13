"""Проверка пересборки на временной копии проекта без запуска повышенного EXE."""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
from xml.etree import ElementTree

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Сборка Windows PE требует Windows")
def test_windows_bundle(tmp_path):
    import pefile
    from PyInstaller.archive.readers import CArchiveReader
    root = Path(__file__).resolve().parents[1]
    project = tmp_path / "project"
    shutil.copytree(root / "src", project / "src", ignore=shutil.ignore_patterns("__pycache__"))
    for folder in ("configs", "scripts/system"):
        shutil.copytree(root / folder, project / folder)
    for filename in ("main.py", "build.spec", "README.md", "scripts/build.py"):
        shutil.copy2(root / filename, project / filename)

    kit = project / "dist" / "WorkstationSetup"
    (kit / "configs").mkdir(parents=True)
    (kit / "configs/system.toml").write_text("old config", encoding="utf-8")
    (kit / "obsolete.txt").touch()
    sibling = kit.parent / "other-build.txt"
    sibling.touch()
    subprocess.run(
        [sys.executable, str(project / "scripts/build.py")], cwd=tmp_path, check=True,
        env=dict(os.environ, PYINSTALLER_CONFIG_DIR=str(tmp_path / "cache")),
    )
    assert set(kit.parent.iterdir()) == {kit, sibling}
    assert not (kit / "obsolete.txt").exists()
    exe = kit / "WorkstationSetup.exe"
    assert exe.is_file()
    with pefile.PE(str(exe)) as pe:
        assert pe.FILE_HEADER.Machine == 0x8664
        assert pe.OPTIONAL_HEADER.Subsystem == 2  # IMAGE_SUBSYSTEM_WINDOWS_GUI
        icons = next(e for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == 14)
        group = icons.directory.entries[0].directory.entries[0].data.struct
        raw = pe.get_data(group.OffsetToData, group.Size)
        count = struct.unpack_from("<H", raw, 4)[0]
        assert [raw[6 + i * 14] or 256 for i in range(count)] == [16, 24, 32, 48, 64, 128, 256]
        ico = (project / "src/workstation_setup/ui/assets/vdeploy.ico").read_bytes()
        frames = next(e for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == 3)
        by_id = {e.id: e.directory.entries[0].data.struct for e in frames.directory.entries}
        for i in range(count):
            frame_id = struct.unpack_from("<H", raw, 6 + i * 14 + 12)[0]
            length, offset = struct.unpack_from("<II", ico, 6 + i * 16 + 8)
            frame = by_id[frame_id]
            assert pe.get_data(frame.OffsetToData, frame.Size) == ico[offset:offset + length]
        resources = next(e for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == 24)
        data = resources.directory.entries[0].directory.entries[0].data.struct
        xml = ElementTree.fromstring(pe.get_data(data.OffsetToData, data.Size))
        assert xml.find(".//{*}requestedExecutionLevel").attrib["level"] == "requireAdministrator"
    archive = CArchiveReader(str(exe)).open_embedded_archive("PYZ.pyz")
    for module in ("ui.window", "core.executor", "modules.applications.sources", "modules.printers",
                   "modules.driver_package", "modules.system", "core.scripts"):
        assert "workstation_setup." + module in archive.toc
    assert not any(name.startswith("workstation_setup.modules.system.") for name in archive.toc)
    assert (kit / "_internal/python312.dll").is_file()
    assert list((kit / "_internal").rglob("qwindows.dll"))
    assert list((kit / "_internal").rglob("qsvgicon.dll"))
    assert list((kit / "_internal").rglob("qico.dll"))
    assets = Path("workstation_setup/ui/assets")
    for source in (project / "src" / assets).iterdir():
        assert (kit / "_internal" / assets / source.name).read_bytes() == source.read_bytes()
    assert not (kit / "_internal/configs").exists()
    assert not (kit / "_internal/scripts").exists()
    files = ("scripts/system/timezone.ps1", "scripts/system/time_sync.ps1")
    assert {p.relative_to(kit).as_posix() for p in (kit / "scripts").rglob("*") if p.is_file()} == set(files)
    assert (kit / "scripts/scanners").is_dir()
    for filename in (*files, "README.md", "configs/applications.toml", "configs/printers.toml", "configs/system.toml"):
        assert (kit / filename).read_bytes() == (root / filename).read_bytes()
    assert all((kit / "resources" / name).is_dir() for name in ("drivers", "installers"))
    assert not any(path.is_file() for path in (kit / "resources").rglob("*"))
