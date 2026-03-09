#!/usr/bin/env python3
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

if sys.platform == "win32":
    import ctypes

from PIL import Image, ImageDraw, ImageQt

try:
    from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGraphicsDropShadowEffect,
        QHBoxLayout,
        QLabel,
        QListView,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QSlider,
        QSplitter,
        QStatusBar,
        QToolButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:
    raise SystemExit(
        "PySide6 is required for the new GUI. Install it first, then run main.py again."
    ) from exc

try:
    from qfluentwidgets import Theme, setTheme

    HAS_QFLUENT = True
except ImportError:
    HAS_QFLUENT = False


SUPPORTED_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".webp")
THUMB_W = 220
THUMB_H = 144
GRID_THUMB_W = 150
GRID_THUMB_H = 150
HANDLE_SIZE = 12
EDGE_HIT_MARGIN = 10
MIN_SELECTION_SIZE = 24
WINDOWS_APP_ID = "damir.imagecropstudio.app"


def resource_path(*parts: str) -> Path:
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base_path.joinpath(*parts)


def app_icon() -> QIcon:
    return QIcon(str(resource_path("docs", "icon.ico")))


def configure_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    except Exception:
        pass


@dataclass
class CropSelection:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom


class ImageCropView(QWidget):
    selectionChanged = Signal(object)
    selectionFinalized = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(640, 420)
        self.setMouseTracking(True)
        self._pixmap: QPixmap | None = None
        self._image_size: tuple[int, int] | None = None
        self._image_rect = QRect()
        self._scaled_pixmap: QPixmap | None = None
        self._scaled_target_size: tuple[int, int] | None = None
        self._selection: CropSelection | None = None
        self._drag_mode: str | None = None
        self._press_point_img: QPoint | None = None
        self._press_selection: CropSelection | None = None

    def set_image(self, pixmap: QPixmap | None, image_size: tuple[int, int] | None) -> None:
        self._pixmap = pixmap
        self._image_size = image_size
        self._drag_mode = None
        self._press_point_img = None
        self._press_selection = None
        self._scaled_pixmap = None
        self._scaled_target_size = None
        self.unsetCursor()
        self.update()

    def set_selection(self, selection: CropSelection | None) -> None:
        self._selection = selection
        self._drag_mode = None
        self._press_point_img = None
        self._press_selection = None
        self.update()

    def clear(self) -> None:
        self._pixmap = None
        self._image_size = None
        self._image_rect = QRect()
        self._scaled_pixmap = None
        self._scaled_target_size = None
        self._selection = None
        self._drag_mode = None
        self._press_point_img = None
        self._press_selection = None
        self.unsetCursor()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#f8fafc"))

        card_rect = self.rect().adjusted(12, 12, -12, -12)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawRoundedRect(card_rect, 22, 22)

        if not self._pixmap or not self._image_size:
            painter.setPen(QColor("#6b7280"))
            painter.drawText(card_rect, Qt.AlignCenter, "Open a folder to start cropping")
            return

        inner = card_rect.adjusted(18, 18, -18, -18)
        scaled = self._get_scaled_pixmap(inner.size())
        x = inner.x() + (inner.width() - scaled.width()) // 2
        y = inner.y() + (inner.height() - scaled.height()) // 2
        self._image_rect = QRect(x, y, scaled.width(), scaled.height())
        painter.drawPixmap(self._image_rect, scaled)

        selection = self._selection
        if not selection:
            return

        display_rect = self._selection_to_display_rect(selection)
        self._paint_outside_overlay(painter, display_rect)

        painter.setPen(QPen(QColor("#2563eb"), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(display_rect)
        painter.setPen(QPen(QColor(255, 255, 255, 180), 1, Qt.DashLine))
        painter.drawRect(display_rect.adjusted(3, 3, -3, -3))

        painter.setPen(QPen(QColor(255, 255, 255, 105), 1))
        third_w = display_rect.width() / 3
        third_h = display_rect.height() / 3
        for index in (1, 2):
            x_pos = int(round(display_rect.left() + third_w * index))
            y_pos = int(round(display_rect.top() + third_h * index))
            painter.drawLine(x_pos, display_rect.top(), x_pos, display_rect.bottom())
            painter.drawLine(display_rect.left(), y_pos, display_rect.right(), y_pos)

        for handle_rect in self._handle_rects(display_rect).values():
            painter.setPen(QPen(QColor("#2563eb"), 1))
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(handle_rect)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or not self._pixmap or not self._image_size:
            return

        point = event.position().toPoint()
        if not self._image_rect.contains(point):
            return

        hit_mode = self._hit_test(point)
        image_point = self._display_to_image(point)
        if self._selection and hit_mode:
            self._drag_mode = hit_mode
            self._press_point_img = image_point
            self._press_selection = self._selection
            self.setCursor(self._cursor_for_mode(hit_mode))
            return

        self._drag_mode = "new"
        self._press_point_img = image_point
        self._press_selection = None
        self._selection = CropSelection(image_point.x(), image_point.y(), image_point.x() + 1, image_point.y() + 1)
        self.selectionChanged.emit(self._selection)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        if self._drag_mode and self._press_point_img:
            image_point = self._display_to_image(self._clamp_to_image_rect(point))
            selection = self._selection_from_drag(image_point)
            if selection:
                self._selection = selection
                self.selectionChanged.emit(selection)
                self.update()
            return

        if self._selection and self._image_rect.contains(point):
            hit_mode = self._hit_test(point)
            self.setCursor(self._cursor_for_mode(hit_mode))
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or not self._drag_mode:
            return

        point = self._clamp_to_image_rect(event.position().toPoint())
        if self._press_point_img:
            selection = self._selection_from_drag(self._display_to_image(point))
            if selection:
                self._selection = selection
                self.selectionChanged.emit(selection)
                self.selectionFinalized.emit(selection)

        self._drag_mode = None
        self._press_point_img = None
        self._press_selection = None
        self.unsetCursor()
        self.update()

    def _get_scaled_pixmap(self, available_size: QSize) -> QPixmap:
        if self._pixmap is None:
            return QPixmap()

        target = (max(1, available_size.width()), max(1, available_size.height()))
        if self._scaled_pixmap is None or self._scaled_target_size != target:
            self._scaled_pixmap = self._pixmap.scaled(
                available_size,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            self._scaled_target_size = target
        return self._scaled_pixmap

    def _selection_from_drag(self, current_img_point: QPoint) -> CropSelection | None:
        if not self._image_size or not self._press_point_img:
            return None

        img_w, img_h = self._image_size
        start = self._press_point_img
        mode = self._drag_mode or "new"

        if mode == "new":
            left = min(start.x(), current_img_point.x())
            right = max(start.x(), current_img_point.x())
            top = min(start.y(), current_img_point.y())
            bottom = max(start.y(), current_img_point.y())
            return self._normalize_selection(CropSelection(left, top, right, bottom), img_w, img_h)

        if not self._press_selection:
            return None

        original = self._press_selection
        dx = current_img_point.x() - start.x()
        dy = current_img_point.y() - start.y()

        if mode == "move":
            width = original.width
            height = original.height
            max_left = max(0, img_w - width)
            max_top = max(0, img_h - height)
            left = min(max(0, original.left + dx), max_left)
            top = min(max(0, original.top + dy), max_top)
            return CropSelection(left, top, left + width, top + height)

        left = original.left
        right = original.right
        top = original.top
        bottom = original.bottom

        if "left" in mode:
            left = original.left + dx
        if "right" in mode:
            right = original.right + dx
        if "top" in mode:
            top = original.top + dy
        if "bottom" in mode:
            bottom = original.bottom + dy

        return self._normalize_selection(CropSelection(left, top, right, bottom), img_w, img_h)

    def _normalize_selection(self, selection: CropSelection, img_w: int, img_h: int) -> CropSelection | None:
        left = min(selection.left, selection.right)
        right = max(selection.left, selection.right)
        top = min(selection.top, selection.bottom)
        bottom = max(selection.top, selection.bottom)

        left = max(0, min(left, img_w - MIN_SELECTION_SIZE))
        top = max(0, min(top, img_h - MIN_SELECTION_SIZE))
        right = max(left + MIN_SELECTION_SIZE, min(right, img_w))
        bottom = max(top + MIN_SELECTION_SIZE, min(bottom, img_h))

        if right <= left or bottom <= top:
            return None
        return CropSelection(left, top, right, bottom)

    def _selection_to_display_rect(self, selection: CropSelection) -> QRect:
        img_w, img_h = self._image_size or (1, 1)
        left = self._image_rect.x() + int(round(selection.left / img_w * self._image_rect.width()))
        top = self._image_rect.y() + int(round(selection.top / img_h * self._image_rect.height()))
        right = self._image_rect.x() + int(round(selection.right / img_w * self._image_rect.width()))
        bottom = self._image_rect.y() + int(round(selection.bottom / img_h * self._image_rect.height()))
        return QRect(left, top, max(HANDLE_SIZE, right - left), max(HANDLE_SIZE, bottom - top))

    def _paint_outside_overlay(self, painter: QPainter, display_rect: QRect) -> None:
        overlay = QColor(15, 23, 42, 96)
        image_rect = self._image_rect
        top_rect = QRect(image_rect.left(), image_rect.top(), image_rect.width(), max(0, display_rect.top() - image_rect.top()))
        left_rect = QRect(image_rect.left(), display_rect.top(), max(0, display_rect.left() - image_rect.left()), display_rect.height())
        right_rect = QRect(display_rect.right(), display_rect.top(), max(0, image_rect.right() - display_rect.right()), display_rect.height())
        bottom_rect = QRect(image_rect.left(), display_rect.bottom(), image_rect.width(), max(0, image_rect.bottom() - display_rect.bottom()))
        for rect in (top_rect, left_rect, right_rect, bottom_rect):
            if rect.width() > 0 and rect.height() > 0:
                painter.fillRect(rect, overlay)

    def _display_to_image(self, point: QPoint) -> QPoint:
        img_w, img_h = self._image_size or (1, 1)
        x = point.x() - self._image_rect.x()
        y = point.y() - self._image_rect.y()
        img_x = int(round(x / max(self._image_rect.width(), 1) * img_w))
        img_y = int(round(y / max(self._image_rect.height(), 1) * img_h))
        img_x = min(max(0, img_x), img_w)
        img_y = min(max(0, img_y), img_h)
        return QPoint(img_x, img_y)

    def _handle_rects(self, display_rect: QRect) -> dict[str, QRect]:
        half = HANDLE_SIZE // 2
        center_x = display_rect.left() + display_rect.width() // 2
        center_y = display_rect.top() + display_rect.height() // 2
        points = {
            "top-left": QPoint(display_rect.left(), display_rect.top()),
            "top": QPoint(center_x, display_rect.top()),
            "top-right": QPoint(display_rect.right(), display_rect.top()),
            "right": QPoint(display_rect.right(), center_y),
            "bottom-right": QPoint(display_rect.right(), display_rect.bottom()),
            "bottom": QPoint(center_x, display_rect.bottom()),
            "bottom-left": QPoint(display_rect.left(), display_rect.bottom()),
            "left": QPoint(display_rect.left(), center_y),
        }
        return {
            name: QRect(point.x() - half, point.y() - half, HANDLE_SIZE, HANDLE_SIZE)
            for name, point in points.items()
        }

    def _hit_test(self, point: QPoint) -> str | None:
        if not self._selection:
            return None

        display_rect = self._selection_to_display_rect(self._selection)
        for name, handle_rect in self._handle_rects(display_rect).items():
            if handle_rect.adjusted(-2, -2, 2, 2).contains(point):
                return name

        expanded = display_rect.adjusted(-EDGE_HIT_MARGIN, -EDGE_HIT_MARGIN, EDGE_HIT_MARGIN, EDGE_HIT_MARGIN)
        if not expanded.contains(point):
            return None

        near_left = abs(point.x() - display_rect.left()) <= EDGE_HIT_MARGIN
        near_right = abs(point.x() - display_rect.right()) <= EDGE_HIT_MARGIN
        near_top = abs(point.y() - display_rect.top()) <= EDGE_HIT_MARGIN
        near_bottom = abs(point.y() - display_rect.bottom()) <= EDGE_HIT_MARGIN

        if near_left and near_top:
            return "top-left"
        if near_right and near_top:
            return "top-right"
        if near_left and near_bottom:
            return "bottom-left"
        if near_right and near_bottom:
            return "bottom-right"
        if near_left:
            return "left"
        if near_right:
            return "right"
        if near_top:
            return "top"
        if near_bottom:
            return "bottom"
        if display_rect.contains(point):
            return "move"
        return None

    def _cursor_for_mode(self, mode: str | None):
        mapping = {
            "left": Qt.SizeHorCursor,
            "right": Qt.SizeHorCursor,
            "top": Qt.SizeVerCursor,
            "bottom": Qt.SizeVerCursor,
            "top-left": Qt.SizeFDiagCursor,
            "bottom-right": Qt.SizeFDiagCursor,
            "top-right": Qt.SizeBDiagCursor,
            "bottom-left": Qt.SizeBDiagCursor,
            "move": Qt.SizeAllCursor,
        }
        return mapping.get(mode, Qt.ArrowCursor)

    def _clamp_to_image_rect(self, point: QPoint) -> QPoint:
        if self._image_rect.isNull():
            return point
        x = min(max(point.x(), self._image_rect.left()), self._image_rect.right())
        y = min(max(point.y(), self._image_rect.top()), self._image_rect.bottom())
        return QPoint(x, y)

class BatchCropWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.folder: Path | None = None
        self.image_paths: list[Path] = []
        self.current_index = 0
        self.current_image: Image.Image | None = None
        self.current_image_format: str | None = None
        self.current_pixmap: QPixmap | None = None
        self.gallery_view_mode = "list"
        self.crop_box_img: CropSelection | None = None
        self.crop_box_rel: tuple[float, float, float, float] | None = None

        self.setWindowTitle("Image Crop Studio")
        self.setWindowIcon(app_icon())
        self.resize(1480, 920)
        self.setMinimumSize(1120, 720)

        self._build_ui()
        self._apply_style()
        self._sync_ui_state()
        self.statusBar().showMessage("Choose a folder to start.")

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)

        root.addWidget(self._build_header())

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_settings_panel())
        splitter.addWidget(self._build_workspace_panel())
        splitter.addWidget(self._build_gallery_panel())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 4)
        splitter.setStretchFactor(2, 1)
        root.addWidget(splitter, 1)

        self.setCentralWidget(central)

        status = QStatusBar()
        self.status_progress = QProgressBar()
        self.status_progress.setFixedWidth(220)
        self.status_progress.setVisible(False)
        status.addPermanentWidget(self.status_progress)
        self.setStatusBar(status)

        if HAS_QFLUENT:
            setTheme(Theme.LIGHT)

    def _build_header(self) -> QWidget:
        card = self._card_widget()
        layout = QHBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        text_col = QVBoxLayout()
        title = QLabel("Image Crop Studio")
        title.setObjectName("HeroTitle")
        subtitle = QLabel("Batch crop images with a modern preview workflow and export control.")
        subtitle.setObjectName("HeroSubtitle")
        text_col.addWidget(title)
        text_col.addWidget(subtitle)
        layout.addLayout(text_col, 1)

        self.open_button = self._primary_button("Open Folder", self.choose_folder)
        self.prev_button = self._tool_button("Prev", self.prev_image)
        self.next_button = self._tool_button("Next", self.next_image)
        self.reset_button = self._tool_button("Reset", self.reset_selection)
        self.crop_button = self._primary_button("Crop All", self.crop_all)

        for widget in (
            self.open_button,
            self.prev_button,
            self.next_button,
            self.reset_button,
            self.crop_button,
        ):
            layout.addWidget(widget)

        return card

    def _build_workspace_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        viewer_card = self._card_widget()
        viewer_layout = QVBoxLayout(viewer_card)
        viewer_layout.setContentsMargins(20, 20, 20, 20)
        viewer_layout.setSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(10)
        label = QLabel("Preview")
        label.setObjectName("SectionTitle")
        self.image_meta = QLabel("No image loaded")
        self.image_meta.setObjectName("MutedLabel")
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(self.image_meta)
        viewer_layout.addLayout(row)

        self.crop_view = ImageCropView()
        self.crop_view.selectionChanged.connect(self.on_view_selection_changed)
        self.crop_view.selectionFinalized.connect(self.on_view_selection_finalized)
        viewer_layout.addWidget(self.crop_view, 1)

        self.crop_info = QLabel("Crop: none")
        self.crop_info.setObjectName("InfoPill")
        viewer_layout.addWidget(self.crop_info)
        layout.addWidget(viewer_card, 1)
        return panel

    def _build_settings_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        controls = self._card_widget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(18, 18, 18, 18)
        controls_layout.setSpacing(14)

        controls_layout.addWidget(self._section_label("Settings"))

        self.export_title = QLabel("Export file type")
        self.export_title.setObjectName("MutedLabel")
        controls_layout.addWidget(self.export_title)

        self.export_combo = QComboBox()
        self.export_combo.addItems(["Keep original", "PNG", "JPEG"])
        self.export_combo.currentTextChanged.connect(self._sync_ui_state)
        controls_layout.addWidget(self.export_combo)

        self.quality_section = QWidget()
        quality_row = QVBoxLayout(self.quality_section)
        quality_row.setContentsMargins(0, 0, 0, 0)
        quality_row.setSpacing(8)
        quality_label_row = QHBoxLayout()
        quality_label_row.setContentsMargins(0, 0, 0, 0)
        quality_text = QLabel("JPEG export quality")
        quality_text.setObjectName("MutedLabel")
        self.quality_value = QLabel("95")
        self.quality_value.setObjectName("MutedLabel")
        quality_label_row.addWidget(quality_text)
        quality_label_row.addStretch(1)
        quality_label_row.addWidget(self.quality_value)
        quality_row.addLayout(quality_label_row)

        self.quality_slider = QSlider(Qt.Horizontal)
        self.quality_slider.setRange(50, 100)
        self.quality_slider.setValue(95)
        self.quality_slider.valueChanged.connect(lambda value: self.quality_value.setText(str(value)))
        quality_row.addWidget(self.quality_slider)
        controls_layout.addWidget(self.quality_section)

        self.relative_title = QLabel("Relative Cropping")
        self.relative_title.setObjectName("MutedLabel")
        controls_layout.addWidget(self.relative_title)

        self.relative_toggle = QCheckBox("Relative mode")
        self.relative_toggle.toggled.connect(self.on_relative_toggled)
        controls_layout.addWidget(self.relative_toggle)

        self.output_title = QLabel("Output Folder")
        self.output_title.setObjectName("MutedLabel")
        controls_layout.addWidget(self.output_title)

        self.output_hint = QLabel("Output folder: cropped")
        self.output_hint.setObjectName("MutedLabel")
        self.output_hint.setWordWrap(True)
        controls_layout.addWidget(self.output_hint)

        hint_text = "Fluent styling hook detected." if HAS_QFLUENT else "Install PyQt-Fluent-Widgets for the Fluent skin layer."
        self.fluent_hint = QLabel(hint_text)
        self.fluent_hint.setObjectName("HintLabel")
        self.fluent_hint.setWordWrap(True)
        controls_layout.addWidget(self.fluent_hint)

        controls_layout.addStretch(1)
        layout.addWidget(controls, 1)
        return panel

    def _build_gallery_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        gallery = self._card_widget()
        gallery_layout = QVBoxLayout(gallery)
        gallery_layout.setContentsMargins(18, 18, 18, 18)
        gallery_layout.setSpacing(12)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(8)
        header_row.addWidget(self._section_label("Gallery"))
        header_row.addStretch(1)

        self.gallery_list_button = self._gallery_mode_button("list")
        self.gallery_grid_button = self._gallery_mode_button("grid")
        header_row.addWidget(self.gallery_list_button)
        header_row.addWidget(self.gallery_grid_button)
        gallery_layout.addLayout(header_row)

        self.thumbnail_list = QListWidget()
        self.thumbnail_list.setSpacing(10)
        self.thumbnail_list.currentRowChanged.connect(self.on_thumbnail_selected)
        gallery_layout.addWidget(self.thumbnail_list, 1)

        self._apply_gallery_view_mode()

        layout.addWidget(gallery, 1)
        return panel
    def _card_widget(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 14)
        shadow.setColor(QColor(31, 41, 55, 28))
        card.setGraphicsEffect(shadow)
        return card

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    def _primary_button(self, text: str, slot) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("PrimaryButton")
        button.clicked.connect(slot)
        return button

    def _tool_button(self, text: str, slot) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        button.clicked.connect(slot)
        return button

    def _gallery_mode_button(self, mode: str) -> QToolButton:
        button = QToolButton()
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setProperty("galleryMode", True)
        button.setProperty("viewMode", mode)
        button.setIcon(self._gallery_mode_icon(mode))
        button.setIconSize(QSize(16, 16))
        button.clicked.connect(lambda checked=False, value=mode: self.set_gallery_view_mode(value))
        return button

    def _gallery_mode_icon(self, mode: str) -> QIcon:
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("#475569"))
        pen.setWidth(2)
        painter.setPen(pen)
        if mode == "grid":
            cell_size = 4
            gap = 2
            for row in range(2):
                for col in range(2):
                    painter.drawRoundedRect(1 + col * (cell_size + gap), 1 + row * (cell_size + gap), cell_size, cell_size, 1.2, 1.2)
        else:
            for row in range(3):
                y = 3 + row * 5
                painter.drawLine(2, y, 14, y)
        painter.end()
        return QIcon(pixmap)

    def set_gallery_view_mode(self, mode: str) -> None:
        if mode not in {"list", "grid"}:
            return
        if mode == self.gallery_view_mode:
            self._apply_gallery_view_mode()
            return
        self.gallery_view_mode = mode
        self._apply_gallery_view_mode()
        if self.image_paths:
            self._rebuild_thumbnail_list()
            self.thumbnail_list.setCurrentRow(self.current_index)

    def _apply_gallery_view_mode(self) -> None:
        is_grid = self.gallery_view_mode == "grid"
        self.gallery_list_button.setChecked(not is_grid)
        self.gallery_grid_button.setChecked(is_grid)
        self.thumbnail_list.setViewMode(QListView.IconMode if is_grid else QListView.ListMode)
        self.thumbnail_list.setFlow(QListView.LeftToRight if is_grid else QListView.TopToBottom)
        self.thumbnail_list.setWrapping(is_grid)
        self.thumbnail_list.setResizeMode(QListView.Adjust)
        self.thumbnail_list.setMovement(QListView.Static)
        self.thumbnail_list.setUniformItemSizes(not is_grid)
        self.thumbnail_list.setWordWrap(is_grid)
        self.thumbnail_list.setIconSize(QSize(*self._thumbnail_dimensions()))
        if is_grid:
            self.thumbnail_list.setGridSize(QSize(GRID_THUMB_W + 28, GRID_THUMB_H + 40))
        else:
            self.thumbnail_list.setGridSize(QSize())

    def _thumbnail_dimensions(self) -> tuple[int, int]:
        if self.gallery_view_mode == "grid":
            return GRID_THUMB_W, GRID_THUMB_H
        return THUMB_W, THUMB_H

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow {
                background: #ffffff;
            }
            #Card {
                background: #ffffff;
                border: 1px solid rgba(15, 23, 42, 0.08);
                border-radius: 24px;
            }
            QLabel#HeroTitle {
                color: #1f2937;
                font-size: 28px;
                font-weight: 700;
            }
            QLabel#HeroSubtitle {
                color: #6b7280;
                font-size: 13px;
            }
            QLabel#SectionTitle {
                color: #111827;
                font-size: 16px;
                font-weight: 700;
            }
            QLabel#MutedLabel {
                color: #6b7280;
                font-size: 12px;
            }
            QLabel#HintLabel {
                color: #475569;
                background: #f8fafc;
                border-radius: 12px;
                padding: 10px 12px;
                font-size: 12px;
            }
            QLabel#InfoPill {
                color: #1f2937;
                background: #f8fafc;
                border-radius: 14px;
                padding: 10px 12px;
                font-size: 12px;
            }
            QPushButton, QToolButton, QComboBox {
                min-height: 40px;
                padding: 0 16px;
                border: 1px solid rgba(148, 163, 184, 0.35);
                border-radius: 14px;
                background: #ffffff;
                color: #111827;
                font-size: 13px;
            }
            QPushButton:hover, QToolButton:hover, QComboBox:hover {
                border-color: rgba(37, 99, 235, 0.28);
                background: #f8fafc;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 32px;
                border: none;
                background: transparent;
            }
            QComboBox::down-arrow {
                image: none;
                width: 10px;
                height: 10px;
                border-left: 2px solid #475569;
                border-bottom: 2px solid #475569;
                margin-right: 12px;
            }
            QComboBox QAbstractItemView {
                background: #ffffff;
                color: #111827;
                border: 1px solid rgba(148, 163, 184, 0.25);
                border-radius: 12px;
                outline: none;
                padding: 6px;
                selection-background-color: #eff6ff;
                selection-color: #111827;
            }
            QPushButton#PrimaryButton {
                background: #2563eb;
                border-color: #2563eb;
                color: #ffffff;
                font-weight: 700;
            }
            QPushButton#PrimaryButton:hover {
                background: #1d4ed8;
                border-color: #1d4ed8;
            }
            QToolButton[galleryMode="true"] {
                min-width: 30px;
                max-width: 30px;
                min-height: 30px;
                max-height: 30px;
                padding: 0;
                border-radius: 10px;
            }
            QToolButton[galleryMode="true"]:checked {
                background: #eff6ff;
                border-color: rgba(37, 99, 235, 0.28);
            }
            QListWidget {
                background: transparent;
                border: none;
                outline: none;
                padding: 2px;
            }
            QListWidget::item {
                background: #ffffff;
                border: 1px solid rgba(15, 23, 42, 0.08);
                border-radius: 16px;
                margin: 4px 0;
                padding: 10px;
                color: #1f2937;
            }
            QListWidget::item:selected {
                background: #eff6ff;
                border: 1px solid rgba(37, 99, 235, 0.28);
            }
            QSlider::groove:horizontal {
                height: 6px;
                border-radius: 3px;
                background: #dbeafe;
            }
            QSlider::handle:horizontal {
                width: 18px;
                margin: -6px 0;
                border-radius: 9px;
                background: #2563eb;
            }
            QCheckBox {
                color: #1f2937;
                spacing: 8px;
                font-size: 13px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 6px;
                border: 1px solid rgba(148, 163, 184, 0.55);
                background: #ffffff;
            }
            QCheckBox::indicator:checked {
                background: #2563eb;
                border-color: #2563eb;
            }
            QProgressBar {
                min-height: 12px;
                border-radius: 6px;
                background: #dbeafe;
                border: none;
                text-align: center;
                color: #111827;
            }
            QProgressBar::chunk {
                border-radius: 6px;
                background: #2563eb;
            }
            QStatusBar {
                background: #ffffff;
            }
            QSplitter::handle {
                background: transparent;
                width: 10px;
                height: 10px;
            }
            """
        )

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select folder with images")
        if not folder:
            return

        self.folder = Path(folder)
        self.output_hint.setText(f"Output folder: {self.folder / 'cropped'}")
        self.image_paths = [
            path
            for path in sorted(self.folder.iterdir())
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXT
        ]

        if not self.image_paths:
            QMessageBox.warning(self, "No images", "No supported image files were found in this folder.")
            self.thumbnail_list.clear()
            self.current_image = None
            self.current_pixmap = None
            self.crop_view.clear()
            self._sync_ui_state()
            return

        self.current_index = 0
        self._load_current_image()
        self._rebuild_thumbnail_list()
        self.thumbnail_list.setCurrentRow(0)
        self.statusBar().showMessage(f"Loaded {len(self.image_paths)} images from {self.folder}.")

    def _load_current_image(self) -> None:
        if not self.image_paths:
            self.current_image = None
            self.current_image_format = None
            self.current_pixmap = None
            self.crop_view.clear()
            self._sync_ui_state()
            return

        path = self.image_paths[self.current_index]
        try:
            with Image.open(path) as image:
                self.current_image_format = (image.format or "").upper() or None
                self.current_image = image.copy()
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Failed to open image:\n{path}\n\n{exc}")
            self.current_image = None
            self.current_image_format = None
            self.current_pixmap = None
            self.crop_view.clear()
            self._sync_ui_state()
            return

        qimage = ImageQt.ImageQt(self.current_image.convert("RGBA"))
        self.current_pixmap = QPixmap.fromImage(qimage)
        self.crop_view.set_image(self.current_pixmap, self.current_image.size)
        self.crop_view.set_selection(self._get_active_crop_for_current_image())
        self.image_meta.setText(
            f"{path.name}  |  {self.current_image.width} x {self.current_image.height}"
        )
        self._update_crop_info()
        self._refresh_thumbnail_overlays()
        self._sync_ui_state()

    def _get_box_for_size(self, size: tuple[int, int]) -> CropSelection | None:
        width, height = size
        if self.relative_toggle.isChecked():
            if not self.crop_box_rel:
                return None
            selection = CropSelection(
                int(round(self.crop_box_rel[0] * width)),
                int(round(self.crop_box_rel[1] * height)),
                int(round(self.crop_box_rel[2] * width)),
                int(round(self.crop_box_rel[3] * height)),
            )
        else:
            if not self.crop_box_img:
                return None
            selection = self.crop_box_img

        left_px = max(0, min(selection.left, width - 1))
        top_px = max(0, min(selection.top, height - 1))
        right_px = max(left_px + 1, min(selection.right, width))
        bottom_px = max(top_px + 1, min(selection.bottom, height))
        if right_px <= left_px or bottom_px <= top_px:
            return None
        return CropSelection(left_px, top_px, right_px, bottom_px)

    def _get_active_crop_for_current_image(self) -> CropSelection | None:
        if not self.current_image:
            return None
        return self._get_box_for_size(self.current_image.size)

    def on_view_selection_changed(self, selection: CropSelection | None) -> None:
        if not self.current_image or not selection:
            return
        if self.relative_toggle.isChecked():
            width, height = self.current_image.size
            self.crop_box_rel = (
                selection.left / width,
                selection.top / height,
                selection.right / width,
                selection.bottom / height,
            )
            self.crop_box_img = None
        else:
            self.crop_box_img = selection
            self.crop_box_rel = None
        self._update_crop_info()
        self._sync_ui_state()

    def on_view_selection_finalized(self, _selection: CropSelection | None) -> None:
        self._refresh_thumbnail_overlays()
    def _update_crop_info(self) -> None:
        selection = self._get_active_crop_for_current_image()
        if not selection or not self.current_image:
            self.crop_info.setText("Crop: none")
            return

        if self.relative_toggle.isChecked():
            width, height = self.current_image.size
            rel = (
                selection.left / width,
                selection.top / height,
                selection.right / width,
                selection.bottom / height,
            )
            self.crop_info.setText(
                f"Crop: {selection.width} x {selection.height} at ({selection.left}, {selection.top})"
                f"  |  rel {rel[0]:.3f}, {rel[1]:.3f}, {rel[2]:.3f}, {rel[3]:.3f}"
            )
        else:
            self.crop_info.setText(
                f"Crop: {selection.width} x {selection.height} at ({selection.left}, {selection.top})"
            )

    def _should_show_quality_controls(self) -> bool:
        export_choice = self.export_combo.currentText()
        if export_choice == "JPEG":
            return True
        return export_choice == "Keep original" and self.current_image_format == "JPEG"

    def _sync_ui_state(self) -> None:
        has_images = bool(self.image_paths and self.current_image)
        has_selection = self._get_active_crop_for_current_image() is not None
        show_quality = has_images and self._should_show_quality_controls()

        self.prev_button.setEnabled(has_images and len(self.image_paths) > 1)
        self.next_button.setEnabled(has_images and len(self.image_paths) > 1)
        self.reset_button.setEnabled(has_selection)
        self.crop_button.setEnabled(has_images and has_selection)
        self.export_combo.setEnabled(has_images)
        self.quality_section.setVisible(show_quality)
        self.quality_slider.setEnabled(show_quality)
        self.relative_toggle.setEnabled(has_images)

    def prev_image(self) -> None:
        if not self.image_paths:
            return
        self.current_index = (self.current_index - 1) % len(self.image_paths)
        self.thumbnail_list.setCurrentRow(self.current_index)
        self._load_current_image()

    def next_image(self) -> None:
        if not self.image_paths:
            return
        self.current_index = (self.current_index + 1) % len(self.image_paths)
        self.thumbnail_list.setCurrentRow(self.current_index)
        self._load_current_image()

    def reset_selection(self) -> None:
        self.crop_box_img = None
        self.crop_box_rel = None
        self.crop_view.set_selection(None)
        self._update_crop_info()
        self._refresh_thumbnail_overlays()
        self._sync_ui_state()

    def on_relative_toggled(self, checked: bool) -> None:
        if not self.current_image:
            return
        width, height = self.current_image.size
        if checked and self.crop_box_img:
            self.crop_box_rel = (
                self.crop_box_img.left / width,
                self.crop_box_img.top / height,
                self.crop_box_img.right / width,
                self.crop_box_img.bottom / height,
            )
            self.crop_box_img = None
        elif not checked and self.crop_box_rel:
            self.crop_box_img = CropSelection(
                int(round(self.crop_box_rel[0] * width)),
                int(round(self.crop_box_rel[1] * height)),
                int(round(self.crop_box_rel[2] * width)),
                int(round(self.crop_box_rel[3] * height)),
            )
            self.crop_box_rel = None
        self.crop_view.set_selection(self._get_active_crop_for_current_image())
        self._update_crop_info()
        self._refresh_thumbnail_overlays()
        self._sync_ui_state()

    def _rebuild_thumbnail_list(self) -> None:
        self.thumbnail_list.blockSignals(True)
        self.thumbnail_list.clear()
        is_grid = self.gallery_view_mode == "grid"
        for path in self.image_paths:
            item = QListWidgetItem(QIcon(self._build_thumbnail_pixmap(path)), path.name)
            item.setData(Qt.UserRole, str(path))
            item.setTextAlignment(Qt.AlignCenter if is_grid else Qt.AlignVCenter)
            self.thumbnail_list.addItem(item)
        self.thumbnail_list.blockSignals(False)

    def _refresh_thumbnail_overlays(self) -> None:
        for row, path in enumerate(self.image_paths):
            item = self.thumbnail_list.item(row)
            if item is None:
                continue
            item.setIcon(QIcon(self._build_thumbnail_pixmap(path)))
            item.setTextAlignment(Qt.AlignCenter if self.gallery_view_mode == "grid" else Qt.AlignVCenter)
        if self.thumbnail_list.count():
            self.thumbnail_list.setCurrentRow(self.current_index)

    def _build_thumbnail_pixmap(self, path: Path) -> QPixmap:
        thumb_w, thumb_h = self._thumbnail_dimensions()
        try:
            with Image.open(path) as image:
                base = image.convert("RGBA")
                preview = base.copy()
                preview.thumbnail((thumb_w, thumb_h), Image.LANCZOS)
                canvas = Image.new("RGBA", (thumb_w, thumb_h), "#f8fafc")
                offset_x = (thumb_w - preview.width) // 2
                offset_y = (thumb_h - preview.height) // 2
                canvas.paste(preview, (offset_x, offset_y))

                selection = self._get_box_for_size(base.size)
                if selection:
                    draw = ImageDraw.Draw(canvas)
                    scale_x = preview.width / base.width
                    scale_y = preview.height / base.height
                    draw.rectangle(
                        (
                            offset_x + selection.left * scale_x,
                            offset_y + selection.top * scale_y,
                            offset_x + selection.right * scale_x,
                            offset_y + selection.bottom * scale_y,
                        ),
                        outline="#111827",
                        width=3,
                    )

                qimage = ImageQt.ImageQt(canvas)
                return QPixmap.fromImage(qimage)
        except Exception:
            fallback = QPixmap(thumb_w, thumb_h)
            fallback.fill(QColor("#f8fafc"))
            return fallback

    def on_thumbnail_selected(self, row: int) -> None:
        if row < 0 or row >= len(self.image_paths) or row == self.current_index:
            return
        self.current_index = row
        self._load_current_image()

    def crop_all(self) -> None:
        if not self.folder or not self.image_paths:
            QMessageBox.warning(self, "No folder", "Choose a folder with images first.")
            return
        if not self._get_active_crop_for_current_image():
            QMessageBox.warning(self, "No crop area", "Draw a crop area before exporting.")
            return

        output_dir = self.folder / "cropped"
        output_dir.mkdir(exist_ok=True)
        processed = 0
        skipped = 0

        self.status_progress.setVisible(True)
        self.status_progress.setRange(0, len(self.image_paths))
        self.status_progress.setValue(0)
        QApplication.processEvents()

        for index, path in enumerate(self.image_paths, start=1):
            try:
                with Image.open(path) as image:
                    selection = self._get_box_for_size(image.size)
                    if not selection:
                        raise ValueError("Invalid crop selection.")
                    cropped = image.crop(selection.as_tuple())
                    self._save_cropped_image(cropped, image, path, output_dir)
                    processed += 1
            except Exception as exc:
                skipped += 1
                print(f"Skip {path}: {exc}", file=sys.stderr)

            self.status_progress.setValue(index)
            QApplication.processEvents()

        self.status_progress.setVisible(False)
        self.statusBar().showMessage(f"Done. Cropped {processed}, skipped {skipped}. Saved to {output_dir}")
        QMessageBox.information(
            self,
            "Export complete",
            f"Cropped: {processed}\nSkipped: {skipped}\nSaved to:\n{output_dir}",
        )

    def _save_cropped_image(
        self,
        cropped: Image.Image,
        original: Image.Image,
        source_path: Path,
        output_dir: Path,
    ) -> None:
        choice = self.export_combo.currentText()
        quality = int(self.quality_slider.value())
        if choice == "Keep original":
            target = output_dir / source_path.name
            save_kwargs: dict[str, object] = {}
            if (original.format or "").upper() == "JPEG":
                save_kwargs["quality"] = quality
            cropped.save(target, **save_kwargs)
            return

        if choice == "PNG":
            target = output_dir / f"{source_path.stem}.png"
            cropped.save(target, format="PNG")
            return

        target = output_dir / f"{source_path.stem}.jpg"
        cropped.convert("RGB").save(target, format="JPEG", quality=quality, optimize=True)


def main() -> None:
    configure_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Image Crop Studio")
    app.setDesktopFileName(WINDOWS_APP_ID)
    app.setWindowIcon(app_icon())
    window = BatchCropWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()




