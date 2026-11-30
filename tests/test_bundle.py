"""Статическая проверка комплекта после сборки без запуска повышенного EXE."""
from pathlib import Path
import sys
from xml.etree import ElementTree

import pytest


def test_windows_bundle():
    if sys.platform != "win32":
        pytest.skip("PE-комплект проверяется после сборки на Windows")
    import pefile
    from PyInstaller.archive.readers import CArchiveReader
    root = Path(__file__).resolve().parents[1]
    kit = root / "dist/WorkstationSetup"
    exe = kit / "WorkstationSetup.exe"
    if not exe.exists():
        pytest.skip("Сначала соберите dist/WorkstationSetup для статической проверки")
    with pefile.PE(str(exe)) as pe:
        assert pe.FILE_HEADER.Machine == 0x8664
        assert pe.OPTIONAL_HEADER.Subsystem == 2  # IMAGE_SUBSYSTEM_WINDOWS_GUI
        resources = next(e for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == 24)
        data = resources.directory.entries[0].directory.entries[0].data.struct
        xml = ElementTree.fromstring(pe.get_data(data.OffsetToData, data.Size))
        assert xml.find(".//{*}requestedExecutionLevel").attrib["level"] == "requireAdministrator"
    archive = CArchiveReader(str(exe)).open_embedded_archive("PYZ.pyz")
    for module in ("ui.window", "core.executor", "modules.applications.sources", "modules.printers",
                   "modules.driver_package", "modules.system.timezone", "modules.system.time_sync"):
        assert "workstation_setup." + module in archive.toc
    assert (kit / "_internal/python312.dll").is_file()
    assert list((kit / "_internal").rglob("qwindows.dll"))
    assert not (kit / "_internal/configs").exists()
    for name in ("applications.toml", "printers.toml", "system.toml"):
        assert (kit / "configs" / name).is_file()
    assert all((kit / "resources" / name).is_dir() for name in ("drivers", "installers"))
    assert (kit / "README.md").is_file()
