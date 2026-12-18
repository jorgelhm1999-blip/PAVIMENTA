"""Interactive curb marking on selected drawing lines; no inferred curb types."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPen, QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QPushButton, QLabel, QComboBox, QCheckBox
from shapely import STRtree
from shapely.geometry import Point
from . import curbs


class ManualCurbs(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.canvas = window.canvas
        self.source_analysis = None
        self.preview = None
        self.overlays = []
        self.selected = None
        layout = QVBoxLayout(self)
        self.kind = QComboBox()
        for kind in curbs.MANUAL_TYPES:
            self.kind.addItem("Bordillo tipo " + kind, kind)
            self.kind.setItemData(self.kind.count()-1, QColor(curbs.CURB_TYPES[kind]), Qt.ItemDataRole.DecorationRole)
        self.kind.setCurrentIndex(self.kind.findData("III"))
        layout.addWidget(self.kind)
        self.tools = {}
        for label, mode in (("Marcar / desmarcar tramo", "MARK"), ("Quitar por clic", "ERASE"),
                            ("Dividir tramo marcado", "CUT")):
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda _, m=mode: self.activate(m))
            self.tools[mode] = button
            layout.addWidget(button)
        self.kind.activated.connect(lambda _: self.activate("MARK"))
        self.visible = QCheckBox("Mostrar bordillos marcados")
        self.visible.setChecked(True)
        self.visible.toggled.connect(self.visibility)
        layout.addWidget(self.visible)
        undo = QPushButton("Deshacer cambio de bordillo")
        undo.clicked.connect(window.undo_curb)
        layout.addWidget(undo)
        help_label = QLabel("Verde: marcar o cambiar tipo. Rojo: quitar. Pulsa de nuevo un tramo del mismo tipo para desmarcarlo. Para limitar un tramo, divídelo y quita la parte sobrante.")
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        layout.addStretch()

    def activate(self, mode):
        self.visible.setChecked(True)
        self.window.mode.setCurrentIndex(self.window.mode.findData(mode))
        self.change_mode()

    def change_mode(self):
        self.clear_preview()
        mode = self.window.mode.currentData()
        for key, button in self.tools.items():
            button.setChecked(mode == key)
        if mode in self.tools:
            self.visible.setChecked(True)
            self.window.inspector.setText(self.window.mode.currentText() + " · Ctrl+Z para deshacer · Esc para salir")

    def visibility(self):
        self.clear_preview()
        for item in self.overlays:
            item.setVisible(self.visible.isChecked())

    def draw(self, geom, color, width, z):
        pen = QPen(QColor(color), width)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        item = self.canvas.scene().addPath(self.canvas.path([geom.coords]), pen)
        item.setZValue(z)
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        return item

    def refresh(self, scene_reset=False):
        if not scene_reset:
            self.clear_preview()
            for item in self.overlays:
                self.canvas.scene().removeItem(item)
        self.overlays, self.preview = [], None
        analysis = self.window.analysis
        if analysis is not self.source_analysis:
            self.source_analysis = analysis
            self.sources = None
            self.selected = None
        if not analysis:
            self.summary.setText("Abre un dibujo para marcar tramos.")
            return
        self.active = [(i, c) for i, c in enumerate(analysis.curbs) if curbs.manual_active(c)]
        self.tree = STRtree([c.geometry for _, c in self.active])
        for i, c in self.active:
            selected = i == self.selected
            self.overlays.append(self.draw(c.geometry, "#ffffff" if selected else "#132032", 9 if selected else 7, 6 if selected else 4))
            self.overlays.append(self.draw(c.geometry, curbs.CURB_TYPES[c.kind], 5 if selected else 4, 7 if selected else 5))
        self.visibility()
        lengths = curbs.manual_lengths(analysis)
        self.summary.setText("Total del proyecto · sin reparto por calles\n" +
                             "\n".join(f"Tipo {k}   ·   {v:.2f} m" for k, v in lengths.items()) +
                             f"\nTotal   ·   {sum(lengths.values()):.2f} m")

    def clear_preview(self):
        if self.preview is not None:
            self.canvas.scene().removeItem(self.preview)
            self.preview = None

    def target(self, point):
        if not self.visible.isChecked():
            return None
        analysis = self.window.analysis
        mode = self.window.mode.currentData()
        reach = 11 / max(self.canvas.transform().m11(), 1e-10)
        def closest(tree):
            if not len(tree):
                return None, float("inf")
            idx = int(tree.nearest(point))
            return idx, tree.geometries[idx].distance(point)
        i, distance = closest(self.tree)
        if mode == "MARK":
            if self.sources is None:
                self.sources = STRtree(curbs.selectable_lines(analysis))
            source_id, gap = closest(self.sources)
            if gap <= reach and gap + 1e-7 < distance:
                geom = curbs.free_segment(self.sources.geometries[source_id], point, [c for _, c in self.active])
                if geom is not None:
                    return "Añadir", None, geom
        if i is None or distance > reach:
            return None
        idx, curb = self.active[i]
        action = ("Dividir" if mode == "CUT" else "Quitar" if mode == "ERASE" or
                  curb.kind == self.kind.currentData() else "Cambiar tipo")
        return action, idx, curb.geometry

    def hover(self, x, y):
        self.clear_preview()
        target = self.target(Point(x, y))
        if not target:
            self.window.statusBar().showMessage("Acércate a un tramo. Solo se modificará la línea resaltada.")
            return
        action, idx, geom = target
        color = {"Quitar": "#ff264c", "Dividir": "#ffe156"}.get(action, "#42ffad")
        self.preview = self.draw(geom, color, 6, 9)
        kind = self.kind.currentData() if action in ("Añadir", "Cambiar tipo") else self.window.analysis.curbs[idx].kind
        self.window.statusBar().showMessage(f"{action} · tipo {kind} · {geom.length*self.window.settings.meters_per_unit:.2f} m")

    def click(self, x, y):
        self.clear_preview()
        point = Point(x, y)
        target = self.target(point)
        if not target:
            self.window.statusBar().showMessage("No hay tramo resaltado. Acércate a una línea visible.")
            return
        action, idx, geom = target
        rows = self.window.analysis.curbs
        kind = self.kind.currentData()
        if action == "Dividir":
            try:
                pieces = curbs.split(rows[idx], point)
            except ValueError as exc:
                self.window.statusBar().showMessage(str(exc))
                return
        self.window.snapshot_curbs()
        if action == "Añadir":
            rows.append(curbs.Curb(geom, kind, True, True, True, "Marcado manualmente."))
            idx = len(rows)-1
        elif action == "Quitar":
            rows.pop(idx)
            idx = None
        elif action == "Dividir":
            rows[idx:idx+1] = pieces
        else:
            rows[idx].kind = kind
        self.selected = idx
        self.window.dirty = True
        self.refresh()
        self.window.statusBar().showMessage(f"{action} · {geom.length*self.window.settings.meters_per_unit:.2f} m · Ctrl+Z para deshacer")
