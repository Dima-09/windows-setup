# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import shutil

root = Path(SPECPATH)
name = "WorkstationSetup"
output = Path(DISTPATH) / name
assets = root / "src/workstation_setup/ui/assets"

analysis = Analysis([str(root / "main.py")], pathex=[str(root / "src")], binaries=[],
                    datas=[(str(assets), "workstation_setup/ui/assets")],
                    hiddenimports=[], excludes=["tkinter"])
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, [], exclude_binaries=True, name=name,
          console=False, uac_admin=True, upx=False, icon=str(assets / "vdeploy.ico"))
bundle = COLLECT(exe, analysis.binaries, analysis.datas, name=name, upx=False)
(output / "configs").mkdir()
for config in ("applications.toml", "printers.toml", "system.toml"):
    shutil.copy2(root / "configs" / config, output / "configs" / config)
for folder in ("installers", "drivers"):
    (output / "resources" / folder).mkdir(parents=True)
(output / "scripts" / "system").mkdir(parents=True)
(output / "scripts" / "scanners").mkdir()
for script in ("timezone.ps1", "time_sync.ps1"):
    shutil.copy2(root / "scripts" / "system" / script, output / "scripts" / "system" / script)
shutil.copy2(root / "README.md", output / "README.md")
