import csv
import json
import logging
from pathlib import Path
import sys
import tempfile
import threading
from copy import deepcopy

from PySide6.QtCore import Qt, Signal, QThread, QSettings, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QBrush, QIcon, QPixmap, QFont, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QComboBox, QSplitter, QGraphicsView, QGraphicsScene,
    QGraphicsPathItem, QFileDialog, QMessageBox, QGroupBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QTextEdit,
    QDialog, QFormLayout, QDoubleSpinBox, QLineEdit, QDialogButtonBox,
    QProgressBar, QInputDialog, QProgressDialog, QTabWidget, QScrollArea,
)
from shapely.geometry import Point, LineString
from shapely.ops import nearest_points
from shapely import union_all, STRtree

from . import __version__
from .model import Settings, CATEGORIES, SourceLine, DEFAULT_LAYERS, normalize_layer, polygon_key
from .cad import read_document, load_drawing, export_hatches
from .geometry import analyze, propose, line_parts, diagnose_point
from .demo import create_demo
from .project import save_project, read_project, restore_faces, face_key, SavedFaces
from . import ai
from .credentials import protect_key,unprotect_key
from . import curbs
from .snapping import SnapIndex
from .manual_curbs import ManualCurbs
from .sections import measure, total_thickness, report_paths, write_reports
from .sections_ui import SectionsDialog, MeasurementsDialog
from .measurements_xlsx import write_workbook


STYLE = """
QMainWindow, QDialog { background: #101927; color: #e6edf6; }
QWidget { font-family: 'Segoe UI'; font-size: 13px; }
QLabel { color: #d6e0ed; }
QGroupBox { color: #9fb0c6; border: 1px solid #2b3a50; border-radius: 9px; margin-top: 15px; padding: 14px 10px 10px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; }
QPushButton { color: #e6edf6; background: #24344b; border: 1px solid #354963; border-radius: 6px; padding: 8px 11px; }
QPushButton:hover { background: #354d6b; }
QPushButton:checked { color: #ffffff; background: #8d3344; border: 2px solid #ff7788; }
QPushButton:disabled { color: #67758a; background: #1b2636; }
QPushButton#primary { color: #08251d; background: #69d6af; border-color: #69d6af; font-weight: 700; }
QComboBox, QLineEdit, QDoubleSpinBox { background: #1a283c; color: #e6edf6; border: 1px solid #354963; padding: 6px; border-radius: 5px; }
QComboBox QAbstractItemView { background: #1a283c; color: #e6edf6; selection-background-color: #375778; }
QTableWidget, QTextEdit { background: #152134; color: #d8e2ee; border: 1px solid #293b53; border-radius: 5px; gridline-color: #293b53; }
QHeaderView::section { color: #aabbd1; background: #1c2b40; border: 0; padding: 6px; }
QTableWidget::item:selected { background: #315370; }
QCheckBox { color: #c8d6e6; spacing: 7px; }
QProgressBar { border: 0; background: #152134; max-height: 5px; }
QProgressBar::chunk { background: #69d6af; }
QSplitter::handle { background: #233147; }
QScrollArea, QTabWidget::pane { background: #101927; border: 1px solid #293b53; }
QScrollArea > QWidget, QWidget#reviewSidebar, QWidget#curbPanel { background: #101927; }
QTabBar::tab { background: #1c2b40; color: #aabbd1; padding: 8px 13px; }
QTabBar::tab:selected { background: #315370; color: #ffffff; }
QStatusBar { color: #a5b8d0; }
QMessageBox { background: #172338; }
"""


def app_icon():
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#17283c"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, 96, 96, 22, 22)
    p.setBrush(QColor("#69d6af"))
    p.drawRoundedRect(21, 17, 16, 63, 3, 3)
    p.drawRoundedRect(29, 17, 45, 37, 9, 9)
    p.setBrush(QColor("#17283c"))
    p.drawRoundedRect(40, 28, 22, 15, 4, 4)
    p.setPen(QPen(QColor("#e6bb7c"), 4))
    p.drawLine(46, 65, 76, 65)
    p.drawLine(46, 77, 76, 77)
    p.end()
    return QIcon(pixmap)


class Worker(QThread):
    success = Signal(object)
    failure = Signal(str)
    progress = Signal(str)

    def __init__(self, action):
        super().__init__()
        self.action = action

    def run(self):
        try:
            self.success.emit(self.action())
        except Exception as exc:
            logging.exception("Operación fallida")
            self.failure.emit(str(exc))


