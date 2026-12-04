import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import time

import ezdxf
import pytest
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest

from PySide6.QtWidgets import QApplication
from pavimenta.ui import MainWindow
from pavimenta.demo import create_demo
from pavimenta.model import Settings
from pavimenta.cad import load_drawing
from pavimenta.geometry import analyze


def wait_for_worker(window, app):
    deadline = time.monotonic()+8
    while window.worker.isRunning() and time.monotonic() < deadline:
        app.processEvents()
        QTest.qWait(10)
    assert not window.worker.isRunning()
    app.processEvents()


def open_limit_dxf(path, closed_islet=True):
    doc = ezdxf.new("R2018")
    doc.units = 6
    for layer in ["CONTORNO_LIN","ISLETA_LIN","ACERA_LIN","APARCAM_LIN"]:
        doc.layers.new(layer)
    doc.modelspace().add_lwpolyline([(0,0),(100,0),(100,100),(0,100)],dxfattribs={"layer":"CONTORNO_LIN"})
    if closed_islet:
        doc.modelspace().add_circle((50,50),10,dxfattribs={"layer":"ISLETA_LIN"})
        doc.modelspace().add_circle((50,50),12,dxfattribs={"layer":"ACERA_LIN"})
    doc.saveas(path)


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


def test_real_mouse_click_shades_islet_despite_open_contour(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/"open_limit.dxf"
    open_limit_dxf(source)
    window = MainWindow()
    window.show()
    window.load(source)
    wait_for_worker(window,app)
    assert window.analysis and not window.analysis.contour_complete
    assert window.table.rowCount() == 2
    assert len(window.canvas.source_items) == 3
    assert len(window.canvas.issue_items) == 2
    assert all(item.pen().color().name() != "#ff616d" for item in window.canvas.source_items)
    assert "trabajo por recintos" in window.summary.text()
    window.mode.setCurrentIndex(window.mode.findData("ISLETA"))
    p = window.canvas.mapFromScene(QPointF(50-window.canvas.origin[0],window.canvas.origin[1]-50))
    QTest.mouseClick(window.canvas.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
    app.processEvents()
    island = next(f for f in window.analysis.faces if f.material == "ISLETA")
    assert island.confirmed
    assert window.canvas.items_by_id[island.id].brush().color().alpha() == 215
    assert "asignado" in window.statusBar().currentMessage()
    from pavimenta.cad import export_hatches
    output = tmp_path/"selected.dxf"
    assert export_hatches(window.analysis,output,source) == 1
    assert not ezdxf.readfile(output).audit().has_errors
    window.write_csv(tmp_path/"partial.csv")
    assert "Contorno_global_verificado" in (tmp_path/"partial.csv").read_text(encoding="utf-8-sig")
    window.dirty=False
    window.close()
    app.processEvents()


def test_zero_faces_manual_closure_reanalysis_then_assignment(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/"manual.dxf"
    open_limit_dxf(source,closed_islet=False)
    doc = ezdxf.readfile(source)
    doc.modelspace().add_lwpolyline([(20,20),(40,20),(40,30),(20,30)],dxfattribs={"layer":"APARCAM_LIN"})
    doc.saveas(source)
    window = MainWindow()
    window.show()
    window.load(source)
    wait_for_worker(window,app)
    assert window.analysis.faces == []
    assert window.canvas.source_items
    window.mode.setCurrentIndex(window.mode.findData("CIERRE"))
    window.canvas_click(20,30)
    window.canvas_click(20,20)
    wait_for_worker(window,app)
    assert len(window.analysis.faces) == 1
    assert not window.analysis.contour_complete
    window.mode.setCurrentIndex(window.mode.findData("APARCAMIENTO"))
    window.canvas_click(30,25)
    assert window.analysis.faces[0].confirmed
    assert window.analysis.faces[0].material == "APARCAMIENTO"
    assert window.analysis.area(window.analysis.faces[0]) == pytest.approx(200)
    from pavimenta.project import save_project, read_project, restore_faces
    project = tmp_path/"work.pavimenta.json"
    save_project(project,source,window.analysis,window.extras)
    src,settings,extras,saved = read_project(project)
    new = analyze(load_drawing(src,settings),settings,extras)
    restore_faces(new,saved)
    assert new.faces[0].confirmed
    assert new.faces[0].material == "APARCAMIENTO"
    window.dirty=False
    window.close()
    app.processEvents()


def test_curb_select_split_remove_undo_and_save_roundtrip(tmp_path):
    from shapely.geometry import Point
    from pavimenta.curbs import generate
    from pavimenta.project import save_project, read_project, restore_faces
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'curbs.dxf'
    create_demo(source)
    window = MainWindow()
    window.source = source
    window.drawing = load_drawing(source, window.settings)
    window.analysis = analyze(window.drawing, window.settings)
    generate(window.analysis)
    window.refresh(fit=True)
    window.show()
    app.processEvents()
    assert window.curb_table.rowCount() == len(window.analysis.curbs) > 0
    window.mode.setCurrentIndex(window.mode.findData('CURB_INSPECT'))
    target = window.analysis.curbs[0].geometry.interpolate(.37, normalized=True)
    window.canvas_click(target.x, target.y)
    assert window.selected_curb == 0
    window.curb_kind.setCurrentIndex(window.curb_kind.findData('IX-C'))
    window.assign_curb()
    assert window.analysis.curbs[0].kind == 'IX-C'
    window.remove_curb()
    assert not window.analysis.curbs[0].enabled
    window.undo_curb()
    assert window.analysis.curbs[0].enabled
    window.mode.setCurrentIndex(window.mode.findData('CURB_SPLIT'))
    before = len(window.analysis.curbs)
    window.canvas_click(target.x, target.y)
    assert len(window.analysis.curbs) == before+1
    assert window.analysis.curbs[0].kind == window.analysis.curbs[1].kind == 'IX-C'
    window.remove_curb()
    assert not window.analysis.curbs[0].enabled
    window.write_curb_csv(tmp_path/'curbs.csv')
    assert 'BORDILLO_IX-C' in (tmp_path/'curbs.csv').read_text(encoding='utf-8-sig')
    project = tmp_path/'curbs.pavimenta.json'
    save_project(project, source, window.analysis, window.extras)
    src, settings, extras, saved = read_project(project)
    restored = analyze(load_drawing(src, settings), settings, extras)
    restore_faces(restored, saved)
    assert len(restored.curbs) == before+1
    assert not restored.curbs[0].enabled
    window.dirty = False
    window.close()
    app.processEvents()


def test_hover_highlights_same_endpoint_that_click_captures(tmp_path):
    from PySide6.QtCore import QPointF
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'snap.dxf'
    open_limit_dxf(source, closed_islet=False)
    window = MainWindow()
    window.show()
    window.load(source)
    wait_for_worker(window, app)
    window.mode.setCurrentIndex(window.mode.findData('CONTORNO'))
    target = QPointF(0-window.canvas.origin[0], window.canvas.origin[1]-100)
    screen = window.canvas.mapFromScene(target)
    from PySide6.QtCore import QPoint
    position = screen+QPoint(4, 3)
    QTest.mouseMove(window.canvas.viewport(), position)
    app.processEvents()
    assert window.canvas.snap_marker is not None
    assert window.canvas.snap_marker.pos() == target
    QTest.mouseClick(window.canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)
    assert window.closure_start == (0., 100.)
    QTest.mouseMove(window.canvas.viewport(), position+QPoint(30, 30))
    app.processEvents()
    assert window.canvas.closure_preview is not None
    window.mode.setCurrentIndex(window.mode.findData('INSPECT'))
    assert window.canvas.snap_marker is None
    assert window.canvas.closure_preview is None
    window.dirty = False
    window.close()
    app.processEvents()


def test_pavement_names_dialog_preserves_ai_roles(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QLineEdit, QDialogButtonBox
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    source = tmp_path/'names.dxf'
    create_demo(source)
    window.source = source
    window.drawing = load_drawing(source, window.settings)
    window.analysis = analyze(window.drawing, window.settings)
    window.refresh(fit=True)
    roles = [f.material for f in window.analysis.faces]
    def fill():
        dialog = app.activeModalWidget()
        field = next(e for e in dialog.findChildren(QLineEdit) if e.text() == 'Acera')
        field.setText('Loseta hidráulica')
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
    QTimer.singleShot(0, fill)
    window.edit_pavement_names()
    assert window.settings.pavement_name('ACERA') == 'Loseta hidráulica'
    assert [f.material for f in window.analysis.faces] == roles
    assert 'Loseta hidráulica' in [window.table.item(i, 1).text() for i in range(window.table.rowCount())]
    assert 'Loseta hidráulica' in window.mode.itemText(window.mode.findData('ACERA'))
    window.dirty = False
    window.close()
    app.processEvents()
