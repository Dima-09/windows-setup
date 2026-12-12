"""Декоративные поверхности и вертикальные вкладки со штатным управлением Qt."""
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPixmap, QPolygon, QRegion
from PySide6.QtWidgets import (
    QCheckBox, QSizePolicy, QStyle, QStyleOptionButton, QStylePainter, QTabBar, QTabWidget, QWidget,
)

from .theme import ACCENT, ASSETS, BACKGROUND, BORDER, MUTED, RAIL, SILVER, TEXT, icon


class Backdrop(QWidget):
    def __init__(self, header: QWidget):
        super().__init__()
        self.header = header
        self.texture = QPixmap(str(ASSETS / "brushed.png"))
        self.logo = icon("logo.svg")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(BACKGROUND))
        height, width = self.header.height(), self.width()
        rail = QRect(0, height, RAIL, self.height() - height)
        top = QRect(0, 0, width, height)
        steel = QLinearGradient(0, 0, 0, height)
        steel.setColorAt(0, QColor("#252C2F"))
        steel.setColorAt(1, QColor("#13181A"))
        painter.fillRect(top, steel)
        painter.fillRect(rail, QColor("#14191B"))

        # Шлифовка и скошенные кромки только за пределами рабочей области.
        painter.setRenderHint(QPainter.Antialiasing)
        for area in (top, rail):
            painter.save()
            painter.setClipRect(area)
            painter.setOpacity(.34)
            painter.drawTiledPixmap(area, self.texture)
            painter.setOpacity(1)
            cut = area.right() - (width // 6 if area == top else 0)
            y = area.bottom() - (0 if area == top else 86)
            reach = area.height() if area == top else min(RAIL, max(0, y - height - 182))
            if not reach:
                painter.restore()
                continue
            if area == rail:
                cut = reach
            band = QPolygon([QPoint(cut, y - reach), QPoint(cut - reach, y),
                             QPoint(cut - reach - 180, y), QPoint(cut, y - reach - 180)])
            sheen = QLinearGradient(cut - 115, y - reach - 115, cut, y - reach)
            sheen.setColorAt(0, QColor(120, 146, 154, 0))
            sheen.setColorAt(1, QColor(173, 190, 198, 42))
            painter.setBrush(sheen)
            painter.setPen(Qt.NoPen)
            painter.drawPolygon(band)
            painter.setClipRegion(QRegion(band), Qt.IntersectClip)
            painter.setOpacity(.55)
            painter.drawTiledPixmap(area, self.texture)
            painter.restore()
            painter.setPen(QColor("#657074"))
            painter.drawLine(band[0], band[1])
            painter.setPen(QColor("#080A0B"))
            painter.drawLine(band[0] + QPoint(1, 1), band[1] + QPoint(1, 1))
        painter.setPen(QColor(BORDER))
        painter.drawLine(0, height, width, height)
        painter.drawLine(RAIL - 1, height, RAIL - 1, self.height())
        painter.setPen(QColor(SILVER))
        painter.drawLine(RAIL - 1, 16, RAIL - 1, height - 16)
        size = min(height - 12, 88)
        self.logo.paint(painter, QRect((RAIL - size * 4 // 3) // 2, (height - size) // 2,
                                       size * 4 // 3, size))
        painter.end()


class Navigation(QTabBar):
    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setDrawBase(False)

    def tabSizeHint(self, index):
        return QSize(RAIL, max(54, self.fontMetrics().height() + 24))

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)

    def paintEvent(self, event):
        painter = QPainter(self)
        hovered = self.tabAt(self.mapFromGlobal(QCursor.pos())) if self.underMouse() else -1
        for index in range(self.count()):
            rect = self.tabRect(index).adjusted(0, 2, -1, -2)
            selected = index == self.currentIndex()
            if selected:
                gradient = QLinearGradient(0, 0, rect.width(), 0)
                gradient.setColorAt(0, QColor("#3D674B"))
                gradient.setColorAt(1, QColor("#253B32"))
                painter.fillRect(rect, gradient)
                painter.fillRect(0, rect.y(), 4, rect.height(), QColor("#8AC997"))
                painter.setPen(QColor("#557E63"))
                painter.drawLine(rect.topLeft(), rect.topRight())
            elif hovered == index and self.isEnabled():
                painter.fillRect(rect, QColor("#252D30"))
            painter.setPen(QColor("#557E63" if selected else BORDER))
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
            if selected and self.hasFocus():
                painter.setPen(QColor(ACCENT))
                painter.drawRect(rect.adjusted(4, 1, -2, -2))
            self.tabIcon(index).paint(painter, QRect(20, rect.center().y() - 12, 24, 24))
            text_area = rect.adjusted(58, 0, -8, 0)
            font = self.font()
            font.setBold(selected)
            painter.setFont(font)
            painter.setPen(QColor(TEXT if self.isEnabled() else MUTED))
            title = painter.fontMetrics().elidedText(self.tabText(index), Qt.ElideRight, text_area.width())
            painter.drawText(text_area, Qt.AlignVCenter | Qt.AlignLeft, title)
        painter.end()


class TaskTabs(QTabWidget):
    def __init__(self):
        super().__init__()
        self.setTabBar(Navigation())
        self.setTabPosition(QTabWidget.West)
        self.setDocumentMode(True)
        self.tabBar().setExpanding(False)


class TaskCheckBox(QCheckBox):
    """Переносим длинное название в пределах строки, оставляя видимым статус."""
    INDENT = 30
    FLAGS = Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap

    def __init__(self, title: str):
        super().__init__(title)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _wrap(self, width):
        area = QRect(0, 0, max(1, width - self.INDENT), 0)
        flags = self.FLAGS
        bounds = self.fontMetrics().boundingRect(area, flags, self.text())
        if bounds.width() > area.width():
            flags |= Qt.TextWrapAnywhere
            bounds = self.fontMetrics().boundingRect(area, flags, self.text())
        return flags, bounds.height()

    def heightForWidth(self, width):
        return max(24, self._wrap(width)[1] + 6)

    def paintEvent(self, event):
        if self.sizeHint().width() <= self.width():
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        painter.drawControl(QStyle.CE_CheckBox, option)
        painter.setPen(self.palette().windowText().color())
        painter.drawText(self.rect().adjusted(self.INDENT, 0, 0, 0), self._wrap(self.width())[0], self.text())
        painter.end()
