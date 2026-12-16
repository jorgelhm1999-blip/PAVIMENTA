"""Section editor and live quantity review, independent of CAD geometry tools."""
from copy import deepcopy
from math import isfinite, fsum

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QBrush
from PySide6.QtWidgets import (
    QDialog, QWidget, QLabel, QComboBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QHBoxLayout, QHeaderView, QAbstractItemView, QDialogButtonBox,
    QMessageBox, QTabWidget,
)

from .sections import SUBGRADES, validate_section, total_thickness, measure

COLORS = ("#64788d", "#bcb39e", "#d7b267", "#86b9ae", "#a792c9", "#d18c76", "#81a3d3")


def format_num(value, places=2):
    if value is None:
        return "—"
    return f"{value:,.{places}f}".replace(",", " ").replace(".", ",")


def parse_thickness(value):
    try:
        number = float(value.strip().replace(",", "."))
        return number if isfinite(number) and number > 0 else None
    except (ValueError, AttributeError):
        return None


class SectionPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 300)
        self.layers = []
        self.subgrade = ""

    def set_section(self, layers, subgrade):
        self.layers, self.subgrade = layers, subgrade
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#101927"))
        p.setPen(QColor("#c4d2e1"))
        p.drawText(QRectF(8, 8, self.width()-16, 24), Qt.AlignmentFlag.AlignCenter,
                   "SECCIÓN CONSTRUCTIVA")
        x, width = 24, self.width()-48
        y, ground_height = 54., 54.
        depth = max(60., self.height()-148.)
        total = fsum(layer[1] for layer in self.layers if layer[1] is not None)
        if total > 0:
            for i, (_, t) in enumerate(self.layers):
                if t is None:
                    continue
                height = depth * t / total
                rect = QRectF(x, y, width, height)
                p.fillRect(rect, QColor(COLORS[i % len(COLORS)]))
                if height > 20:
                    p.setPen(QColor("#101927"))
                    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{i+1}  ·  {format_num(t, 3)} m")
                y += height
        else:
            p.setPen(QColor("#8fa4bf"))
            p.drawText(QRectF(x, y, width, depth), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       "Añade las capas y sus espesores")
            y += depth
        ground = QRectF(x, y, width, ground_height)
        p.fillRect(ground, QColor("#5e5147"))
        p.fillRect(ground, QBrush(QColor("#a89179"), Qt.BrushStyle.BDiagPattern))
        p.setPen(QPen(QColor("#d7c3a6"), 1.5))
        p.drawLine(ground.topLeft(), ground.topRight())
        p.fillRect(QRectF(x+5, y+14, width-10, 26), QColor("#5e5147"))
        p.setPen(QColor("#f4e3ce"))
        p.drawText(ground, Qt.AlignmentFlag.AlignCenter, f"EXPLANADA  {self.subgrade or '—'}")
        p.setPen(QColor("#8fa4bf"))
        p.drawText(QRectF(x, y+ground_height+5, width, 30),
                   Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, "Capas proporcionales · explanada esquemática")
        p.end()


