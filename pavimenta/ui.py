import csv
import json
import logging
from pathlib import Path
import sys
import tempfile
import threading

from PySide6.QtCore import Qt, Signal, QThread, QSettings, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QBrush, QIcon, QPixmap, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QComboBox, QSplitter, QGraphicsView, QGraphicsScene,
    QGraphicsPathItem, QFileDialog, QMessageBox, QGroupBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QTextEdit,
    QDialog, QFormLayout, QDoubleSpinBox, QLineEdit, QDialogButtonBox,
    QProgressBar, QInputDialog, QProgressDialog,
)
from shapely.geometry import Point, LineString
from shapely.ops import nearest_points
from shapely import union_all

from . import __version__
from .model import Settings, CATEGORIES, SourceLine, DEFAULT_LAYERS, normalize_layer
from .cad import load_drawing, export_hatches
from .geometry import analyze, propose
from .demo import create_demo
from .project import save_project, read_project, restore_faces, face_key
from . import ai
from .credentials import protect_key,unprotect_key


STYLE = """
QMainWindow, QDialog { background: #101927; color: #e6edf6; }
QWidget { font-family: 'Segoe UI'; font-size: 13px; }
QLabel { color: #d6e0ed; }
QGroupBox { color: #9fb0c6; border: 1px solid #2b3a50; border-radius: 9px; margin-top: 15px; padding: 14px 10px 10px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; }
QPushButton { color: #e6edf6; background: #24344b; border: 1px solid #354963; border-radius: 6px; padding: 8px 11px; }
QPushButton:hover { background: #354d6b; }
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
        self.items_by_id = {}
        self.issue_items = []
        self.label_items = []
        self.source_items = []

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1/1.2
        if 1e-5 < self.transform().m11()*factor < 1e6:
            self.scale(factor, factor)

    def mousePressEvent(self, event):
        if event.button() in {Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton}:
            self.pan = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.LeftButton:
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
            super().mouseMoveEvent(event)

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
        self.scene().clear()
        self.items_by_id, self.issue_items, self.label_items, self.source_items = {}, [], [], []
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
            item.setToolTip(f"#{face.id} · {CATEGORIES[face.material][0]} · {analysis.area(face):,.2f} m²\n{face.reason}")
            self.scene().addItem(item)
            self.items_by_id[face.id] = item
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

    def recolor(self, analysis, selected=None):
        for face in analysis.faces:
            item = self.items_by_id[face.id]
            color = QColor(CATEGORIES[face.material][1])
            color.setAlpha(215 if face.confirmed else 25 if face.material == "SIN ASIGNAR" else 130)
            item.setBrush(QBrush(color))
            pen = QPen(QColor("#69ffd0" if face.id == selected else "#192c40"), 3 if face.id == selected else 1)
            pen.setCosmetic(True)
            if not face.confirmed:
                pen.setStyle(Qt.PenStyle.DashLine)
            item.setPen(pen)
            item.setToolTip(f"#{face.id} · {CATEGORIES[face.material][0]}\n{face.reason}")

    def fit_all(self):
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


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
        layout.addLayout(form)
        self.table = QTableWidget(len(DEFAULT_LAYERS), 2)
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
                if normalize_layer(layer) in {normalize_layer(k) for k in mapping}:
                    raise ValueError("Cada capa debe tener una única función.")
                mapping[layer] = self.table.item(i, 1).text()
        settings = Settings(self.tol.value()/factor, self.curve.value()/factor, self.area.value(), factor, mapping)
        settings.validate()
        return settings, self.oda.text().strip()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"PAVIMENTA {__version__} · Pavimentos de urbanización")
        self.setWindowIcon(app_icon())
        self.resize(1380, 900)
        self.settings = Settings()
        self.preferences = QSettings("PAVIMENTA", "PAVIMENTA")
        self.oda = self.preferences.value("oda", "")
        self.analysis, self.drawing, self.source, self.project = None, None, None, None
        self.extras, self.history = [], []
        self.selected, self.closure_start = None, None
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
        self.subtitle = QLabel("Delimita · revisa · sombrea     /     DWG y DXF en coordenadas originales")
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
        self.mode.addItem("Añadir cierre · dos puntos", "CIERRE")
        self.mode.addItem("Cerrar CONTORNO · dos puntos", "CONTORNO")
        self.mode.currentIndexChanged.connect(self.change_mode)
        tl.addWidget(self.mode)
        hint = QLabel("Clic: seleccionar o asignar\nRueda: zoom · botón derecho: desplazar\nCierres: dos clics cerca de los extremos")
        hint.setStyleSheet("color:#8fa4bf;font-size:12px")
        hint.setWordWrap(True)
        tl.addWidget(hint)
        for text, action in [("Confirmar propuesta seleccionada", self.confirm_one), ("Confirmar todas las propuestas…", self.confirm_all), ("Deshacer último cambio", self.undo), ("Deshacer último cierre", self.undo_closure), ("Volver a analizar", self.reanalyze)]:
            btn = QPushButton(text)
            btn.clicked.connect(action)
            tl.addWidget(btn)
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
        side.addWidget(group, 1)
        left.setMinimumWidth(340)
        splitter.addWidget(left)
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
        controls.addStretch()
        rl.addLayout(controls)
        self.canvas = Canvas()
        self.canvas.clicked.connect(self.canvas_click)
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
            self.load(path)

    def load(self, path, extras=None, saved=None, project=None):
        extras = [] if extras is None else extras
        def action():
            drawing = load_drawing(path, self.settings, self.oda)
            # Keep raw drawing visible on a contour error so manual closure works.
            try:
                result = analyze(drawing, self.settings, extras)
                return drawing, result, None
            except ValueError as exc:
                return drawing, None, str(exc)
        def done(payload):
            self.drawing, self.analysis, issue = payload
            self.source, self.extras, self.project = Path(path), extras, project
            self.selected, self.history, self.dirty = None, [], False
            self.ai_runs,self.ai_notes=0,""
            self.ai_run_btn.setText("Proponer pavimentos con IA")
            self.ai_status.setText("IA sin ejecutar · Revisa los cierres antes de activarla")
            if saved and self.analysis:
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
        previous=[(f.material,f.confirmed,f.reason) for f in self.analysis.faces]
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
                self.load(self.source, self.extras)

    def refresh(self, fit=False):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.analysis.faces) if self.analysis else 0)
        if self.analysis:
            for row, face in enumerate(self.analysis.faces):
                for col, value in enumerate([str(face.id), CATEGORIES[face.material][0], f"{self.analysis.area(face):.2f}", "✓" if face.confirmed else "·"]):
                    cell = QTableWidgetItem(value)
                    if col == 1:
                        cell.setForeground(QColor(CATEGORIES[face.material][1]))
                    self.table.setItem(row, col, cell)
            count = sum(f.confirmed and f.material != "SIN ASIGNAR" for f in self.analysis.faces)
            total = self.analysis.domain.area*self.analysis.settings.meters_per_unit**2
            limit_text = (f"Contorno verificado: {total:,.2f} m²" if self.analysis.contour_complete else
                          f"Contorno abierto · trabajo por recintos\nÁrea de recintos cerrados: {total:,.2f} m²")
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
        self.visibility()
        self.update_inspector()
        if not self.selected:
            self.inspector.setText("Elige «Asignar · Pavimento» y haz clic dentro de un recinto. Los círculos rojos marcan extremos abiertos.")

    def visibility(self):
        for item in self.canvas.issue_items:
            item.setVisible(self.show_issues.isChecked())
        for item in self.canvas.label_items:
            item.setVisible(self.show_labels.isChecked())

    def change_mode(self):
        self.closure_start = None
        self.statusBar().showMessage(self.mode.currentText())

    def snapshot(self):
        self.history.append([(f.material, f.confirmed, f.reason) for f in self.analysis.faces])
        self.history = self.history[-100:]

    def snap_point(self, x, y):
        candidates = self.analysis.lines if self.analysis else self.drawing.lines
        p = Point(x, y)
        best = min(candidates, key=lambda l: l.geometry.distance(p), default=None)
        reach = 10 / max(self.canvas.transform().m11(), 1e-10)
        if best and best.geometry.distance(p) <= reach:
            coords = list(best.geometry.coords)
            endpoint = min([Point(coords[0]), Point(coords[-1])], key=p.distance)
            if p.distance(endpoint) <= reach:
                return endpoint.coords[0]
            return nearest_points(p, best.geometry)[1].coords[0]
        return x, y

    def canvas_click(self, x, y):
        if not self.drawing:
            return
        mode = self.mode.currentData()
        if mode in {"CIERRE", "CONTORNO"}:
            point = self.snap_point(x, y)
            if self.closure_start is None:
                self.closure_start = point
                self.statusBar().showMessage(f"Primer punto {point[0]:.3f}, {point[1]:.3f}. Haz clic en el segundo extremo.")
            else:
                start, self.closure_start = self.closure_start, None
                if Point(start).distance(Point(point)) < 1e-8:
                    return
                self.extras.append(SourceLine(LineString([start, point]), mode, "CIERRE_MANUAL"))
                self.dirty = True
                self.reanalyze()
            return
        if not self.analysis:
            self.statusBar().showMessage("No se ha podido calcular el dibujo. Revisa el aviso inferior y vuelve a analizar.")
            return
        p = Point(x, y)
        face = next((f for f in self.analysis.faces if f.geometry.covers(p)), None)
        if face is None:
            self.statusBar().showMessage("Aquí no hay un recinto cerrado disponible. Añade cierres en sus bordes." if not self.analysis.contour_complete else
                                        "El punto está fuera del contorno, en una exclusión o sobre una zona sin recinto.")
            return
        self.selected = face.id
        if mode == "SEED":
            self.snapshot()
            face.material, face.confirmed = "CALZADA", True
            face.reason = "Calzada indicada manualmente."
            propose(self.analysis, face.id-1)
            self.dirty = True
        elif mode in CATEGORIES:
            self.snapshot()
            face.material, face.confirmed = mode, mode != "SIN ASIGNAR"
            face.reason = "Asignación manual."
            self.dirty = True
        self.refresh()
        self.table.selectRow(face.id-1)
        if mode in CATEGORIES:
            self.statusBar().showMessage(f"Recinto #{face.id}: {CATEGORIES[face.material][0]} asignado. El sombreado se muestra en la vista previa.")

    def select_row(self):
        row = self.table.currentRow()
        if self.analysis and row >= 0:
            self.selected = self.analysis.faces[row].id
            self.canvas.recolor(self.analysis, self.selected)
            self.update_inspector()

    def update_inspector(self):
        if self.analysis and self.selected and self.selected <= len(self.analysis.faces):
            face = self.analysis.faces[self.selected-1]
            self.inspector.setText(f"#{face.id} · {CATEGORIES[face.material][0]} · {self.analysis.area(face):,.2f} m² · {'Confirmado' if face.confirmed else 'Pendiente de revisión'}\n{face.reason}")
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
        for face, row in zip(self.analysis.faces, previous):
            face.material, face.confirmed, face.reason = row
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
        saved = [{"key": face_key(f), "material": f.material, "confirmed": f.confirmed} for f in self.analysis.faces] if self.analysis else []
        def done(payload):
            result, issue = payload
            self.analysis = result
            if result:
                restore_faces(result, saved)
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
        if not exportable:
            self.error("Todavía no hay pavimentos asignados o confirmados. Elige «Asignar · Pavimento» y haz clic dentro de un recinto cerrado.")
            return
        pending = sum(not f.confirmed or f.material == "SIN ASIGNAR" for f in self.analysis.faces)
        if pending or not self.analysis.contour_complete:
            notes = []
            if not self.analysis.contour_complete:
                notes.append("CONTORNO_LIN no está cerrado: el límite global no se ha verificado. La salida contiene recintos locales revisados y puede no representar toda la actuación.")
            if pending:
                notes.append(f"Hay {pending} recintos sin confirmar o asignar; se omitirán.")
            answer = QMessageBox.question(self, "Exportación por recintos", "\n\n".join(notes) + f"\n\n¿Exportar los {len(exportable)} recintos confirmados?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        dialog = QDialog(self)
        dialog.setWindowTitle("Exportar pavimentos")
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
        note = QLabel("Salida: sombreados + límites cerrados por capa.\nElige DXF o DWG y se creará también un informe CSV.\nInserta el CAD de salida en 0,0,0 con escala 1 y giro 0.")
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
        if csv_path.exists() and QMessageBox.question(self, "Informe existente", f"¿Reemplazar también {csv_path.name}?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        pat, scl, ang = pattern.currentText(), scale.value(), angle.value()
        def action():
            count = export_hatches(self.analysis, path, self.source, self.oda, pattern=pat, scale=scl, angle=ang)
            try:
                self.write_csv(csv_path)
                return count, None
            except Exception as exc:
                return count, str(exc)
        def done(result):
            count, csv_error = result
            message = f"{count} sombreados exportados a:\n{path}"
            message += f"\n\nNo se pudo guardar el CSV: {csv_error}" if csv_error else f"\n\nMediciones y estado de todos los recintos:\n{csv_path}"
            QMessageBox.information(self, "Exportación terminada", message)
            self.statusBar().showMessage(f"Exportados {count} sombreados. El origen se conserva.")
        self.busy(action, done, "Creando sombreados…")

    def write_csv(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(["Recinto", "Pavimento", "Superficie_m2", "Confirmado", "Exportado", "Contorno_global_verificado", "Observación"])
            for face in self.analysis.faces:
                exported = face.confirmed and face.material not in {"SIN ASIGNAR", "EXCLUIR"}
                writer.writerow([face.id, CATEGORIES[face.material][0], f"{self.analysis.area(face):.4f}".replace(".", ","), "Sí" if face.confirmed else "No", "Sí" if exported else "No", "Sí" if self.analysis.contour_complete else "No", face.reason])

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