class Canvas(QGraphicsView):
    clicked = Signal(float, float)
    hovered = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#0d1623"))
        self.setRenderHints(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.origin = (0, 0)
        self.pan = None
        self.diagnostic_items = []
        self.street_masks = {}
        self.active_street = None  # None: other tools; empty string: Sin calle
        self.items_by_id = {}
        self.issue_items = []
        self.label_items = []
        self.source_items = []
        self.curb_items = []
        self.curb_rows = []
        self.curb_tree = STRtree([])
        self.selected_curb = self.hovered_curb = None
        self.snap_index = SnapIndex()
        self.snap_marker = self.closure_preview = None
        self.setMouseTracking(True)

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1/1.2
        if 1e-5 < self.transform().m11()*factor < 1e6:
            self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() in {Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton}:
            self.pan = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            p = self.mapToScene(event.position().toPoint())
            self.clicked.emit(p.x()+self.origin[0], self.origin[1]-p.y())
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.pan is not None:
            current = event.position().toPoint()
            delta = current - self.pan
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            self.pan = current
        else:
            p = self.mapToScene(event.position().toPoint())
            self.hovered.emit(p.x()+self.origin[0], self.origin[1]-p.y())
            super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.clear_snap()
        self.highlight_curb(None)
        super().leaveEvent(event)

    def clear_snap(self):
        for item in (self.snap_marker, self.closure_preview):
            if item is not None:
                self.scene().removeItem(item)
        self.snap_marker = self.closure_preview = None

    def show_snap(self, point, kind, start=None):
        self.clear_snap()
        if kind:
            pen = QPen(QColor("#69ffd0" if kind == "Extremo" else "#6ed4ff"), 2)
            pen.setCosmetic(True)
            self.snap_marker = self.scene().addRect(QRectF(-5, -5, 10, 10), pen, QBrush(QColor("#172338")))
            self.snap_marker.setFlag(self.snap_marker.GraphicsItemFlag.ItemIgnoresTransformations)
            self.snap_marker.setPos(point[0]-self.origin[0], self.origin[1]-point[1])
            self.snap_marker.setZValue(20)
        if start:
            pen = QPen(QColor("#69ffd0"), 1.5, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            self.closure_preview = self.scene().addPath(self.path([[start, point]]), pen)
            self.closure_preview.setZValue(19)

    def mouseReleaseEvent(self, event):
        self.pan = None
        self.unsetCursor()
        super().mouseReleaseEvent(event)

    def path(self, rings):
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for coords in rings:
            coords = list(coords)
            if not coords:
                continue
            path.moveTo(coords[0][0]-self.origin[0], self.origin[1]-coords[0][1])
            for x, y, *_ in coords[1:]:
                path.lineTo(x-self.origin[0], self.origin[1]-y)
        return path

    def render(self, analysis, fit=True):
        self.snap_marker = self.closure_preview = None
        self.scene().clear()
        self.street_masks.clear()
        self.diagnostic_items.clear()
        self.items_by_id, self.issue_items, self.label_items, self.source_items = {}, [], [], []
        self.curb_items = []
        self.curb_rows = []
        self.curb_tree = STRtree([])
        self.selected_curb = self.hovered_curb = None
        self.snap_index = SnapIndex(analysis.lines if analysis else [])
        if analysis is None:
            text = self.scene().addText("Abre un DWG / DXF\no prueba la glorieta de ejemplo")
            text.setDefaultTextColor(QColor("#8ca2bc"))
            text.setFont(QFont("Segoe UI", 18))
            self.scene().setSceneRect(text.boundingRect().adjusted(-100, -100, 100, 100))
            return
        bounds = [line.geometry.bounds for line in analysis.lines if not line.geometry.is_empty]
        if bounds:
            origin_x, origin_y = min(b[0] for b in bounds), max(b[3] for b in bounds)
        elif not analysis.domain.is_empty:
            origin_x, origin_y = analysis.domain.bounds[0], analysis.domain.bounds[3]
        else:
            return
        self.origin = origin_x, origin_y
        # Always draw the source geometry, including lines which do not yet
        # form a face. An open global limit must not turn a closed islet red.
        for line in analysis.lines:
            color = ("#69d6af" if line.category == "CONTORNO" else
                     "#69e7dc" if line.category == "CIERRE" else "#bccbdc")
            pen = QPen(QColor(color), 1.2)
            pen.setCosmetic(True)
            if line.layer == "CIERRE_MANUAL":
                pen.setColor(QColor("#69e7dc"))
                pen.setWidthF(2)
                pen.setStyle(Qt.PenStyle.DashLine)
            item = self.scene().addPath(self.path([line.geometry.coords]), pen)
            item.setZValue(1)
            item.setToolTip(line.layer or line.category)
            self.source_items.append(item)
        for face in analysis.faces:
            rings = [face.geometry.exterior.coords] + [r.coords for r in face.geometry.interiors]
            item = QGraphicsPathItem(self.path(rings))
            item.setData(0, face.id)
            item.setToolTip(f"#{face.id} · {analysis.settings.pavement_name(analysis.settings.face_key(face))} · {analysis.area(face):,.2f} m²\n{face.reason}")
            self.scene().addItem(item)
            self.items_by_id[face.id] = item
            if not face.confirmed or face.material in {"SIN ASIGNAR", "EXCLUIR"}:
                continue
            center = face.geometry.representative_point()
            label = self.scene().addSimpleText(str(face.id))
            label.setBrush(QColor("#ffffff"))
            label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setPos(center.x-self.origin[0], self.origin[1]-center.y)
            label.setZValue(3)
            self.label_items.append(label)
        pen = QPen(QColor("#ff616d"), 1.7)
        pen.setCosmetic(True)
        for point in getattr(analysis, "issue_points", []):
            # Fixed-pixel markers stay readable at every zoom level. Ordinary
            # linework is never repainted red as a fallback display.
            item = self.scene().addEllipse(QRectF(-4, -4, 8, 8), pen, QBrush(QColor("#8a2938")))
            item.setPos(point.x-self.origin[0], self.origin[1]-point.y)
            item.setFlag(item.GraphicsItemFlag.ItemIgnoresTransformations)
            item.setToolTip("Extremo abierto: puede necesitar un cierre.")
            item.setZValue(4)
            self.issue_items.append(item)
        self.recolor(analysis)
        bounds = self.scene().itemsBoundingRect()
        self.scene().setSceneRect(bounds.adjusted(-bounds.width()*.04, -bounds.height()*.04, bounds.width()*.04, bounds.height()*.04))
        if fit:
            self.fit_all()

    def clear_diagnostic(self):
        for item in self.diagnostic_items:
            self.scene().removeItem(item)
        self.diagnostic_items.clear()

    def show_diagnostic_points(self, points):
        self.clear_diagnostic()
        pen = QPen(QColor("#ffcc51"), 2.5)
        pen.setCosmetic(True)
        for point in points:
            item = self.scene().addEllipse(QRectF(-8, -8, 16, 16), pen)
            item.setPos(point.x-self.origin[0], self.origin[1]-point.y)
            item.setFlag(item.GraphicsItemFlag.ItemIgnoresTransformations)
            item.setZValue(7)
            item.setToolTip("Extremo abierto cercano al punto investigado")
            self.diagnostic_items.append(item)

    def recolor(self, analysis, selected=None):
        for face in analysis.faces:
            item = self.items_by_id[face.id]
            color = QColor(analysis.settings.pavement_color(analysis.settings.face_key(face)))
            color.setAlpha(215 if face.confirmed else 25 if face.material == "SIN ASIGNAR" else 130)
            # Highlight only confirmed pavements with no street while reviewing Sin calle.
            if self.active_street == "" and face.shaded and not face.street:
                color = QColor("#ff1738")
            item.setBrush(QBrush(color))
            grouped = face.shaded and bool(face.street) and face.street == self.active_street
            mask = self.street_masks.get(face.id)
            if grouped and mask is None:
                mask = self.scene().addPath(item.path(), QPen(Qt.PenStyle.NoPen),
                                            QBrush(QColor("#ffffff"), Qt.BrushStyle.BDiagPattern))
                mask.setZValue(0.5)
                mask.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self.street_masks[face.id] = mask
            if mask is not None:
                mask.setVisible(grouped)
            pen = QPen(QColor("#69ffd0" if face.id == selected else "#192c40"), 3 if face.id == selected else 1)
            pen.setCosmetic(True)
            if not face.confirmed:
                pen.setStyle(Qt.PenStyle.DashLine)
            item.setPen(pen)
            item.setToolTip(f"#{face.id} · {analysis.settings.pavement_name(analysis.settings.face_key(face))}\n{face.reason}")

    def render_curbs(self, rows, selected=None):
        for item in self.curb_items:
            self.scene().removeItem(item)
        self.curb_items = []
        self.curb_rows = rows
        self.curb_tree = STRtree([c.geometry for c in rows])
        self.selected_curb, self.hovered_curb = selected, None
        for i, curb in enumerate(rows):
            item = self.scene().addPath(self.path([curb.geometry.coords]), self.curb_pen(i))
            item.setZValue(5 if i != selected else 6)
            item.setToolTip(f"Bordillo #{i+1} · Tipo {curb.kind} · {'Activo' if curb.enabled else 'Sin bordillo'}\n{curb.reason}")
            self.curb_items.append(item)

    def curb_pen(self, index, hover=False, removing=False):
        curb = self.curb_rows[index]
        color = ("#718096" if not curb.enabled else "#ff526f" if hover and removing else
                 "#69ffd0" if hover else "#ffffff" if index == self.selected_curb else curbs.CURB_TYPES[curb.kind])
        width = 1.5 if not curb.enabled else 5 if hover else 4 if index == self.selected_curb else 2.5
        pen = QPen(QColor(color), width)
        pen.setCosmetic(True)
        if not curb.enabled:
            pen.setStyle(Qt.PenStyle.DotLine)
        elif not curb.confirmed and not hover:
            pen.setStyle(Qt.PenStyle.DashLine)
        return pen

    def highlight_curb(self, index, removing=False):
        previous, self.hovered_curb = self.hovered_curb, index
        for i in {previous, index} - {None}:
            if i < len(self.curb_items):
                self.curb_items[i].setPen(self.curb_pen(i, hover=i == index, removing=removing))

    def curb_at(self, x, y, removing=False):
        point = Point(x, y)
        reach = 14 / max(self.transform().m11(), 1e-10)
        candidates = [int(i) for i in self.curb_tree.query(point.buffer(reach))
                      if self.curb_items[int(i)].isVisible()
                      and (not removing or self.curb_rows[int(i)].enabled)
                      and self.curb_rows[int(i)].geometry.distance(point) <= reach]
        return min(candidates, key=lambda i: self.curb_rows[i].geometry.distance(point), default=None)

    def fit_all(self):
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


class LayerDialog(QDialog):
    def __init__(self, names, settings, parent):
        super().__init__(parent)
        self.setWindowTitle("Seleccionar capas del dibujo")
        self.resize(580, 540)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Asigna una función a cada capa que quieras utilizar."))
        self.table = QTableWidget(len(names), 2)
        self.table.setHorizontalHeaderLabels(["Capa del CAD", "Función"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, name in enumerate(sorted(names, key=str.casefold)):
            self.table.setItem(row, 0, QTableWidgetItem(name))
            role = QComboBox()
            role.addItem("Ignorar", "")
            for key in dict.fromkeys(DEFAULT_LAYERS.values()):
                role.addItem(key.capitalize(), key)
            default = settings.layer_map.get(settings.layer_key(name), "")
            role.setCurrentIndex(max(0, role.findData(default)))
            self.table.setCellWidget(row, 1, role)
        layout.addWidget(self.table)
        btn = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btn.accepted.connect(self.accept)
        btn.rejected.connect(self.reject)
        layout.addWidget(btn)

    def mapping(self):
        return {self.table.item(i, 0).text().upper(): role
                for i in range(self.table.rowCount())
                if (role := self.table.cellWidget(i, 1).currentData())}

    def accept(self):
        if not self.mapping():
            QMessageBox.information(self, "Capas del dibujo", "Selecciona al menos una capa para continuar.")
            return
        super().accept()


class SettingsDialog(QDialog):
    def __init__(self, settings, oda, parent):
        super().__init__(parent)
        self.setWindowTitle("Ajustes de dibujo")
        self.resize(550, 630)
        layout = QVBoxLayout(self)
        note = QLabel("Las distancias de cálculo se expresan en metros.\nLas coordenadas de salida mantienen las unidades del CAD.")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.units = QComboBox()
        for name, value in [("Metros", 1.), ("Milímetros", .001), ("Centímetros", .01), ("Pies", .3048), ("Pulgadas", .0254)]:
            self.units.addItem(name, value)
        for i in range(self.units.count()):
            if self.units.itemData(i) == settings.meters_per_unit:
                self.units.setCurrentIndex(i)
        form.addRow("Unidades del dibujo", self.units)
        self.tol, self.curve, self.area = QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
        for spin, value, minimum, maximum, suffix in [
            (self.tol, settings.tolerance*settings.meters_per_unit, 0, 1, " m"),
            (self.curve, settings.curve_error*settings.meters_per_unit, .0001, .5, " m"),
            (self.area, settings.min_area, 0, 100, " m²"),
        ]:
            spin.setDecimals(4)
            spin.setRange(minimum, maximum)
            spin.setSingleStep(.01)
            spin.setSuffix(suffix)
            spin.setValue(value)
        form.addRow("Tolerancia de cierre", self.tol)
        form.addRow("Desviación máxima de curvas", self.curve)
        form.addRow("Aviso de área mínima", self.area)
        self.local_faces = QCheckBox("Usar recintos locales sin recortar por CONTORNO")
        self.local_faces.setChecked(settings.local_faces)
        form.addRow(self.local_faces)
        layout.addLayout(form)
        self.table = QTableWidget(len(settings.layer_map), 2)
        self.table.setHorizontalHeaderLabels(["Capa de origen", "Función"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        rows = list(settings.layer_map.items())
        for i, (layer, category) in enumerate(rows[:self.table.rowCount()]):
            self.table.setItem(i, 0, QTableWidgetItem(layer))
            cell = QTableWidgetItem(category)
            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(i, 1, cell)
        layout.addWidget(self.table)
        layout.addWidget(QLabel("DWG: ruta de ODA File Converter (opcional si se detecta)"))
        row = QHBoxLayout()
        self.oda = QLineEdit(oda)
        row.addWidget(self.oda)
        choose = QPushButton("Buscar…")
        choose.clicked.connect(self.choose_oda)
        row.addWidget(choose)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choose_oda(self):
        path, _ = QFileDialog.getOpenFileName(self, "ODA File Converter", "", "ODAFileConverter.exe (*.exe)")
        if path:
            self.oda.setText(path)

    def values(self):
        factor = self.units.currentData()
        mapping = {}
        for i in range(self.table.rowCount()):
            layer = self.table.item(i, 0).text().strip()
            if layer:
                if self.parent().settings.layer_key(layer) in {self.parent().settings.layer_key(k) for k in mapping}:
                    raise ValueError("Cada capa debe tener una única función.")
                mapping[layer] = self.table.item(i, 1).text()
        settings = Settings(self.tol.value()/factor, self.curve.value()/factor, self.area.value(), factor, mapping,
                            dict(self.parent().settings.pavement_names), self.parent().settings.exact_layers, deepcopy(self.parent().settings.finishes), list(self.parent().settings.streets), self.local_faces.isChecked(), list(self.parent().settings.recovered_faces), deepcopy(self.parent().settings.sections))
        settings.validate()
        return settings, self.oda.text().strip()


class MainWindow(QMainWindow):
    def __init__(self, enable_curbs=False):
        super().__init__()
        # Legacy functionality remains available to regression tests only.
        self.curbs_enabled = enable_curbs
        self.setWindowTitle(f"PAVIMENTA {__version__} · Pavimentos y mediciones")
        self.setWindowIcon(app_icon())
        self.resize(1380, 900)
        self.settings = Settings()
        self.preferences = QSettings("PAVIMENTA", "PAVIMENTA")
        self.oda = self.preferences.value("oda", "")
        self.analysis, self.drawing, self.source, self.project = None, None, None, None
        self.extras, self.history = [], []
        self.selected, self.closure_start = None, None
        self.selected_curb = None
        self.curb_history = []
        self.dirty = False
        self.worker = None
        self.ai_key=""
        self.ai_model=str(self.preferences.value("ai_model",ai.DEFAULT_MODEL))
        self.ai_remember=False
        encrypted=self.preferences.value("ai_key_protected","")
        if encrypted:
            try:
                self.ai_key=unprotect_key(str(encrypted))
                self.ai_remember=True
            except ValueError:
                pass
        self.ai_backup=self.preferences.value("ai_backup",True,type=bool)
        self.ai_runs=0
        self.ai_notes=""
        self.ai_running=False
        self.ai_cancel=None
        self.ai_progress_dialog=None
        container = QWidget()
        self.setCentralWidget(container)
        root = QVBoxLayout(container)
        root.setContentsMargins(22, 18, 22, 14)
        header = QHBoxLayout()
        title = QLabel(f"PAVIMENTA  <span style='font-size:13px;color:#69d6af'>{__version__} · BETA</span>")
        title.setStyleSheet("font-size:27px;font-weight:700;color:#ffffff")
        header.addWidget(title)
        header.addStretch()
        for text, action in [("Abrir CAD", self.open_cad), ("Ejemplo", self.demo), ("Abrir proyecto", self.open_project), ("Guardar proyecto", self.save), ("Ajustes", self.edit_settings)]:
            btn = QPushButton(text)
            btn.clicked.connect(action)
            header.addWidget(btn)
        self.export_btn = QPushButton("Exportar…")
        self.export_btn.setObjectName("primary")
        self.export_btn.clicked.connect(self.export)
        header.addWidget(self.export_btn)
        root.addLayout(header)
        self.subtitle = QLabel("Delimita · pavimenta · mide     /     DWG y DXF en coordenadas originales")
        self.subtitle.setStyleSheet("color:#8fa4bf;margin-bottom:10px")
        root.addWidget(self.subtitle)
        ai_row=QHBoxLayout()
        self.ai_run_btn=QPushButton("Proponer pavimentos con IA")
        self.ai_run_btn.setObjectName("primary")
        self.ai_run_btn.clicked.connect(self.run_ai)
        ai_row.addWidget(self.ai_run_btn)
        ai_config_btn=QPushButton("Configurar IA…")
        ai_config_btn.clicked.connect(self.configure_ai)
        ai_row.addWidget(ai_config_btn)
        self.ai_protect=QCheckBox("Conservar recintos confirmados")
        self.ai_protect.setChecked(True)
        self.ai_protect.setToolTip("Las correcciones manuales quedan protegidas. Para revisar una de nuevo, asígnala a «Sin asignar» o desmarca esta opción.")
        ai_row.addWidget(self.ai_protect)
        self.ai_status=QLabel("IA sin ejecutar · Se activa solo al pulsar el botón")
        self.ai_status.setWordWrap(True)
        ai_row.addWidget(self.ai_status,1)
        root.addLayout(ai_row)
        splitter = QSplitter()
        left = QWidget()
        left.setObjectName("reviewSidebar")
        side = QVBoxLayout(left)
        side.setContentsMargins(0, 0, 8, 0)
        tools = QGroupBox("1  /  REVISIÓN Y ASIGNACIÓN")
        tl = QVBoxLayout(tools)
        tl.addWidget(QLabel("Herramienta activa"))
        self.mode = QComboBox()
        self.mode.addItem("Inspeccionar recinto", "INSPECT")
        self.mode.addItem("Marcar calzada y recalcular propuestas", "SEED")
        for key, (name, color) in CATEGORIES.items():
            self.mode.addItem("Asignar · " + name, key)
            self.mode.setItemData(self.mode.count()-1, QColor(color), Qt.ItemDataRole.DecorationRole)
        self.mode.addItem("Asignar sombreados a calle", "STREET")
        self.mode.addItem("Quitar sombreados de la calle activa", "STREET_REMOVE")
        self.mode.addItem("Recuperar / diagnosticar recinto", "RECOVER")
        self.mode.addItem("Añadir cierre · dos puntos", "CIERRE")
        self.mode.addItem("Cerrar CONTORNO · dos puntos", "CONTORNO")
        if self.curbs_enabled:
            self.mode.addItem("Inspeccionar bordillo", "CURB_INSPECT")
            self.mode.addItem("Quitar bordillo · clic directo", "CURB_REMOVE")
            self.mode.addItem("Dividir bordillo · clic en el punto de corte", "CURB_SPLIT")
            self.mode.addItem("Añadir bordillo · dos puntos", "CURB_ADD")
            self.mode.addItem("Añadir bordillo desde una línea existente", "CURB_SOURCE")
        else:
            self.mode.addItem("Bordillos · marcar / desmarcar", "MARK")
            self.mode.addItem("Bordillos · quitar por clic", "ERASE")
            self.mode.addItem("Bordillos · dividir tramo", "CUT")
        self.mode.currentIndexChanged.connect(self.change_mode)
        tl.addWidget(self.mode)
        pavement_row = QHBoxLayout()
        new_btn = QPushButton("Tipos de pavimento…")
        new_btn.setObjectName("pavementCatalog")
        new_btn.clicked.connect(self.add_finish)
        pavement_row.addWidget(new_btn)
        recover_btn = QPushButton("Recuperar recinto")
        recover_btn.setToolTip("Haz clic en el hueco: recupera un recinto cerrado excluido o diagnostica sus extremos abiertos.")
        recover_btn.clicked.connect(lambda: self.mode.setCurrentIndex(self.mode.findData("RECOVER")))
        pavement_row.addWidget(recover_btn)
        tl.addLayout(pavement_row)
        section_row = QHBoxLayout()
        section_btn = QPushButton("Secciones constructivas…")
        section_btn.setObjectName("primary")
        section_btn.clicked.connect(self.edit_sections)
        section_row.addWidget(section_btn)
        measure_btn = QPushButton("Mediciones m² / m³")
        measure_btn.clicked.connect(self.view_measurements)
        section_row.addWidget(measure_btn)
        tl.addLayout(section_row)
        hint = QLabel("Clic: seleccionar o asignar\nRueda: zoom · botón derecho: desplazar\nCierres: dos clics cerca de los extremos")
        hint.setStyleSheet("color:#8fa4bf;font-size:12px")
        hint.setWordWrap(True)
        tl.addWidget(hint)
        self.pavement_actions = QWidget()
        pavement_actions_layout = QVBoxLayout(self.pavement_actions)
        pavement_actions_layout.setContentsMargins(0, 0, 0, 0)
        for text, action in [("Confirmar propuesta seleccionada", self.confirm_one), ("Confirmar todas las propuestas…", self.confirm_all), ("Deshacer último cambio", self.undo), ("Deshacer último cierre", self.undo_closure), ("Volver a analizar", self.reanalyze)]:
            btn = QPushButton(text)
            btn.clicked.connect(action)
            pavement_actions_layout.addWidget(btn)
        tl.addWidget(self.pavement_actions)
        side.addWidget(tools)
        group = QGroupBox("2  /  RECINTOS")
        gl = QVBoxLayout(group)
        self.summary = QLabel("Sin dibujo abierto")
        self.summary.setWordWrap(True)
        gl.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Nº", "Pavimento", "m²", "✓"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 36)
        self.table.setColumnWidth(2, 78)
        self.table.setColumnWidth(3, 30)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self.select_row)
        gl.addWidget(self.table)
        tabs = QTabWidget()
        tabs.addTab(group, "Pavimentos")
        if self.curbs_enabled:
            curb_group = QWidget()
            curb_group.setObjectName("curbPanel")
            cl = QVBoxLayout(curb_group)
            self.curb_summary = QLabel("Genera bordillos después de revisar los pavimentos.")
            self.curb_summary.setWordWrap(True)
            cl.addWidget(self.curb_summary)
            generate_btn = QPushButton("Generar / actualizar bordillos")
            generate_btn.clicked.connect(self.generate_curbs)
            cl.addWidget(generate_btn)
            self.curb_kind = QComboBox()
            for kind in curbs.CURB_TYPES:
                self.curb_kind.addItem("Bordillo tipo " + kind, kind)
            cl.addWidget(self.curb_kind)
            edit_row = QHBoxLayout()
            for text, action in [("Aplicar tipo", self.assign_curb), ("Quitar seleccionado", self.remove_curb)]:
                btn = QPushButton(text)
                btn.clicked.connect(action)
                edit_row.addWidget(btn)
            cl.addLayout(edit_row)
            self.remove_tool_btn = QPushButton("Quitar bordillo · clic en dibujo")
            self.remove_tool_btn.setCheckable(True)
            self.remove_tool_btn.setToolTip("Activa la herramienta y haz clic en los tramos que quieras quitar. Se resaltan en rojo antes del clic. Esc: salir.")
            self.remove_tool_btn.clicked.connect(self.toggle_remove_tool)
            cl.addWidget(self.remove_tool_btn)
            self.curb_table = QTableWidget(0, 4)
            self.curb_table.setHorizontalHeaderLabels(["Nº", "Tipo", "m", "Estado"])
            self.curb_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.curb_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.curb_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.curb_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.curb_table.verticalHeader().hide()
            self.curb_table.itemSelectionChanged.connect(self.select_curb_row)
            cl.addWidget(self.curb_table, 1)
            for text, action in [("Confirmar bordillo seleccionado", self.confirm_curb),
                                 ("Confirmar todos los bordillos…", self.confirm_curbs),
                                 ("Dividir tramo en el dibujo", lambda: self.mode.setCurrentIndex(self.mode.findData("CURB_SPLIT"))),
                                 ("Añadir desde línea existente", lambda: self.mode.setCurrentIndex(self.mode.findData("CURB_SOURCE"))),
                                 ("Añadir tramo · dos puntos", lambda: self.mode.setCurrentIndex(self.mode.findData("CURB_ADD"))),
                                 ("Deshacer edición de bordillos", self.undo_curb)]:
                btn = QPushButton(text)
                btn.clicked.connect(action)
                cl.addWidget(btn)
            tabs.addTab(curb_group, "Bordillos")
        streets = QWidget()
        sl = QVBoxLayout(streets)
        create = QPushButton("Crear calle…")
        create.clicked.connect(self.create_street)
        sl.addWidget(create)
        self.street_choice = QComboBox()
        sl.addWidget(self.street_choice)
        self.rename_street_btn = QPushButton("Cambiar nombre…")
        self.rename_street_btn.clicked.connect(self.rename_street)
        self.rename_street_btn.setEnabled(False)
        sl.addWidget(self.rename_street_btn)
        row = QHBoxLayout()
        self.street_tools = {}
        for label, key in [("Asignar por clic", "STREET"), ("Quitar de esta calle", "STREET_REMOVE")]:
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda _, k=key: self.set_street_tool(k))
            self.street_tools[key] = button
            row.addWidget(button)
        sl.addLayout(row)
        self.street_summary = QLabel()
        self.street_summary.setWordWrap(True)
        sl.addWidget(self.street_summary)
        help_msg = QLabel("Las rayas indican qué sombreados pertenecen a la calle activa. Elige «Sin calle» para localizar en rojo intenso los pavimentos sin asignar a una calle. Usa «Quitar de esta calle» para desasignar por clic.")
        help_msg.setWordWrap(True)
        sl.addWidget(help_msg)
        sl.addStretch()
        tabs.addTab(streets, "Calles")
        self.street_choice.currentIndexChanged.connect(self.update_street_summary)
        tabs.currentChanged.connect(self.switch_review_tab)
        side.addWidget(tabs, 1)
        names_btn = QPushButton("Nombres de pavimentos…")
        names_btn.clicked.connect(self.edit_pavement_names)
        side.addWidget(names_btn)
        left.setMinimumWidth(340)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setWidget(left)
        left_scroll.setMinimumWidth(365)
        splitter.addWidget(left_scroll)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        controls = QHBoxLayout()
        fit = QPushButton("Encuadrar")
        fit.clicked.connect(lambda: self.canvas.fit_all())
        controls.addWidget(fit)
        self.show_issues, self.show_labels = QCheckBox("Extremos abiertos"), QCheckBox("Números de recinto")
        self.show_issues.setChecked(True)
        self.show_labels.setChecked(True)
        self.show_issues.toggled.connect(self.visibility)
        self.show_labels.toggled.connect(self.visibility)
        controls.addWidget(self.show_issues)
        controls.addWidget(self.show_labels)
        if self.curbs_enabled:
            self.show_curbs, self.show_removed = QCheckBox("Bordillos"), QCheckBox("Quitados")
            self.show_curbs.setChecked(True)
            self.show_curbs.toggled.connect(self.visibility)
            self.show_removed.toggled.connect(self.visibility)
            controls.addWidget(self.show_curbs)
            controls.addWidget(self.show_removed)
        controls.addStretch()
        rl.addLayout(controls)
        self.canvas = Canvas()
        self.manual = None
        if not self.curbs_enabled:
            self.manual = ManualCurbs(self)
            tabs.addTab(self.manual, "Bordillos")
        self.canvas.clicked.connect(self.canvas_click)
        self.canvas.hovered.connect(self.hover_snap)
        if self.curbs_enabled:
            self.curb_delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
            self.curb_delete_shortcut.activated.connect(self.delete_selected_curb)
        self.undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.undo_shortcut.activated.connect(self.undo_active_tool)
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape_shortcut.activated.connect(self.cancel_canvas_tool)
        rl.addWidget(self.canvas, 1)
        self.inspector = QLabel("Los recintos sin confirmar se dibujan con borde discontinuo.")
        self.inspector.setWordWrap(True)
        self.inspector.setMinimumHeight(44)
        rl.addWidget(self.inspector)
        self.messages = QTextEdit()
        self.messages.setReadOnly(True)
        self.messages.setMaximumHeight(135)
        self.messages.setPlainText("Abre un dibujo con las capas normalizadas. Puedes asignar los recintos cerrados aunque CONTORNO_LIN esté abierto.\nLas marcas viales y otras capas no participan en el cierre de recintos.")
        rl.addWidget(self.messages)
        splitter.addWidget(right)
        splitter.setSizes([350, 1000])
        root.addWidget(splitter, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        root.addWidget(self.progress)
        self.canvas.render(None)
        self.statusBar().showMessage("Preparado · Los sombreados se exportan en un archivo aparte.")

    def busy(self, action, callback, title="Procesando dibujo…", progress_handler=None):
        if self.worker and self.worker.isRunning():
            return
        self.centralWidget().setEnabled(False)
        self.progress.show()
        self.statusBar().showMessage(title)
        self.worker = Worker(action)
        self.worker.success.connect(callback)
        self.worker.failure.connect(self.error)
        self.worker.finished.connect(self.finished)
        if progress_handler:
            self.worker.progress.connect(progress_handler)
        self.worker.start()

    def finished(self):
        self.centralWidget().setEnabled(True)
        self.progress.hide()
        if self.ai_progress_dialog:
            self.ai_progress_dialog.blockSignals(True)
            self.ai_progress_dialog.close()
            self.ai_progress_dialog=None
        self.ai_running=False

    def error(self, message):
        if self.ai_running:
            self.ai_status.setText("IA detenida · Puedes corregir a mano o volver a ejecutarla")
        QMessageBox.warning(self, "PAVIMENTA · Revisa el dibujo", message)
        self.statusBar().showMessage("Operación detenida: revisa el aviso.")

    def can_replace(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(self, "Cambios sin guardar", "Hay cambios sin guardar. ¿Quieres continuar y descartarlos?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def open_cad(self):
        if not self.can_replace():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir dibujo", "", "CAD (*.dxf *.dwg)")
        if path:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                document = read_document(path, self.oda)
            except Exception as exc:
                QApplication.restoreOverrideCursor()
                self.error(str(exc))
                return
            QApplication.restoreOverrideCursor()
            defaults = deepcopy(self.settings)
            defaults.layer_map = dict(DEFAULT_LAYERS)
            defaults.exact_layers = False
            dialog = LayerDialog([layer.dxf.name for layer in document.layers], defaults, self)
            if dialog.exec():
                defaults.exact_layers = True
                defaults.layer_map = dialog.mapping()
                self.load(path, settings=defaults, document=document)

    def load(self, path, extras=None, saved=None, project=None, settings=None, document=None, modified=False):
        settings = deepcopy(settings or self.settings)
        if saved is None and extras is None:
            settings.streets = []
            settings.recovered_faces = []
            if self.source is not None:
                settings.sections = {}
        extras = [] if extras is None else extras
        def action():
            drawing = load_drawing(path, settings, self.oda, document=document)
            # Keep raw drawing visible on a contour error so manual closure works.
            try:
                result = analyze(drawing, settings, extras)
                return drawing, result, None
            except ValueError as exc:
                return drawing, None, str(exc)
        def done(payload):
            self.settings = settings
            self.drawing, self.analysis, issue = payload
            self.source, self.extras, self.project = Path(path), extras, project
            self.selected, self.history, self.dirty = None, [], modified
            self.selected_curb, self.curb_history, self.closure_start = None, [], None
            self.ai_runs,self.ai_notes=0,""
            self.ai_run_btn.setText("Proponer pavimentos con IA")
            self.ai_status.setText("IA sin ejecutar · Revisa los cierres antes de activarla")
            if saved is not None and self.analysis:
                restore_faces(self.analysis, saved)
            self.subtitle.setText(f"{self.source.name}   /   {len(self.drawing.lines)} líneas de pavimentación   /   PAVIMENTA {__version__}")
            self.refresh(fit=True)
            if issue:
                self.messages.setPlainText(issue + "\nPuedes añadir cierres de CONTORNO mediante dos clics y volver a analizar.")
            self.statusBar().showMessage("Dibujo abierto · Elige «Asignar · Pavimento» y haz clic dentro de un recinto cerrado.")
        self.busy(action, done)

    def configure_ai(self):
        from .ai_ui import AIConfigDialog
        dialog=AIConfigDialog(self.ai_key,self.ai_model,self.ai_remember,self,backup=self.ai_backup)
        if not dialog.exec():
            return False
        try:
            key,model,remember=dialog.values()
            encrypted=protect_key(key) if remember and key else ""
        except ValueError as exc:
            self.error(str(exc))
            return False
        self.ai_key,self.ai_model,self.ai_remember=key,model,bool(remember and key)
        self.ai_backup=dialog.backup.isChecked()
        self.preferences.setValue("ai_backup",self.ai_backup)
        self.preferences.setValue("ai_model",model)
        if encrypted:
            self.preferences.setValue("ai_key_protected",encrypted)
        else:
            self.preferences.remove("ai_key_protected")
        self.statusBar().showMessage("Configuración IA guardada. La consulta comienza únicamente cuando pulses «Proponer con IA».")
        return bool(key)

    def run_ai(self):
        if not self.analysis or not self.analysis.faces:
            self.error("Todavía no hay recintos cerrados para analizar. Añade los cierres necesarios y vuelve a analizar el dibujo.")
            return
        if not self.ai_key and not self.configure_ai():
            return
        protect=self.ai_protect.isChecked()
        targets=ai.target_faces(self.analysis,protect)
        if not targets:
            self.error("Todos los recintos están confirmados. Para revisar alguno, asígnalo a «Sin asignar» o desmarca «Conservar recintos confirmados».")
            return
        from .ai_ui import AIRunDialog
        try:
            dialog=AIRunDialog(self.analysis,protect,self.ai_notes,self,backup=self.ai_backup)
        except ValueError as exc:
            self.error(str(exc))
            return
        if not dialog.exec():
            return
        self.ai_notes=dialog.notes.toPlainText()[:3000]
        self.ai_cancel=threading.Event()
        self.ai_running=True
        self.ai_progress_dialog=QProgressDialog("Preparando consulta IA…","Cancelar",0,0,self)
        self.ai_progress_dialog.setWindowTitle("PAVIMENTA · IA en curso")
        self.ai_progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.ai_progress_dialog.setMinimumDuration(0)
        self.ai_progress_dialog.setAutoClose(False)
        self.ai_progress_dialog.canceled.connect(self.cancel_ai)
        self.ai_progress_dialog.show()
        analysis=self.analysis
        key,model,notes=self.ai_key,self.ai_model,self.ai_notes
        cancel=self.ai_cancel

        def action():
            return ai.classify(analysis,key,model,protect,notes,
                               progress=lambda text:self.worker.progress.emit(text),cancel=cancel,backup=self.ai_backup)

        def done(result):
            if cancel.is_set():
                self.ai_status.setText("IA cancelada · Se conservan las asignaciones anteriores")
                return
            try:
                self.apply_ai_result(result,protect)
            except ValueError as exc:
                self.error(str(exc))
        self.busy(action,done,"Consultando IA…",self.ai_progress)

    def ai_progress(self,message):
        self.ai_status.setText(message)
        self.statusBar().showMessage(message)
        if self.ai_progress_dialog:
            self.ai_progress_dialog.setLabelText(message)

    def cancel_ai(self):
        if self.ai_cancel:
            self.ai_cancel.set()
        self.ai_status.setText("Cancelando IA · Esperando el fin de la petición actual")

    def apply_ai_result(self,result,protect=True):
        previous=[(f.material,f.confirmed,f.reason,f.finish,f.street) for f in self.analysis.faces]
        stats=ai.apply_result(self.analysis,result,protect)
        self.history.append(previous)
        self.history=self.history[-100:]
        self.ai_runs+=1
        self.dirty=True
        self.refresh()
        self.ai_run_btn.setText("Actuar de nuevo con IA")
        summary=f"IA finalizada · {stats['proposed']} propuestas · {stats['uncertain']} dudosos · ejecución {self.ai_runs}"
        summary+=" · "+", ".join(result.models_used or (result.model,))
        self.ai_status.setText(summary)
        self.messages.append("\n"+summary+". Revisa y confirma las propuestas, corrige con la herramienta de asignación o pulsa «Actuar de nuevo con IA». Las propuestas IA aún no están confirmadas.")
        self.statusBar().showMessage(summary)
        return stats

    def demo(self):
        if not self.can_replace():
            return
        folder = Path(tempfile.gettempdir()) / "PAVIMENTA"
        folder.mkdir(exist_ok=True)
        path = folder / f"Glorieta_ejemplo_{__version__}.dxf"
        create_demo(path)
        self.load(path)

    def edit_settings(self):
        dialog = SettingsDialog(self.settings, self.oda, self)
        if dialog.exec():
            try:
                settings, oda = dialog.values()
            except ValueError as exc:
                self.error(str(exc))
                return
            if self.source and not self.can_replace():
                return
            self.settings, self.oda = settings, oda
            self.preferences.setValue("oda", oda)
            if self.source:
                saved = SavedFaces([{"key": face_key(f), "material": f.material, "confirmed": f.confirmed,
                                     "reason": f.reason, "street": f.street, "finish": f.finish}
                                    for f in self.analysis.faces]) if self.analysis else SavedFaces()
                if self.analysis:
                    saved.curbs, saved.curbs_signature = self.analysis.curbs, self.analysis.curbs_signature
                self.load(self.source, self.extras, saved, self.project, settings, modified=True)

    def refresh(self, fit=False):
        street = self.street_choice.currentData()
        self.street_choice.blockSignals(True)
        self.street_choice.clear()
        self.street_choice.addItem("Sin calle", "")
        for name in self.settings.streets:
            self.street_choice.addItem(name, name)
        self.street_choice.setCurrentIndex(max(0, self.street_choice.findData(street)))
        self.street_choice.blockSignals(False)
        self.update_street_summary()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.analysis.faces) if self.analysis else 0)
        if self.analysis:
            for row, face in enumerate(self.analysis.faces):
                for col, value in enumerate([str(face.id), self.settings.pavement_name(self.settings.face_key(face)), f"{self.analysis.area(face):.2f}", "✓" if face.confirmed else "·"]):
                    cell = QTableWidgetItem(value)
                    if col == 1:
                        cell.setForeground(QColor(self.settings.pavement_color(self.settings.face_key(face))))
                    self.table.setItem(row, col, cell)
            count = sum(f.confirmed and f.material != "SIN ASIGNAR" for f in self.analysis.faces)
            total = self.analysis.domain.area*self.analysis.settings.meters_per_unit**2
            limit_text = (f"Contorno verificado: {total:,.2f} m²" if self.analysis.contour_complete else
                          f"Contorno abierto · trabajo por recintos\nÁrea de recintos cerrados: {total:,.2f} m²")
            if self.settings.recovered_faces and not self.analysis.contour_complete:
                limit_text = f"Límite en revisión · {total:,.2f} m² de recintos"
            if self.settings.local_faces:
                limit_text = f"Recintos locales sin recorte: {total:,.2f} m²"
            self.summary.setText(f"{len(self.analysis.faces)} recintos · {count} confirmados\n{limit_text}")
            self.messages.setPlainText("\n".join(self.analysis.warnings))
            self.canvas.render(self.analysis, fit=fit)
        elif self.drawing:
            # Raw view is only for unexpected calculation errors; normal open
            # contours now have a real Analysis, including zero-face states.
            from types import SimpleNamespace
            bounds = union_all([l.geometry for l in self.drawing.lines]).envelope
            raw = SimpleNamespace(domain=bounds, faces=[], issue_points=[], lines=self.drawing.lines + self.extras)
            self.canvas.render(raw, fit=True)
            self.summary.setText("No se pudo completar el cálculo. Revisa el aviso.")
        self.table.blockSignals(False)
        for key in CATEGORIES:
            self.mode.setItemText(self.mode.findData(key), "Asignar · " + self.settings.pavement_name(key))
        for i in reversed(range(self.mode.count())):
            data = self.mode.itemData(i)
            if data.startswith("PAV_") and data not in self.settings.finishes:
                self.mode.removeItem(i)
        for key, (name, role) in self.settings.finishes.items():
            idx = self.mode.findData(key)
            if idx < 0:
                self.mode.addItem("Asignar · " + name, key)
                idx = self.mode.findData(key)
            self.mode.setItemText(idx, "Asignar · " + name)
            self.mode.setItemData(idx, QColor(self.settings.pavement_color(key)), Qt.ItemDataRole.DecorationRole)
        if self.manual:
            self.manual.refresh(scene_reset=True)
        if self.curbs_enabled:
            self.refresh_curbs()
        self.visibility()
        self.update_inspector()
        if not self.selected:
            self.inspector.setText("Elige «Asignar · Pavimento» y haz clic dentro de un recinto. Los círculos rojos marcan extremos abiertos.")
        if self.manual and self.mode.currentData() in self.manual.tools:
            self.manual.change_mode()
        if self.curbs_enabled and self.selected_curb is not None:
            self.select_curb_row()
        elif self.mode.currentData() in {"CURB_INSPECT", "CURB_SPLIT", "CURB_ADD", "CURB_SOURCE"}:
            self.inspector.setText("Selecciona un bordillo en el dibujo o en la tabla. Cambia su tipo, divídelo o márcalo como «Sin bordillo».")

    def create_street(self):
        if not self.analysis:
            self.statusBar().showMessage("Abre un dibujo antes de crear una calle.")
            return
        text, ok = QInputDialog.getText(self, "Crear calle", "Nombre de la calle:")
        if not ok:
            return
        name = text.strip()
        if not name or len(name) > 100 or name.casefold() in {"sin calle", *(s.casefold() for s in self.settings.streets)}:
            self.error("Introduce un nombre distinto de entre 1 y 100 caracteres.")
            return
        self.history.append(("create_street", name))
        self.history = self.history[-100:]
        self.settings.streets.append(name)
        self.dirty = True
        self.street_choice.addItem(name, name)
        self.street_choice.setCurrentIndex(self.street_choice.count()-1)
        self.mode.setCurrentIndex(self.mode.findData("STREET"))

    def set_street_tool(self, key):
        self.mode.setCurrentIndex(self.mode.findData(key))
        self.update_street_summary()

    def rename_street(self):
        old = self.street_choice.currentData()
        if not old or not self.analysis:
            return
        text, ok = QInputDialog.getText(self, "Cambiar nombre de calle", "Nuevo nombre:", text=old)
        name = text.strip()
        if not ok or name == old:
            return
        if not name or len(name) > 100 or name.casefold() in {"sin calle", *(s.casefold() for s in self.settings.streets if s != old)}:
            self.error("Introduce un nombre distinto de entre 1 y 100 caracteres.")
            return
        self.history.append(("rename", old, name))
        self.history = self.history[-100:]
        self.apply_street_name(old, name)

    def apply_street_name(self, old, name):
        self.settings.streets[self.settings.streets.index(old)] = name
        for face in self.analysis.faces:
            if face.street == old:
                face.street = name
        idx = self.street_choice.findData(old)
        self.street_choice.setItemData(idx, name)
        self.street_choice.setItemText(idx, name)
        self.dirty = True
        self.update_street_summary()
        self.update_inspector()

    def update_street_summary(self):
        name = self.street_choice.currentData() or ""
        members = [f for f in self.analysis.faces if f.shaded and f.street == name] if self.analysis else []
        area = sum(self.analysis.area(f) for f in members)
        summary = f"{name or 'Sin calle'}: {len(members)} {'sombreado' if len(members) == 1 else 'sombreados'} · {area:,.2f} m²"
        if members and self.settings.sections:
            defined = [(f, self.settings.sections[self.settings.face_key(f)]) for f in members
                       if self.settings.face_key(f) in self.settings.sections]
            volume = sum(self.analysis.area(f)*total_thickness(section) for f, section in defined)
            missing = area - sum(self.analysis.area(f) for f, _ in defined)
            summary += f" · {volume:,.2f} m³ definidos"
            if missing > 1e-8:
                summary += f" · {missing:,.2f} m² sin sección"
        self.street_summary.setText(summary)
        mode = self.mode.currentData()
        self.rename_street_btn.setEnabled(bool(name))
        self.street_tools["STREET_REMOVE"].setEnabled(bool(name))
        for key, button in self.street_tools.items():
            button.setChecked(mode == key)
        self.canvas.active_street = name if mode in self.street_tools else None
        if self.analysis and len(self.canvas.items_by_id) == len(self.analysis.faces):
            self.canvas.recolor(self.analysis, self.selected)

    def register_finish(self, name, role):
        from uuid import uuid4
        key = "PAV_" + uuid4().hex
        candidate = deepcopy(self.settings)
        candidate.finishes[key] = [name.strip(), role]
        candidate.validate()
        self.settings.finishes = candidate.finishes
        if self.analysis:
            self.analysis.settings.finishes = candidate.finishes
        self.dirty = bool(self.analysis) or self.dirty
        self.refresh()
        self.mode.setCurrentIndex(self.mode.findData(key))
        return key

    def add_finish(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Tipos de pavimento")
        dialog.resize(540, 430)
        layout = QVBoxLayout(dialog)
        note = QLabel("Crea todos los acabados que necesites. La función base sirve para la IA; cada acabado tiene su propio nombre, color y capa DXF.")
        note.setWordWrap(True)
        layout.addWidget(note)
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Pavimento personalizado", "Función base"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        layout.addWidget(table)
        form = QFormLayout()
        name, base = QLineEdit(), QComboBox()
        name.setObjectName("newPavementName")
        name.setMaxLength(100)
        name.setPlaceholderText("Ej. Juegos infantiles, adoquín crema")
        for key, (label, _) in CATEGORIES.items():
            if key not in {"SIN ASIGNAR", "EXCLUIR"}:
                base.addItem(label, key)
        form.addRow("Nombre del pavimento", name)
        form.addRow("Función para IA", base)
        layout.addLayout(form)

        def populate(selected=None):
            table.setRowCount(len(self.settings.finishes))
            for row, (key, (label, role)) in enumerate(self.settings.finishes.items()):
                item = QTableWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setForeground(QColor(self.settings.pavement_color(key)))
                table.setItem(row, 0, item)
                table.setItem(row, 1, QTableWidgetItem(CATEGORIES[role][0]))
                if key == selected:
                    table.selectRow(row)

        def create():
            try:
                key = self.register_finish(name.text(), base.currentData())
            except ValueError as exc:
                QMessageBox.warning(dialog, "Tipo de pavimento", str(exc))
                return
            populate(key)
            name.clear()
            name.setFocus()
            self.statusBar().showMessage("Pavimento creado. Puedes añadir otro o cerrar el catálogo y asignarlo.")

        def use_selected():
            item = table.item(table.currentRow(), 0)
            if item is not None:
                self.mode.setCurrentIndex(self.mode.findData(item.data(Qt.ItemDataRole.UserRole)))
                dialog.accept()

        create_btn = QPushButton("Crear tipo de pavimento")
        create_btn.setObjectName("primary")
        create_btn.setAutoDefault(False)
        create_btn.clicked.connect(create)
        name.returnPressed.connect(create)
        layout.addWidget(create_btn)
        controls = QHBoxLayout()
        use_btn = QPushButton("Asignar seleccionado")
        use_btn.setAutoDefault(False)
        use_btn.clicked.connect(use_selected)
        controls.addWidget(use_btn)
        done_btn = QPushButton("Cerrar")
        done_btn.setAutoDefault(False)
        done_btn.clicked.connect(dialog.accept)
        controls.addWidget(done_btn)
        layout.addLayout(controls)
        table.doubleClicked.connect(lambda _: use_selected())
        populate(self.mode.currentData())
        name.setFocus()
        dialog.exec()

    def recover_at(self, point):
        old = self.analysis
        settings = deepcopy(self.settings)
        saved = [{"key": face_key(f), "material": f.material, "confirmed": f.confirmed,
                  "finish": f.finish, "street": f.street, "reason": f.reason} for f in old.faces]
        def action():
            polygon, nearby = diagnose_point(old, point)
            if polygon is None:
                return None, nearby
            key = polygon_key(polygon)
            if key not in settings.recovered_faces:
                settings.recovered_faces.append(key)
            result = analyze(self.drawing, settings, self.extras)
            if not any(f.geometry.contains(point) for f in result.faces):
                return None, []
            restore_faces(result, saved)
            result.curbs, result.curbs_signature = old.curbs, old.curbs_signature
            return result, []
        def done(payload):
            result, nearby = payload
            if result is None:
                if nearby:
                    self.show_issues.setChecked(True)
                    self.canvas.show_diagnostic_points(nearby)
                    gap = min(p.distance(point) for p in nearby) * self.settings.meters_per_unit
                    message = f"No hay recinto cerrado en las capas seleccionadas. Extremo abierto más cercano a {gap:.2f} m del clic; se resaltan los cuatro más próximos."
                else:
                    message = "No se puede recuperar un recinto cerrado aquí. Revisa las capas seleccionadas y que todas las líneas de su borde estén presentes."
                self.inspector.setText(message)
                self.statusBar().showMessage(message)
                return
            self.settings, self.analysis = settings, result
            face = next(f for f in result.faces if f.geometry.contains(point))
            face.material, face.confirmed, face.reason = "SIN ASIGNAR", False, "Recinto recuperado manualmente: asigna el pavimento tras revisar el límite."
            self.selected, self.dirty = face.id, True
            self.history = []
            self.curb_history = []
            self.selected_curb = None
            self.refresh()
            self.table.selectRow(face.id-1)
            self.statusBar().showMessage(f"Recinto #{face.id} recuperado · {result.area(face):.2f} m². Elige ahora su pavimento.")
        self.busy(action, done, "Buscando recinto en todas las líneas seleccionadas…")

    def edit_sections(self):
        key = self.mode.currentData()
        if key not in self.settings.pavement_keys() and self.analysis and self.selected:
            key = self.settings.face_key(self.analysis.faces[self.selected-1])
        dialog = SectionsDialog(self.settings, self.analysis, self, key)
        if dialog.exec() and dialog.sections != self.settings.sections:
            self.settings.sections = dialog.sections
            if self.analysis:
                self.analysis.settings.sections = dialog.sections
                self.dirty = True
                self.update_street_summary()
                self.update_inspector()
            self.statusBar().showMessage(f"{len(dialog.sections)} secciones definidas. Las mediciones se actualizan automáticamente.")

    def view_measurements(self):
        if not self.analysis:
            self.statusBar().showMessage("Abre un dibujo y confirma pavimentos para consultar sus mediciones.")
            return
        dialog = MeasurementsDialog(self.analysis, self)
        if not dialog.exec() or not dialog.export_requested:
            return
        default = self.source.with_name(self.source.stem + "_mediciones.xlsx")
        path, selected_filter = QFileDialog.getSaveFileName(self, "Guardar mediciones", str(default), "Libro Excel (*.xlsx);;Informes CSV (*.csv)")
        if not path:
            return
        as_csv = "CSV" in selected_filter
        path = Path(path).with_suffix(".csv" if as_csv else ".xlsx")
        paths = report_paths(path) if as_csv else (path,)
        for report in paths[1:]:
            if report.exists() and QMessageBox.question(self, "Informe existente", f"¿Reemplazar también {report.name}?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        try:
            if as_csv:
                write_reports(dialog.measurements, path)
            else:
                write_workbook(dialog.measurements, path)
        except Exception as exc:
            self.error(str(exc))
            return
        QMessageBox.information(self, "Mediciones guardadas", "Informes guardados:\n" + "\n".join(str(p) for p in paths))

    def edit_pavement_names(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Nombres de pavimentos")
        form = QFormLayout(dialog)
        note = QLabel("La función se conserva para la IA.\nEl nombre se utiliza en la vista, el CSV y las capas de salida.")
        note.setWordWrap(True)
        form.addRow(note)
        fields = {}
        for key, (name, _) in CATEGORIES.items():
            if key in {"SIN ASIGNAR", "EXCLUIR"}:
                continue
            edit = QLineEdit(self.settings.pavement_name(key))
            edit.setMaxLength(100)
            fields[key] = edit
            form.addRow(name + " →", edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(buttons)
        def accept():
            candidate = deepcopy(self.settings)
            candidate.pavement_names = {k: e.text().strip() for k, e in fields.items()}
            try:
                candidate.validate()
            except ValueError as exc:
                self.error(str(exc))
                return
            self.settings.pavement_names = candidate.pavement_names
            self.dirty = bool(self.analysis)
            self.refresh()
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()

    def snapshot_curbs(self):
        self.curb_history.append((deepcopy(self.analysis.curbs), self.analysis.curbs_signature))
        self.curb_history = self.curb_history[-50:]

    def generate_curbs(self):
        if not self.analysis or not self.analysis.faces:
            self.error("Abre un dibujo y asigna los pavimentos antes de generar los bordillos.")
            return
        self.snapshot_curbs()
        def done(rows):
            self.selected_curb = None
            self.dirty = True
            self.refresh()
            self.statusBar().showMessage(f"{len(rows)} tramos de bordillo. Revisa tipos y divisiones; solo se exportarán los confirmados.")
        self.busy(lambda: curbs.generate(self.analysis), done, "Calculando encuentros y bordillos…")

    def refresh_curbs(self):
        rows = self.analysis.curbs if self.analysis else []
        self.curb_table.blockSignals(True)
        self.curb_table.setRowCount(len(rows))
        for i, curb in enumerate(rows):
            state = "Quitado" if not curb.enabled else "✓" if curb.confirmed else "Revisar"
            for col, value in enumerate([i+1, curb.kind, f"{curb.geometry.length*self.settings.meters_per_unit:.2f}", state]):
                cell = QTableWidgetItem(str(value))
                if not curb.enabled:
                    cell.setForeground(QColor("#8b99aa"))
                    font = cell.font()
                    font.setStrikeOut(True)
                    cell.setFont(font)
                self.curb_table.setItem(i, col, cell)
        if self.selected_curb is not None and self.selected_curb < len(rows):
            self.curb_table.selectRow(self.selected_curb)
        else:
            self.selected_curb = None
            self.curb_table.clearSelection()
            self.curb_table.setCurrentCell(-1, -1)
        self.curb_table.blockSignals(False)
        self.canvas.render_curbs(rows, self.selected_curb)
        if rows:
            enabled = [c for c in rows if c.enabled]
            total = sum(c.geometry.length for c in enabled)*self.settings.meters_per_unit
            self.curb_summary.setText(f"{len(enabled)} activos · {total:.2f} m · {sum(c.confirmed for c in enabled)} confirmados" +
                                      ("\nPavimentos modificados: actualiza los bordillos antes de exportar." if not curbs.current(self.analysis) else ""))
        else:
            self.curb_summary.setText("Genera bordillos después de revisar los pavimentos.")

    def select_curb_row(self):
        index = self.curb_table.currentRow()
        if not self.analysis or index < 0 or index >= len(self.analysis.curbs):
            return
        self.selected_curb = index
        curb = self.analysis.curbs[index]
        self.curb_kind.setCurrentIndex(self.curb_kind.findData(curb.kind))
        self.canvas.render_curbs(self.analysis.curbs, index)
        self.visibility()
        self.inspector.setText(f"Bordillo #{index+1} · Tipo {curb.kind} · {curb.geometry.length*self.settings.meters_per_unit:.2f} m\n{curb.reason}")

    def curb_click(self, x, y, divide=False):
        p = Point(x, y)
        removing = self.mode.currentData() == "CURB_REMOVE"
        index = self.canvas.curb_at(x, y, removing=removing)
        if index is None:
            self.statusBar().showMessage("No hay un bordillo bajo el cursor. Acércate al tramo hasta que se resalte.")
            return
        self.selected_curb = index
        if removing:
            self.remove_curb()
            self.canvas.highlight_curb(self.canvas.curb_at(x, y, removing=True), removing=True)
            return
        if divide:
            try:
                pieces = curbs.split(self.analysis.curbs[index], p)
            except ValueError as exc:
                self.error(str(exc))
                return
            self.snapshot_curbs()
            self.analysis.curbs[index:index+1] = pieces
            self.dirty = True
            self.refresh()
        self.curb_table.selectRow(index)
        self.select_curb_row()

    def edit_curb(self, kind=None, enabled=True):
        if not self.analysis or self.selected_curb is None:
            self.statusBar().showMessage("Selecciona un bordillo en el dibujo o en la tabla.")
            return
        self.snapshot_curbs()
        curb = self.analysis.curbs[self.selected_curb]
        curb.kind = kind or curb.kind
        curb.enabled, curb.confirmed, curb.manual = enabled, True, True
        curb.reason = "Tipo revisado manualmente." if enabled else "Sin bordillo: tramo descartado manualmente."
        self.dirty = True
        self.refresh()

    def assign_curb(self):
        self.edit_curb(self.curb_kind.currentData())

    def remove_curb(self):
        if not self.analysis or self.selected_curb is None:
            self.statusBar().showMessage("Selecciona un tramo o activa «Quitar bordillo · clic en dibujo».")
            return
        index = self.selected_curb
        if not self.analysis.curbs[index].enabled:
            self.statusBar().showMessage(f"El bordillo #{index+1} ya está quitado.")
            return
        self.edit_curb(enabled=False)
        message = f"Bordillo #{index+1} quitado. Deshacer: Ctrl+Z o «Deshacer edición de bordillos»."
        self.statusBar().showMessage(message)
        self.inspector.setText(message + "\nLa línea del CAD de origen se conserva; el bordillo ya no se exportará.")
        self.messages.append(message)

    def toggle_remove_tool(self, active):
        self.mode.setCurrentIndex(self.mode.findData("CURB_REMOVE" if active else "CURB_INSPECT"))

    def delete_selected_curb(self):
        if self.mode.currentData().startswith("CURB_"):
            self.remove_curb()

    def undo_active_tool(self):
        if self.mode.currentData().startswith("CURB_") or (self.manual and self.mode.currentData() in self.manual.tools):
            self.undo_curb()
        else:
            self.undo()

    def cancel_canvas_tool(self):
        curb_mode = self.mode.currentData().startswith("CURB_")
        self.mode.setCurrentIndex(self.mode.findData("CURB_INSPECT" if curb_mode else "INSPECT"))
        self.change_mode()

    def confirm_curb(self):
        self.edit_curb()

    def confirm_curbs(self):
        if not self.analysis or not self.analysis.curbs:
            return
        if not curbs.current(self.analysis):
            self.error("Han cambiado los pavimentos. Actualiza los bordillos antes de confirmarlos.")
            return
        count = sum(c.enabled and not c.confirmed for c in self.analysis.curbs)
        if not count:
            return
        if QMessageBox.question(self, "Confirmar bordillos", f"Se confirmarán {count} bordillos activos. Revisa antes el trasdós, las glorietas y los pasos.\n\n¿Confirmar?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.snapshot_curbs()
        for curb in self.analysis.curbs:
            if curb.enabled:
                curb.confirmed, curb.manual = True, True
        self.dirty = True
        self.refresh()

    def undo_curb(self):
        if self.analysis and self.curb_history:
            self.analysis.curbs, self.analysis.curbs_signature = self.curb_history.pop()
            if self.manual:
                self.manual.selected = None
            self.selected_curb = None
            self.dirty = True
            self.refresh()
            self.statusBar().showMessage("Última edición de bordillos deshecha.")

    def visibility(self):
        self.canvas.highlight_curb(None)
        for item in self.canvas.issue_items:
            item.setVisible(self.show_issues.isChecked())
        for item in self.canvas.label_items:
            item.setVisible(self.show_labels.isChecked())
        if self.curbs_enabled:
            for i, item in enumerate(self.canvas.curb_items):
                curb = self.analysis.curbs[i]
                item.setVisible(self.show_curbs.isChecked() and (curb.enabled or self.show_removed.isChecked()))

    def change_mode(self):
        if self.manual:
            self.manual.change_mode()
        self.closure_start = None
        self.update_street_summary()
        self.canvas.clear_snap()
        self.canvas.clear_diagnostic()
        self.canvas.highlight_curb(None)
        removing = self.mode.currentData() == "CURB_REMOVE"
        if self.curbs_enabled:
            self.remove_tool_btn.setChecked(removing)
            self.remove_tool_btn.setText("Quitar bordillo · ACTIVO" if removing else "Quitar bordillo · clic en dibujo")
            if removing:
                self.show_curbs.setChecked(True)
        self.statusBar().showMessage(self.mode.currentText())
        if self.mode.currentData() == "RECOVER":
            self.inspector.setText("Pulsa dentro del hueco para comprobar si está cerrado y recuperarlo, o señalar los extremos abiertos cercanos.")
        elif removing:
            self.inspector.setText("QUITAR BORDILLO: el tramo bajo el cursor se resalta en rojo. Clic para quitar; Ctrl+Z para deshacer; Esc para salir.")
        elif self.mode.currentData().startswith("CURB_"):
            self.inspector.setText("Selecciona un tramo para revisar su tipo. Puedes dividirlo, quitarlo o añadir bordillos con el tipo elegido.")

    def switch_review_tab(self, index):
        self.pavement_actions.setVisible(index == 0)
        street_index = 2 if self.curbs_enabled else 1
        mode = "STREET" if index == street_index else "CURB_INSPECT" if self.curbs_enabled and index == 1 else "MARK" if self.manual and index == 2 else "INSPECT"
        self.mode.setCurrentIndex(self.mode.findData(mode))

    def snapshot(self):
        self.history.append([(f.material, f.confirmed, f.reason, f.finish, f.street) for f in self.analysis.faces])
        self.history = self.history[-100:]

    def snap_point(self, x, y):
        return self.canvas.snap_index.target(x, y, 10 / max(self.canvas.transform().m11(), 1e-10))[0]

    def hover_snap(self, x, y):
        if self.manual and self.analysis and self.mode.currentData() in self.manual.tools:
            self.manual.hover(x, y)
            return
        if self.mode.currentData() in {"CURB_INSPECT", "CURB_REMOVE", "CURB_SPLIT"} and self.analysis:
            removing = self.mode.currentData() == "CURB_REMOVE"
            index = self.canvas.curb_at(x, y, removing=removing)
            self.canvas.highlight_curb(index, removing=removing)
            if removing:
                if index is not None:
                    curb = self.analysis.curbs[index]
                    self.statusBar().showMessage(f"Clic para quitar bordillo #{index+1} · Tipo {curb.kind} · {curb.geometry.length*self.settings.meters_per_unit:.2f} m · Ctrl+Z: deshacer")
                else:
                    self.statusBar().showMessage("Quitar bordillo activo · Acércate a un tramo hasta que se resalte en rojo · Esc: salir")
            return
        if self.mode.currentData() not in {"CIERRE", "CONTORNO", "CURB_ADD"} or not self.drawing:
            return
        point, kind = self.canvas.snap_index.target(x, y, 10 / max(self.canvas.transform().m11(), 1e-10))
        self.canvas.show_snap(point, kind, self.closure_start)

    def canvas_click(self, x, y):
        if not self.drawing:
            return
        mode = self.mode.currentData()
        if self.manual and self.analysis and mode in self.manual.tools:
            self.manual.click(x, y)
            return
        if mode in {"CIERRE", "CONTORNO", "CURB_ADD"}:
            if mode == "CURB_ADD" and not self.analysis:
                return
            point = self.snap_point(x, y)
            if self.closure_start is None:
                self.closure_start = point
                self.statusBar().showMessage(f"Primer punto {point[0]:.3f}, {point[1]:.3f}. Haz clic en el segundo extremo.")
            else:
                start, self.closure_start = self.closure_start, None
                if Point(start).distance(Point(point)) < 1e-8:
                    return
                if mode == "CURB_ADD":
                    geometry = LineString([start, point])
                    if any(c.enabled and c.geometry.intersection(geometry).length > 1e-8 for c in self.analysis.curbs):
                        self.canvas.clear_snap()
                        self.error("El nuevo tramo se solapa con un bordillo activo. Edita o divide el existente.")
                        return
                    self.snapshot_curbs()
                    self.analysis.curbs.append(curbs.Curb(geometry, self.curb_kind.currentData(),
                                                         True, True, True, "Trazado manual con dos puntos."))
                    if not self.analysis.curbs_signature:
                        self.analysis.curbs_signature = curbs.surface_signature(self.analysis)
                    self.selected_curb = len(self.analysis.curbs)-1
                    self.dirty = True
                    self.refresh()
                    return
                self.extras.append(SourceLine(LineString([start, point]), mode, "CIERRE_MANUAL"))
                self.dirty = True
                self.reanalyze()
            return
        if not self.analysis:
            self.statusBar().showMessage("No se ha podido calcular el dibujo. Revisa el aviso inferior y vuelve a analizar.")
            return
        if mode in {"CURB_INSPECT", "CURB_SPLIT", "CURB_REMOVE"}:
            self.curb_click(x, y, mode == "CURB_SPLIT")
            return
        if mode == "CURB_SOURCE":
            p = Point(x, y)
            source = min(self.analysis.lines, key=lambda l: l.geometry.distance(p), default=None)
            reach = 10 / max(self.canvas.transform().m11(), 1e-10)
            if source is None or source.geometry.distance(p) > reach:
                self.statusBar().showMessage("Acércate a una línea del dibujo para añadir su bordillo.")
                return
            existing = union_all([c.geometry for c in self.analysis.curbs if c.enabled])
            parts = [g for g in line_parts(source.geometry.difference(existing)) if g.length > 1e-8]
            if not parts:
                self.statusBar().showMessage("La línea ya tiene bordillo. Selecciónalo para cambiar su tipo.")
                return
            self.snapshot_curbs()
            self.analysis.curbs.extend(curbs.Curb(g, self.curb_kind.currentData(), True, True, True,
                                                  "Añadido manualmente desde una línea de origen.") for g in parts)
            if not self.analysis.curbs_signature:
                self.analysis.curbs_signature = curbs.surface_signature(self.analysis)
            self.selected_curb = len(self.analysis.curbs)-1
            self.dirty = True
            self.refresh()
            return
        p = Point(x, y)
        face = next((f for f in self.analysis.faces if f.geometry.covers(p)), None)
        if face is None:
            if mode == "RECOVER":
                self.recover_at(p)
            else:
                self.statusBar().showMessage("No hay recinto disponible aquí. Usa «Recuperar recinto» para comprobar si está excluido o abierto.")
            return
        if mode == "RECOVER":
            self.selected = face.id
            self.table.selectRow(face.id-1)
            self.update_inspector()
            self.statusBar().showMessage(f"El recinto #{face.id} ya está disponible. Selecciona un pavimento para sombrearlo.")
            return
        self.selected = face.id
        if mode in {"STREET", "STREET_REMOVE"}:
            if not face.shaded:
                self.statusBar().showMessage("Solo se pueden agrupar sombreados confirmados.")
                return
            name = self.street_choice.currentData() or ""
            if mode == "STREET_REMOVE":
                if not name or face.street != name:
                    self.statusBar().showMessage("Pulsa un sombreado rayado de la calle activa para quitarlo.")
                    return
                name = ""
            if face.street != name:
                self.snapshot()
                face.street = name
                self.dirty = True
            self.update_street_summary()
            self.table.selectRow(face.id-1)
            self.statusBar().showMessage(f"Sombreado #{face.id} · {name or 'Sin calle'}")
            return
        if mode == "SEED":
            self.snapshot()
            face.finish = ""
            face.material, face.confirmed = "CALZADA", True
            face.reason = "Calzada indicada manualmente."
            propose(self.analysis, face.id-1)
            self.dirty = True
        elif mode in CATEGORIES or mode in self.settings.finishes:
            self.snapshot()
            face.finish = mode if mode in self.settings.finishes else ""
            face.material = self.settings.finishes[mode][1] if face.finish else mode
            face.confirmed = mode != "SIN ASIGNAR"
            if not face.shaded:
                face.street = ""
            face.reason = "Asignación manual."
            self.dirty = True
        self.refresh()
        self.table.selectRow(face.id-1)
        if mode in CATEGORIES or mode in self.settings.finishes:
            self.statusBar().showMessage(f"Recinto #{face.id}: {self.settings.pavement_name(self.settings.face_key(face))} asignado. El sombreado se muestra en la vista previa.")

    def select_row(self):
        row = self.table.currentRow()
        if self.analysis and row >= 0:
            self.selected = self.analysis.faces[row].id
            self.canvas.recolor(self.analysis, self.selected)
            self.update_inspector()

    def update_inspector(self):
        if self.analysis and self.selected and self.selected <= len(self.analysis.faces):
            face = self.analysis.faces[self.selected-1]
            key = self.settings.face_key(face)
            area = self.analysis.area(face)
            section = self.settings.sections.get(key)
            section_note = ""
            if face.shaded:
                if section:
                    thickness = total_thickness(section)
                    section_note = f" · {area*thickness:,.2f} m³ · {section['subgrade']}"
                else:
                    section_note = " · Sin sección"
            self.inspector.setText(f"#{face.id} · {self.settings.pavement_name(key)} · {area:,.2f} m²{section_note} · {face.street or 'Sin calle'} · {'Confirmado' if face.confirmed else 'Pendiente de revisión'}\n{face.reason}")
            self.canvas.recolor(self.analysis, self.selected)

    def confirm_one(self):
        if not self.analysis or not self.selected:
            return
        face = self.analysis.faces[self.selected-1]
        if face.material == "SIN ASIGNAR":
            self.error("Selecciona un pavimento en la herramienta activa y haz clic en el recinto.")
            return
        self.snapshot()
        face.confirmed = True
        face.reason = "Propuesta confirmada por el usuario."
        self.dirty = True
        self.refresh()

    def confirm_all(self):
        if not self.analysis:
            return
        candidates = [f for f in self.analysis.faces if not f.confirmed and f.material != "SIN ASIGNAR"]
        if not candidates:
            return
        answer = QMessageBox.question(self, "Confirmar propuestas", f"Se confirmarán {len(candidates)} recintos con propuesta. Hazlo después de revisar sus límites y pavimentos.\n\n¿Confirmar estas propuestas?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.snapshot()
            for face in candidates:
                face.confirmed, face.reason = True, "Propuesta confirmada por el usuario."
            self.dirty = True
            self.refresh()

    def undo(self):
        if not self.analysis or not self.history:
            return
        previous = self.history.pop()
        if isinstance(previous, tuple) and previous[0] == "create_street":
            self.settings.streets.remove(previous[1])
            self.dirty = True
            self.refresh()
            return
        if isinstance(previous, tuple) and previous[0] == "rename":
            self.apply_street_name(previous[2], previous[1])
            return
        for face, row in zip(self.analysis.faces, previous):
            face.material, face.confirmed, face.reason, face.finish, face.street = row
        self.dirty = True
        self.refresh()

    def undo_closure(self):
        if self.extras:
            self.extras.pop()
            self.dirty = True
            self.reanalyze()

    def reanalyze(self):
        if not self.drawing:
            return
        saved = [{"key": face_key(f), "material": f.material, "confirmed": f.confirmed, "finish": f.finish, "street": f.street} for f in self.analysis.faces] if self.analysis else []
        old_curbs = deepcopy(self.analysis.curbs) if self.analysis else []
        old_signature = self.analysis.curbs_signature if self.analysis else ""
        def done(payload):
            result, issue = payload
            self.analysis = result
            if result:
                restore_faces(result, saved)
                result.curbs, result.curbs_signature = old_curbs, old_signature
            self.selected_curb, self.curb_history = None, []
            self.history, self.selected, self.dirty = [], None, True
            self.refresh()
            if issue:
                self.messages.setPlainText(issue)
                self.statusBar().showMessage("No se pudo recalcular. Revisa el aviso.")
            else:
                self.statusBar().showMessage(f"Recálculo terminado: {len(result.faces)} recintos disponibles. Se conservan las asignaciones de los recintos que no han cambiado.")
        def action():
            try:
                return analyze(self.drawing, self.settings, self.extras), None
            except ValueError as exc:
                return None, str(exc)
        self.busy(action, done, "Recalculando recintos…")

    def save(self):
        if not self.analysis:
            self.error("Abre y analiza un dibujo antes de guardar el proyecto.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Guardar proyecto", str(self.project or self.source.with_suffix(".pavimenta.json")), "Proyecto PAVIMENTA (*.pavimenta.json)")
        if path:
            try:
                save_project(path, self.source, self.analysis, self.extras)
                self.project, self.dirty = Path(path), False
                self.statusBar().showMessage("Proyecto guardado con sus asignaciones y cierres.")
            except Exception as exc:
                self.error(str(exc))

    def open_project(self):
        if not self.can_replace():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir proyecto", "", "Proyecto PAVIMENTA (*.pavimenta.json)")
        if path:
            try:
                source, settings, extras, saved = read_project(path)
                self.settings = settings
                self.load(source, extras, saved, Path(path))
            except Exception as exc:
                self.error(str(exc))

    def export(self):
        if not self.analysis:
            return
        exportable = [f for f in self.analysis.faces if f.confirmed and f.material not in {"SIN ASIGNAR", "EXCLUIR"}]
        manual_count = sum(curbs.manual_active(c) for c in self.analysis.curbs)
        if not exportable and not manual_count:
            self.error("Todavía no hay pavimentos asignados o confirmados. Elige «Asignar · Pavimento» y haz clic dentro de un recinto cerrado.")
            return
        pending = sum(not f.confirmed or f.material == "SIN ASIGNAR" for f in self.analysis.faces)
        if pending or not self.analysis.contour_complete:
            notes = []
            if not self.analysis.contour_complete:
                notes.append("El límite global no se ha verificado. La salida contiene recintos locales revisados y puede no representar toda la actuación.")
            if pending:
                notes.append(f"Hay {pending} recintos sin confirmar o asignar; se omitirán.")
            answer = QMessageBox.question(self, "Exportación por recintos", "\n\n".join(notes) + f"\n\n¿Exportar los {len(exportable)} recintos confirmados y {manual_count} bordillos manuales?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        dialog = QDialog(self)
        dialog.setWindowTitle("Exportar pavimentos y mediciones")
        form = QFormLayout(dialog)
        pattern = QComboBox()
        pattern.addItems(["SOLID", "ANSI31", "ANSI32", "AR-CONC"])
        scale = QDoubleSpinBox()
        scale.setDecimals(4)
        scale.setRange(.0001, 100000)
        scale.setValue(1)
        angle = QDoubleSpinBox()
        angle.setRange(0, 360)
        angle.setValue(45)
        form.addRow("Patrón (editable en AutoCAD)", pattern)
        form.addRow("Escala del patrón (unidades CAD)", scale)
        form.addRow("Ángulo (°)", angle)
        include_groups = QCheckBox("Agrupar sombreados por calles en CAD")
        include_groups.setChecked(False)
        form.addRow(include_groups)
        include_measurements = QCheckBox("Incluir Excel de mediciones y CSV de secciones")
        include_measurements.setChecked(True)
        form.addRow(include_measurements)
        metrics = measure(self.analysis)
        note = QLabel(f"{manual_count} bordillos manuales · {metrics.area:.2f} m² confirmados · {metrics.volume:.2f} m³ geométricos.\n"
                      f"{metrics.missing_area:.2f} m² sin sección: no se calcula su volumen.\n"
                      "Inserta el CAD en 0,0,0 con escala 1 y giro 0.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if not dialog.exec():
            return
        path, selected_filter = QFileDialog.getSaveFileName(self, "Guardar sombreados", str(self.source.with_name(self.source.stem + f"_PAVIMENTA_{__version__}.dxf")), "DXF (*.dxf);;DWG · requiere ODA (*.dwg)")
        if not path:
            return
        path = Path(path)
        if path.suffix.lower() not in {".dxf", ".dwg"}:
            path = path.with_suffix(".dwg" if "requiere ODA" in selected_filter else ".dxf")
        # File dialogs already confirm overwriting CAD; confirm the companion too.
        csv_path = path.with_suffix(".csv")
        section_csv_path = path.with_name(path.stem + "_secciones.csv")
        workbook_path = path.with_name(path.stem + "_mediciones.xlsx")
        reports = [csv_path] + ([workbook_path, *report_paths(section_csv_path)] if include_measurements.isChecked() else [])
        for report in reports:
            if report.exists() and QMessageBox.question(self, "Informe existente", f"¿Reemplazar también {report.name}?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        pat, scl, ang = pattern.currentText(), scale.value(), angle.value()
        with_groups = include_groups.isChecked()
        with_measurements = include_measurements.isChecked()
        def action():
            count = export_hatches(self.analysis, path, self.source, self.oda, pattern=pat, scale=scl, angle=ang, manual_only=True, include_street_groups=with_groups)
            try:
                self.write_csv(csv_path)
                if with_measurements:
                    write_workbook(metrics, workbook_path)
                    write_reports(metrics, section_csv_path)
                return count, None
            except Exception as exc:
                return count, str(exc)
        def done(result):
            count, csv_error = result
            message = f"{count} sombreados y {manual_count} bordillos manuales exportados a:\n{path}"
            message += f"\n\nNo se pudo guardar algún informe: {csv_error}" if csv_error else "\n\nInformes:\n" + "\n".join(str(p) for p in reports)
            QMessageBox.information(self, "Exportación terminada", message)
            self.statusBar().showMessage(f"Exportados {count} sombreados y {manual_count} bordillos. El origen se conserva.")
        self.busy(action, done, "Creando sombreados…")

    def write_csv(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(["Recinto", "Pavimento", "Superficie_m2", "Confirmado", "Exportado", "Contorno_global_verificado", "Observación", "Función", "Calle", "Espesor_total_m", "Volumen_m3", "Explanada", "Estado_sección"])
            for face in self.analysis.faces:
                exported = face.confirmed and face.material not in {"SIN ASIGNAR", "EXCLUIR"}
                section = self.settings.sections.get(self.settings.face_key(face)) if exported else None
                thickness = total_thickness(section) if section else None
                writer.writerow([face.id, self.settings.pavement_name(self.settings.face_key(face)), f"{self.analysis.area(face):.4f}".replace(".", ","), "Sí" if face.confirmed else "No", "Sí" if exported else "No", "Sí" if self.analysis.contour_complete else "No", face.reason, face.material, face.street if exported else "",
                                 f"{thickness:.4f}".replace(".", ",") if section else "",
                                 f"{self.analysis.area(face)*thickness:.4f}".replace(".", ",") if section else "",
                                 section["subgrade"] if section else "", "Definida" if section else "Sin sección" if exported else "No medido"])

    def write_curb_csv(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(["Tramo", "Tipo", "Capa", "Longitud_m", "Activo", "Confirmado", "Exportado", "Observación"])
            for i, curb in enumerate(self.analysis.curbs):
                writer.writerow([i+1, curb.kind, "BORDILLO_"+curb.kind,
                                 f"{curb.geometry.length*self.settings.meters_per_unit:.4f}".replace(".", ","),
                                 "Sí" if curb.enabled else "No", "Sí" if curb.confirmed else "No",
                                 "Sí" if curb.enabled and curb.confirmed else "No", curb.reason])

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.statusBar().showMessage("Espera a que termine el cálculo para cerrar la aplicación.")
            event.ignore()
        elif self.can_replace():
            event.accept()
        else:
            event.ignore()


def main():
    log_dir = Path.home() / ".pavimenta"
    log_dir.mkdir(exist_ok=True)
    logging.basicConfig(filename=log_dir / "pavimenta.log", level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