class SectionsDialog(QDialog):
    def __init__(self, settings, analysis=None, parent=None, initial_key=None):
        super().__init__(parent)
        self.setWindowTitle("Secciones constructivas")
        self.resize(960, 590)
        self.settings = settings
        self.sections = deepcopy(settings.sections)
        self.areas = {}
        if analysis:
            for face in analysis.faces:
                if face.shaded:
                    key = settings.face_key(face)
                    self.areas[key] = self.areas.get(key, 0.) + analysis.area(face)
        self.current_key = None
        self.loading = False
        root = QVBoxLayout(self)
        intro = QLabel("Define una sección para cada tipo de pavimento. El orden de las capas va desde la superficie hasta la explanada compactada.")
        intro.setWordWrap(True)
        root.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel("Tipo de pavimento"))
        self.pavement = QComboBox()
        for key in settings.pavement_keys():
            self.pavement.addItem(settings.pavement_name(key), key)
        row.addWidget(self.pavement, 1)
        self.defined_label = QLabel()
        row.addWidget(self.defined_label)
        root.addLayout(row)
        content = QHBoxLayout()
        preview_column = QVBoxLayout()
        self.preview = SectionPreview()
        preview_column.addWidget(self.preview, 1)
        self.stats = QLabel()
        self.stats.setWordWrap(True)
        preview_column.addWidget(self.stats)
        content.addLayout(preview_column, 1)
        editor = QVBoxLayout()
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Orden", "Material / descripción", "Espesor (m)"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        editor.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        for name, callback in (
                ("Añadir", self.add_layer), ("Duplicar", self.duplicate_layer),
                ("Eliminar", self.remove_layer), ("↑ Subir", lambda: self.move_layer(-1)),
                ("↓ Bajar", lambda: self.move_layer(1))):
            button = QPushButton(name)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        editor.addLayout(buttons)
        base = QHBoxLayout()
        base.addWidget(QLabel("Explanada compactada"))
        self.subgrade = QComboBox()
        self.subgrade.addItem("Seleccionar E1 / E2 / E3…", "")
        for value in SUBGRADES:
            self.subgrade.addItem(value, value)
        base.addWidget(self.subgrade, 1)
        editor.addLayout(base)
        note = QLabel("La explanada siempre queda en la base. Se mide en m², pues su categoría no determina un espesor. Si existe una capa de suelo tratado o seleccionado de espesor definido, añádela como material.")
        note.setWordWrap(True)
        editor.addWidget(note)
        clear = QPushButton("Dejar este pavimento sin sección")
        clear.setAutoDefault(False)
        clear.clicked.connect(self.clear_section)
        editor.addWidget(clear)
        content.addLayout(editor, 2)
        root.addLayout(content, 1)
        save = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save.button(QDialogButtonBox.StandardButton.Save).setText("Guardar secciones")
        save.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        save.accepted.connect(self.accept)
        save.rejected.connect(self.reject)
        root.addWidget(save)
        self.table.itemChanged.connect(self.update_preview)
        self.subgrade.currentIndexChanged.connect(self.update_preview)
        idx = self.pavement.findData(initial_key)
        self.pavement.setCurrentIndex(max(0, idx))
        self.load_section(self.pavement.currentData())
        self.pavement.currentIndexChanged.connect(self.switch_section)

    def read_rows(self):
        return [(self.table.item(i, 1).text() if self.table.item(i, 1) else "",
                 self.table.item(i, 2).text() if self.table.item(i, 2) else "")
                for i in range(self.table.rowCount())]

    def set_rows(self, rows, selected=-1):
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for i, (material, thickness) in enumerate(rows):
            order = QTableWidgetItem(str(i+1))
            order.setFlags(order.flags() & ~Qt.ItemFlag.ItemIsEditable)
            order.setBackground(QColor(COLORS[i % len(COLORS)]))
            order.setForeground(QColor("#101927"))
            self.table.setItem(i, 0, order)
            self.table.setItem(i, 1, QTableWidgetItem(str(material)))
            self.table.setItem(i, 2, QTableWidgetItem(str(thickness)))
        if 0 <= selected < len(rows):
            self.table.selectRow(selected)
        self.table.blockSignals(False)
        self.update_preview()

    def load_section(self, key):
        self.loading = True
        self.current_key = key
        section = self.sections.get(key)
        self.subgrade.setCurrentIndex(self.subgrade.findData(section["subgrade"]) if section else 0)
        rows = [(layer["material"], str(layer["thickness_m"]).replace(".", ","))
                for layer in section["layers"]] if section else []
        self.set_rows(rows)
        self.loading = False
        self.update_preview()

    def draft_section(self):
        rows = self.read_rows()
        subgrade = self.subgrade.currentData()
        if not rows and not subgrade:
            return None
        section = {"layers": [{"material": name.strip(), "thickness_m": parse_thickness(t)} for name, t in rows],
                   "subgrade": subgrade}
        validate_section(section)
        return section

    def commit_current(self):
        try:
            section = self.draft_section()
        except ValueError as exc:
            QMessageBox.warning(self, "Sección incompleta", str(exc))
            return False
        if section is None:
            self.sections.pop(self.current_key, None)
        else:
            self.sections[self.current_key] = section
        return True

    def switch_section(self):
        key = self.pavement.currentData()
        if key == self.current_key:
            return
        if not self.commit_current():
            self.pavement.blockSignals(True)
            self.pavement.setCurrentIndex(self.pavement.findData(self.current_key))
            self.pavement.blockSignals(False)
            return
        self.load_section(key)

    def add_layer(self):
        rows = self.read_rows()
        rows.append(("", ""))
        self.set_rows(rows, len(rows)-1)
        self.table.setCurrentCell(len(rows)-1, 1)
        self.table.editItem(self.table.item(len(rows)-1, 1))

    def duplicate_layer(self):
        i = self.table.currentRow()
        rows = self.read_rows()
        if 0 <= i < len(rows):
            rows.insert(i+1, rows[i])
            self.set_rows(rows, i+1)

    def remove_layer(self):
        i = self.table.currentRow()
        rows = self.read_rows()
        if 0 <= i < len(rows):
            rows.pop(i)
            self.set_rows(rows, min(i, len(rows)-1))

    def move_layer(self, step):
        i = self.table.currentRow()
        rows = self.read_rows()
        other = i+step
        if 0 <= i < len(rows) and 0 <= other < len(rows):
            rows[i], rows[other] = rows[other], rows[i]
            self.set_rows(rows, other)

    def clear_section(self):
        self.subgrade.setCurrentIndex(0)
        self.set_rows([])

    def update_preview(self):
        if self.loading:
            return
        rows = [(name, parse_thickness(t)) for name, t in self.read_rows()]
        self.preview.set_section(rows, self.subgrade.currentData())
        area = self.areas.get(self.current_key, 0.)
        defined = len(self.sections) - (self.current_key in self.sections)
        try:
            section = self.draft_section()
            defined += section is not None
            thickness = total_thickness(section) if section else None
        except ValueError:
            thickness = None
        self.defined_label.setText(f"{defined}/{len(self.settings.pavement_keys())} definidas")
        self.stats.setText(f"Superficie confirmada: {format_num(area)} m²\n"
                           f"Espesor total: {format_num(thickness, 4)} m\n"
                           f"Volumen de capas: {format_num(area*thickness if thickness is not None else None)} m³")

    def accept(self):
        if self.commit_current():
            super().accept()


