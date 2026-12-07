"""Статическая проверка комплекта после сборки без запуска повышенного EXE."""
from pathlib import Path
import os
import sys
from xml.etree import ElementTree

import pytest


def test_windows_bundle():
    if sys.platform != "win32":
        pytest.skip("PE-комплект проверяется после сборки на Windows")
    import pefile
    from PyInstaller.archive.readers import CArchiveReader
    root = Path(__file__).resolve().parents[1]
    selected = os.environ.get("WORKSTATION_SETUP_BUNDLE")
    candidates = list((root / "dist").glob("**/WorkstationSetup/WorkstationSetup.exe"))
    if not selected and not candidates:
        pytest.skip("Сначала соберите комплект на Windows")
    kit = Path(selected) if selected else max(candidates, key=lambda path: path.stat().st_mtime_ns).parent
    exe = kit / "WorkstationSetup.exe"
    assert exe.is_file()
    with pefile.PE(str(exe)) as pe:
        assert pe.FILE_HEADER.Machine == 0x8664
        assert pe.OPTIONAL_HEADER.Subsystem == 2  # IMAGE_SUBSYSTEM_WINDOWS_GUI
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
    assert not (kit / "_internal/configs").exists()
    assert not (kit / "_internal/scripts").exists()
    files = ("scripts/system/timezone.ps1", "scripts/system/time_sync.ps1")
    assert {p.relative_to(kit).as_posix() for p in (kit / "scripts").rglob("*") if p.is_file()} == set(files)
    assert (kit / "scripts/scanners").is_dir()
    for filename in (*files, "README.md", "configs/applications.toml", "configs/printers.toml", "configs/system.toml"):
        assert (kit / filename).read_bytes() == (root / filename).read_bytes()
    assert all((kit / "resources" / name).is_dir() for name in ("drivers", "installers"))
    assert not any(path.is_file() for path in (kit / "resources").rglob("*"))
