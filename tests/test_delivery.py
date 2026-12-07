import os
from pathlib import Path
import re
import pytest

from workstation_setup.core.config import load_catalog, SetupError
from workstation_setup.core.logger import session_logger
from workstation_setup.modules import applications, printers, system
from workstation_setup.modules.driver_package import check_catalog


def test_examples_match_all_schemas(tmp_path):
    root = Path(__file__).resolve().parents[1]
    blocks = re.findall(r"```toml\n(.*?)```", (root / "README.md").read_text(encoding="utf-8"), re.S)
    assert len(blocks) == 3
    for body, (group, parse, count) in zip(blocks, (("applications", applications.parse, 4),
                                                    ("printers", printers.parse, 1),
                                                    ("tasks", system.parse, 2)), strict=True):
        doc = tmp_path / f"{group}.toml"
        doc.write_text(body, encoding="utf-8")
        assert len(load_catalog(doc, group, parse, 2 if group == "tasks" else 1)) == count


def test_log_fallback(tmp_path, monkeypatch):
    root = tmp_path / "readonly"
    root.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "profile"))
    log, path = session_logger(root)
    try:
        assert path.parent == tmp_path / "profile/WorkstationSetup/logs"
        log.info("Проверка")
        assert "Проверка" in path.read_text(encoding="utf-8")
    finally:
        for handler in log.handlers:
            handler.close()


@pytest.mark.skipif(os.name != "nt", reason="Чтение тестового INF через Windows SetupAPI")
def test_package_catalog(tmp_path):
    inf = tmp_path / "driver.inf"
    inf.write_text('[Version]\nSignature="$Windows NT$"\nCatalogFile=generic.cat\nCatalogFile.ntamd64=x64.cat\n',
                   encoding="utf-16")
    (tmp_path / "generic.cat").touch()
    with pytest.raises(SetupError, match="x64.cat"):
        check_catalog(inf)
    (tmp_path / "x64.cat").touch()
    check_catalog(inf)
    inf.write_text('[Version]\nSignature="$Windows NT$"\nCatalogFile=generic.cat\n', encoding="utf-16")
    check_catalog(inf)
