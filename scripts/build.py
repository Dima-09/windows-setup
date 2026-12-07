"""Собрать переносимый комплект в dist/WorkstationSetup."""
from pathlib import Path
import subprocess
import sys


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "build.spec"],
        cwd=root, check=True, shell=False,
    )
    print(root / "dist" / "WorkstationSetup")