class MeasurementsDialog(QDialog):
    def __init__(self, analysis, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Mediciones · superficies y volúmenes")
        self.resize(1040, 580)
        self.measurements = m = measure(analysis)
        self.export_requested = False
        root = QVBoxLayout(self)
        summary = QLabel(f"Superficie confirmada: {format_num(m.area)} m²    |    Volumen de capas definidas: {format_num(m.volume)} m³")
        summary.setStyleSheet("font-weight:700;font-size:16px")
        summary.setWordWrap(True)
        root.addWidget(summary)
        note = QLabel(f"Sin sección: {format_num(m.missing_area)} m² ({m.missing_count} recintos) · {m.pending_count} recintos pendientes de confirmar. "
                      + ("" if m.verified else "Límite global sin verificar. ")
                      + "Volumen teórico = superficie en planta × espesor. La explanada se mide en m².")
        note.setWordWrap(True)
        root.addWidget(note)
        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        def table(title, headers, rows):
            widget = QTableWidget(len(rows), len(headers))
            widget.setHorizontalHeaderLabels(headers)
            widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            widget.verticalHeader().hide()
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    widget.setItem(i, j, QTableWidgetItem(str(value)))
            widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            widget.horizontalHeader().setStretchLastSection(True)
            tabs.addTab(widget, title)

        table("Por calle y pavimento", ["Calle", "Pavimento", "Recintos", "m²", "Explanada", "Espesor (m)", "m³", "Estado"],
              [(r.street or "Sin calle", r.pavement, r.count, format_num(r.area),
                r.subgrade or "—", format_num(r.thickness, 4), format_num(r.volume), "Sin sección" if r.thickness is None else "Definida") for r in m.surfaces])
        table("Desglose de capas", ["Calle", "Pavimento", "Orden", "Material", "Espesor (m)", "m²", "m³"],
              [(r.street or "Sin calle", r.pavement, r.order, r.material, format_num(r.thickness, 4),
                format_num(r.area), format_num(r.volume)) for r in m.layers])
        table("Total por material", ["Ámbito", "Calle", "Material", "Unidad", "Medición"],
              [(r.scope, r.street or ("Sin calle" if r.scope == "Calle" else "—"), r.material, r.unit, format_num(r.quantity)) for r in m.materials])
        buttons = QHBoxLayout()
        buttons.addStretch()
        export = QPushButton("Exportar mediciones (CSV)…")
        export.setObjectName("primary")
        export.clicked.connect(self.request_export)
        buttons.addWidget(export)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        root.addLayout(buttons)

    def request_export(self):
        self.export_requested = True
        self.accept()
