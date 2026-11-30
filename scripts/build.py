"""Собрать новый переносимый каталог в dist, сохранив существующие комплекты."""
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


def build(root: Path) -> Path:
    destination = root / "dist"
    if (destination / "WorkstationSetup").exists():
        destination /= uuid4().hex
    subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--distpath",
                    str(destination), str(root / "build.spec")], cwd=root, check=True, shell=False)
    return destination / "WorkstationSetup"


if __name__ == "__main__":
    print(build(Path(__file__).resolve().parents[1]))
