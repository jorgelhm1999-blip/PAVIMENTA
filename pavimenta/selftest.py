import json
import os
from pathlib import Path
import tempfile


def run(marker):
    """Exercise the frozen executable on the actual build platform."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import ezdxf
    from .ui import MainWindow
    from .demo import create_demo, create_open_demo
    from .model import Settings
    from .cad import load_drawing, export_hatches
    from .geometry import analyze
    from . import __version__

    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as folder:
        source, output = Path(folder)/"demo.dxf", Path(folder)/"sombreados.dxf"
        create_demo(source)
        settings = Settings()
        drawing = load_drawing(source, settings)
        analysis = analyze(drawing, settings)
        assert len(analysis.faces) == 10
        assert any(f.material == "CALZADA" and len(f.geometry.interiors) == 3 for f in analysis.faces)
        for face in analysis.faces:
            face.confirmed = True
        assert export_hatches(analysis, output, source) == 10
        exported = ezdxf.readfile(output)
        assert not exported.audit().has_errors
        assert all(entity.dxf.color == 256 and not entity.dxf.hasattr("true_color")
                   for entity in exported.modelspace().query("HATCH LWPOLYLINE"))
        window = MainWindow()
        window.source, window.drawing, window.analysis = source, drawing, analysis
        window.refresh(fit=True)
        window.show()
        app.processEvents()
        assert window.table.rowCount() == 10
        # Regression: a global contour gap must not disable assigning a closed
        # central islet, nor paint every source entity red.
        partial_source = Path(folder)/"contorno_abierto.dxf"
        create_open_demo(partial_source)
        partial_drawing = load_drawing(partial_source, settings)
        partial = analyze(partial_drawing, settings)
        assert not partial.contour_complete
        assert any(line.layer == "APARCAM_LIN" for line in partial.lines)
        window.source, window.drawing, window.analysis = partial_source, partial_drawing, partial
        window.refresh(fit=True)
        window.mode.setCurrentIndex(window.mode.findData("ISLETA"))
        window.canvas_click(440000,4460000)
        assert any(f.material == "ISLETA" and f.confirmed for f in partial.faces)
        assert export_hatches(partial,Path(folder)/"isleta_local.dxf",partial_source) == 1
        assert all(item.pen().color().name() != "#ff616d" for item in window.canvas.source_items)
        window.dirty = False
        window.close()
    Path(marker).write_text(json.dumps({"ok": True, "version": __version__, "faces": 10, "hatches": 10,
                                      "open_contour_islet_assignment": True, "hatches_bylayer": True}), encoding="utf-8")
