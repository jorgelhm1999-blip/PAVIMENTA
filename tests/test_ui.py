import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from pavimenta.ui import MainWindow
from pavimenta.demo import create_demo
from pavimenta.model import Settings
from pavimenta.cad import load_drawing
from pavimenta.geometry import analyze


def test_view_assignment_undo_csv_and_hole_display(tmp_path):
    app=QApplication.instance() or QApplication([])
    window=MainWindow()
    source=tmp_path/"demo.dxf"
    create_demo(source)
    window.source=source
    window.drawing=load_drawing(source,Settings())
    window.analysis=analyze(window.drawing,Settings())
    window.refresh(fit=True)
    window.show()
    app.processEvents()
    assert window.table.rowCount()==10
    road=next(f for f in window.analysis.faces if f.material=="CALZADA")
    point=road.geometry.representative_point()
    window.mode.setCurrentIndex(window.mode.findData("CALZADA"))
    window.canvas_click(point.x,point.y)
    assert road.confirmed
    window.undo()
    assert not road.confirmed
    # The central islet is a genuine hole in the road's painter path.
    from PySide6.QtCore import QPointF
    center=QPointF(440000-window.canvas.origin[0],window.canvas.origin[1]-4460000)
    assert not window.canvas.items_by_id[road.id].path().contains(center)
    output=tmp_path/"areas.csv"
    window.write_csv(output)
    assert "Superficie_m2" in output.read_text(encoding="utf-8-sig")
    window.dirty=False
    window.close()
    app.processEvents()
