"""Собрать vdeploy.ico из гравировки шапки. Запуск: uv run --locked python scripts/render_icon.py."""
from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parents[1] / "src/workstation_setup/ui/assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(logo: QSvgRenderer, texture: QImage, size: int) -> bytes:
    # Вне панели металл виден только в пределах V. На малых размерах
    # осветляем дно гравировки для тёмной панели задач Windows.
    image = QImage(1024, 1024, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    view = logo.viewBoxF()
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    scale = image.width() / view.width()
    painter.scale(scale, scale)
    painter.translate(0, (view.width() - view.height()) / 2)
    logo.render(painter, "silhouette", logo.boundsOnElement("silhouette"))
    painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    steel = QLinearGradient(0, 0, 0, view.height())
    light = 100 + min(185, round(4900 / size))
    steel.setColorAt(0, QColor("#3c4345").lighter(light))
    steel.setColorAt(1, QColor("#2c3335").lighter(light))
    painter.fillRect(view, steel)
    painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    painter.setOpacity(.34)
    painter.fillRect(view, QBrush(texture))
    painter.setOpacity(1)
    painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
    logo.render(painter, view)
    painter.end()

    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).save(buffer, "PNG"):
        raise RuntimeError(f"Ошибка кодирования PNG {size}×{size}")
    return bytes(buffer.data())


def main() -> None:
    logo = QSvgRenderer(str(ASSETS / "logo.svg"))
    texture = QImage(str(ASSETS / "brushed.png"))
    if not logo.elementExists("silhouette") or texture.isNull():
        raise ValueError("Не найдены контур V или текстура панели")
    # ICONDIR, таблица ICONDIRENTRY и данные PNG. Нулевой размер означает 256.
    directory = bytearray(struct.pack("<HHH", 0, 1, len(SIZES)))
    offset = len(directory) + 16 * len(SIZES)
    data = bytearray()
    for size in SIZES:
        png = render(logo, texture, size)
        n = size % 256
        directory.extend(struct.pack("<BBBBHHII", n, n, 0, 0, 1, 32, len(png), offset + len(data)))
        data.extend(png)
    (ASSETS / "vdeploy.ico").write_bytes(directory + data)


if __name__ == "__main__":
    main()
