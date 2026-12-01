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
    from .demo import create_demo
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
        assert not ezdxf.readfile(output).audit().has_errors
        window = MainWindow()
        window.source, window.drawing, window.analysis = source, drawing, analysis
        window.refresh(fit=True)
        window.show()
        app.processEvents()
        assert window.table.rowCount() == 10
        window.close()
    Path(marker).write_text(json.dumps({"ok": True, "version": __version__, "faces": 10, "hatches": 10}), encoding="utf-8")
