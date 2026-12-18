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
    window = MainWindow(enable_curbs=True)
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


def test_direct_eraser_hover_click_visibility_no_stale_selection_and_keyboard_undo(tmp_path):
    from PySide6.QtCore import QPointF, QPoint
    from pavimenta.curbs import generate
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'eraser.dxf'
    create_demo(source)
    original_bytes = source.read_bytes()
    window = MainWindow(enable_curbs=True)
    window.source = source
    window.drawing = load_drawing(source, window.settings)
    window.analysis = analyze(window.drawing, window.settings)
    generate(window.analysis)
    window.analysis.curbs = [window.analysis.curbs[0]]
    window.refresh(fit=True)
    window.show()
    app.processEvents()
    window.show_curbs.setChecked(False)
    QTest.mouseClick(window.remove_tool_btn, Qt.MouseButton.LeftButton)
    assert window.mode.currentData() == 'CURB_REMOVE'
    assert window.remove_tool_btn.isChecked()
    assert window.show_curbs.isChecked()
    target = window.analysis.curbs[0].geometry.interpolate(.37, normalized=True)
    screen = window.canvas.mapFromScene(QPointF(target.x-window.canvas.origin[0], window.canvas.origin[1]-target.y)) + QPoint(2, 2)
    QTest.mouseMove(window.canvas.viewport(), screen)
    app.processEvents()
    assert window.canvas.hovered_curb == 0
    assert window.canvas.curb_items[0].pen().color().name() == '#ff526f'
    QTest.mouseClick(window.canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, screen)
    app.processEvents()
    assert not window.analysis.curbs[0].enabled
    assert window.analysis.curbs[0].manual
    assert not window.canvas.curb_items[0].isVisible()
    assert window.curb_table.item(0, 3).text() == 'Quitado'
    assert window.curb_table.item(0, 1).font().strikeOut()
    assert 'quitado' in window.statusBar().currentMessage()
    assert 'ya no se exportará' in window.inspector.text()
    # Clicking empty space must never delete the prior selection or add history.
    history_count = len(window.curb_history)
    window.canvas_click(-10000, -10000)
    assert len(window.curb_history) == history_count
    window.show_removed.setChecked(True)
    assert window.canvas.curb_items[0].isVisible()
    assert window.canvas.curb_items[0].pen().color().name() == '#718096'
    # Showing discarded tramos must not make them eraser targets again.
    window.canvas_click(target.x, target.y)
    assert len(window.curb_history) == history_count
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert window.analysis.curbs[0].enabled
    assert window.canvas.curb_items[0].isVisible()
    assert window.remove_tool_btn.isChecked()
    QTest.keyClick(window.canvas, Qt.Key.Key_Escape)
    app.processEvents()
    assert window.mode.currentData() == 'CURB_INSPECT'
    assert not window.remove_tool_btn.isChecked()
    window.curb_table.selectRow(0)
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key.Key_Delete)
    app.processEvents()
    assert not window.analysis.curbs[0].enabled
    assert source.read_bytes() == original_bytes
    window.dirty = False
    window.close()
    app.processEvents()


def test_manual_curb_can_be_erased_saved_and_regenerated_without_returning(tmp_path):
    from pavimenta.curbs import generate, geometry_key
    from pavimenta.project import save_project, read_project, restore_faces
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'manual_curb.dxf'
    create_demo(source)
    window = MainWindow(enable_curbs=True)
    window.source = source
    window.drawing = load_drawing(source, window.settings)
    window.analysis = analyze(window.drawing, window.settings)
    window.refresh(fit=True)
    window.mode.setCurrentIndex(window.mode.findData('CURB_ADD'))
    window.canvas_click(440010, 4460040)
    window.canvas_click(440030, 4460040)
    assert len(window.analysis.curbs) == 1
    key = geometry_key(window.analysis.curbs[0].geometry)
    p = window.analysis.curbs[0].geometry.interpolate(.5, normalized=True)
    window.remove_tool_btn.click()
    window.canvas_click(p.x, p.y)
    assert not window.analysis.curbs[0].enabled
    project = tmp_path/'erased.pavimenta.json'
    save_project(project, source, window.analysis, window.extras)
    src, settings, extras, saved = read_project(project)
    recovered = analyze(load_drawing(src, settings), settings, extras)
    restore_faces(recovered, saved)
    generate(recovered)
    match = next(c for c in recovered.curbs if geometry_key(c.geometry) == key)
    assert not match.enabled
    for f in recovered.faces:
        f.confirmed = True
    for c in recovered.curbs:
        c.enabled = False
    from pavimenta.cad import export_hatches
    output = tmp_path/'without_curbs.dxf'
    export_hatches(recovered, output, source)
    assert not any(e.dxf.layer.startswith('BORDILLO_') for e in ezdxf.readfile(output).modelspace())
    window.dirty = False
    window.close()
    app.processEvents()


def test_layer_picker_with_nonstandard_names(tmp_path):
    from pavimenta.ui import LayerDialog
    from pavimenta.project import save_project, read_project
    app = QApplication.instance() or QApplication([])
    doc = ezdxf.new()
    for name in ['ACERA_LIN', 'Borde nuevo', 'Marcas', 'Limite']:
        doc.layers.new(name)
        doc.modelspace().add_line((0,0), (1,1), dxfattribs={'layer':name})
    source = tmp_path/'capas.dxf'
    doc.saveas(source)
    picker = LayerDialog([layer.dxf.name for layer in doc.layers], Settings(), None)
    assert picker.mapping() == {'ACERA_LIN':'ACERA'}
    for i in range(picker.table.rowCount()):
        name = picker.table.item(i, 0).text()
        if name in ('Borde nuevo','Limite'):
            combo = picker.table.cellWidget(i, 1)
            combo.setCurrentIndex(combo.findData('ACERA' if name == 'Borde nuevo' else 'CONTORNO'))
    settings = Settings(layer_map=picker.mapping(), exact_layers=True)
    drawing = load_drawing(source, settings)
    assert {l.layer for l in drawing.lines} == {'ACERA_LIN', 'Borde nuevo', 'Limite'}
    project = tmp_path/'capas.json'
    save_project(project, source, analyze(drawing, settings), [])
    loaded = read_project(project)[1]
    assert loaded.exact_layers and loaded.layer_map == settings.layer_map


def test_street_click_undo_project_and_exports(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from pavimenta.cad import export_hatches
    from pavimenta.project import save_project, read_project, restore_faces
    from csv import DictReader
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    source = tmp_path/"source.dxf"
    open_limit_dxf(source)
    w.load(source)
    wait_for_worker(w,app)
    face = next(f for f in w.analysis.faces if f.geometry.interiors)
    p = face.geometry.representative_point()
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Calle Mayor", True))
    w.create_street()
    w.street_choice.setCurrentIndex(w.street_choice.findData(""))
    assert w.canvas.items_by_id[face.id].brush().color().name()!="#ff1738"
    w.street_choice.setCurrentIndex(w.street_choice.findData("Calle Mayor"))
    w.canvas_click(p.x,p.y)
    assert not face.street
    w.mode.setCurrentIndex(w.mode.findData("ACERA"))
    w.canvas_click(p.x,p.y)
    w.mode.setCurrentIndex(w.mode.findData("STREET"))
    w.canvas_click(p.x,p.y)
    assert face.street == "Calle Mayor" and "1 sombreado ·" in w.street_summary.text()
    w.street_choice.setCurrentIndex(0)
    w.canvas_click(p.x,p.y)
    assert not face.street and face.shaded
    assert w.canvas.items_by_id[face.id].brush().color().name()=="#ff1738"
    w.undo()
    assert face.street == "Calle Mayor"
    assert w.canvas.items_by_id[face.id].brush().color().name()!="#ff1738"
    save_project(tmp_path/"p.json",source,w.analysis,[])
    _,settings,_,saved = read_project(tmp_path/"p.json")
    restored = analyze(w.drawing,settings)
    restore_faces(restored,saved)
    assert [f.street for f in restored.faces if f.shaded]==["Calle Mayor"]
    w.write_csv(tmp_path/"m.csv")
    with (tmp_path/"m.csv").open(encoding="utf-8-sig") as src:
        assert [r["Calle"] for r in DictReader(src,delimiter=";") if r["Exportado"]=="Sí"]==["Calle Mayor"]
    export_hatches(restored,tmp_path/"g.dxf")
    doc = ezdxf.readfile(tmp_path/"g.dxf")
    _,group = next(iter(doc.groups))
    assert group.dxf.description == "Calle Mayor" and [e.dxftype() for e in group]==["HATCH"]
    w.dirty=False
    w.close()


def test_street_mask_hole_remove_and_rename(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from shapely.geometry import Point
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    source = tmp_path/"glorieta.dxf"
    open_limit_dxf(source)
    w.load(source)
    wait_for_worker(w,app)
    ring = next(f for f in w.analysis.faces if f.geometry.interiors)
    inner = next(f for f in w.analysis.faces if f.geometry.contains(Point(50,50)))
    ring.confirmed = inner.confirmed = True
    ring.street, inner.street = "Norte", "Sur"
    w.settings.streets[:] = ["Norte","Sur"]
    w.refresh()
    w.street_choice.setCurrentIndex(w.street_choice.findData("Norte"))
    w.set_street_tool("STREET_REMOVE")
    mask = w.canvas.street_masks[ring.id]
    assert mask.isVisible() and mask.brush().style()==Qt.BrushStyle.BDiagPattern
    assert not mask.path().contains(QPointF(50-w.canvas.origin[0],w.canvas.origin[1]-50))
    w.canvas_click(50,50)
    assert inner.street=="Sur"
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Avenida Norte",True))
    w.rename_street_btn.click()
    assert ring.street==w.street_choice.currentData()=="Avenida Norte" and mask.isVisible()
    w.canvas_click(61,50)
    assert not ring.street and ring.shaded and not mask.isVisible()
    # Switching to Sin calle highlights only the unassigned, confirmed pavement.
    w.street_choice.setCurrentIndex(w.street_choice.findData(""))
    assert w.canvas.items_by_id[ring.id].brush().color().name()=="#ff1738"
    assert w.canvas.items_by_id[inner.id].brush().color().name()!="#ff1738"
    w.mode.setCurrentIndex(w.mode.findData("INSPECT"))
    assert w.canvas.items_by_id[ring.id].brush().color().name()!="#ff1738"
    w.set_street_tool("STREET")
    assert w.canvas.items_by_id[ring.id].brush().color().name()=="#ff1738"
    w.street_choice.setCurrentIndex(w.street_choice.findData("Avenida Norte"))
    assert w.canvas.items_by_id[ring.id].brush().color().name()!="#ff1738"
    w.canvas_click(61,50)
    assert ring.street=="Avenida Norte" and mask.isVisible()
    w.undo()
    assert not ring.street and ring.id not in w.canvas.street_masks
    w.undo()
    assert ring.street=="Avenida Norte" and w.canvas.street_masks[ring.id].isVisible()
    w.undo()
    assert ring.street==w.street_choice.currentData()=="Norte"
    w.mode.setCurrentIndex(w.mode.findData("INSPECT"))
    assert not w.canvas.street_masks[ring.id].isVisible()
    w.dirty=False
    w.close()


def test_catalogue_multiple_finishes_on_real_drawing(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QLineEdit, QPushButton, QDialog
    from pavimenta.project import save_project, read_project, restore_faces
    from pavimenta.cad import export_hatches
    app=QApplication.instance() or QApplication([])
    w=MainWindow()
    source=tmp_path/"source.dxf"
    open_limit_dxf(source)
    w.load(source)
    wait_for_worker(w,app)
    def create_three():
        dialog = w.findChild(QDialog)
        name = dialog.findChild(QLineEdit, "newPavementName")
        btn = dialog.findChild(QPushButton, "primary")
        for value in ("Juegos infantiles", "Loseta hidráulica", "Adoquín crema"):
            name.setText(value)
            btn.click()
        dialog.accept()
    QTimer.singleShot(0, create_three)
    w.add_finish()
    assert len(w.settings.finishes) == 3
    keys = list(w.settings.finishes)
    assert len(set(w.settings.pavement_color(k) for k in keys)) == 3
    assert all(w.mode.findData(k) >= 0 for k in keys)
    for face, key in zip(w.analysis.faces, keys):
        w.mode.setCurrentIndex(w.mode.findData(key))
        p = face.geometry.representative_point()
        w.canvas_click(p.x,p.y)
        assert face.finish == key and face.shaded
    save_project(tmp_path/"p.json",source,w.analysis,[])
    _,settings,_,saved = read_project(tmp_path/"p.json")
    restored = analyze(w.drawing,settings)
    restore_faces(restored,saved)
    assert list(settings.finishes) == keys
    assert [f.finish for f in restored.faces] == keys[:2]
    export_hatches(restored,tmp_path/"out.dxf")
    doc=ezdxf.readfile(tmp_path/"out.dxf")
    assert {e.dxf.layer for e in doc.modelspace().query("HATCH")} == {"PAV_SOMB_JUEGOS_INFANTILES", "PAV_SOMB_LOSETA_HIDRAULICA"}
    assert doc.layers.get("PAV_SOMB_JUEGOS_INFANTILES").rgb != doc.layers.get("PAV_SOMB_LOSETA_HIDRAULICA").rgb
    w.dirty=False
    w.close()


def test_recover_click_keeps_reviewed_faces_and_project(tmp_path):
    from shapely.geometry import Point
    from pavimenta.project import save_project, read_project, restore_faces
    app=QApplication.instance() or QApplication([])
    w=MainWindow()
    source=tmp_path/"source.dxf"
    doc=ezdxf.new()
    doc.units=6
    m=doc.modelspace()
    for x,y,size in ((0,0,100),(10,10,10),(30,30,10)):
        m.add_lwpolyline([(x,y),(x+size,y),(x+size,y+size),(x,y+size)],close=True,
                         dxfattribs={"layer":"CONTORNO_LIN"})
    doc.saveas(source)
    w.load(source)
    wait_for_worker(w,app)
    w.mode.setCurrentIndex(w.mode.findData("ACERA"))
    w.canvas_click(5,5)
    w.mode.setCurrentIndex(w.mode.findData("RECOVER"))
    w.canvas_click(15,15)
    wait_for_worker(w,app)
    assert len(w.analysis.faces)==2
    assert next(f for f in w.analysis.faces if f.geometry.covers(Point(5,5))).shaded
    assert not w.analysis.domain.covers(Point(35,35))
    recovered = next(f for f in w.analysis.faces if f.geometry.covers(Point(15,15)))
    assert not recovered.confirmed
    w.mode.setCurrentIndex(w.mode.findData("ISLETA"))
    w.canvas_click(15,15)
    assert recovered.shaded
    save_project(tmp_path/"p.json",source,w.analysis,[])
    _,settings,_,saved=read_project(tmp_path/"p.json")
    restored=analyze(w.drawing,settings)
    restore_faces(restored,saved)
    assert len(restored.faces)==2 and all(f.shaded for f in restored.faces)
    w.dirty=False
    w.close()


def test_section_editor_layer_order_switch_and_cancel(tmp_path):
    from pavimenta.sections_ui import SectionsDialog, MeasurementsDialog
    from pavimenta.sections import measure
    from pavimenta.curbs import generate
    from PySide6.QtWidgets import QTabWidget, QTableWidgetItem
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    source = tmp_path/"source.dxf"
    create_demo(source)
    w.load(source)
    wait_for_worker(w,app)
    for f in w.analysis.faces:
        f.confirmed = True
    generate(w.analysis)
    w.refresh()
    assert w.analysis.curbs  # old data kept, but not visible in this version
    assert not w.canvas.curb_items and w.mode.findData("CURB_INSPECT")==-1
    assert w.manual is not None and w.manual.kind.count() == 4
    tabs = w.findChild(QTabWidget)
    tabs.setCurrentIndex(1)
    assert w.mode.currentData()=="STREET"
    custom = w.register_finish("Juegos infantiles", "ACERA")
    dialog = SectionsDialog(w.settings, w.analysis, w, "CALZADA")
    dialog.set_rows([("AC-16", "0,05"), ("Zahorra", "0,20"), ("Hormigón", "0,25")], 2)
    dialog.subgrade.setCurrentIndex(dialog.subgrade.findData("E2"))
    dialog.move_layer(-1)
    assert [n for n,_ in dialog.read_rows()]==["AC-16","Hormigón","Zahorra"]
    dialog.duplicate_layer()
    assert dialog.table.rowCount()==4
    dialog.remove_layer()
    assert dialog.table.rowCount()==3
    dialog.pavement.setCurrentIndex(dialog.pavement.findData(custom))
    dialog.set_rows([("Caucho", "0.04"), ("Hormigón", "0.12")])
    dialog.subgrade.setCurrentIndex(dialog.subgrade.findData("E3"))
    dialog.accept()
    assert dialog.sections["CALZADA"]["layers"][1]["material"]=="Hormigón"
    assert dialog.sections[custom]["subgrade"]=="E3"
    assert w.settings.sections=={}  # dialog works on a copy
    w.settings.sections = w.analysis.settings.sections = dialog.sections
    road = next(f for f in w.analysis.faces if f.material=="CALZADA")
    assert measure(w.analysis).volume==pytest.approx(w.analysis.area(road)*.50)
    dialog2 = SectionsDialog(w.settings,w.analysis,w,"CALZADA")
    dialog2.clear_section()
    dialog2.reject()
    assert "CALZADA" in w.settings.sections
    review = MeasurementsDialog(w.analysis,w)
    assert review.measurements.missing_area>0
    review.close()
    w.dirty=False
    w.close()


def test_material_combos_and_spray_reopen(tmp_path):
    from pavimenta.sections_ui import SectionsDialog
    app = QApplication.instance() or QApplication([])
    s=Settings()
    d=SectionsDialog(s)
    d.set_rows([("AC22 BIN 50/70 G","0,08"), ("Riego de imprimación ECI","0,01"),
                ("Zahorra artificial","0,20"), ("Slurry rojo óxido férrico","0,01")])
    d.subgrade.setCurrentIndex(1)
    assert not d.table.item(1,2).flags() & Qt.ItemFlag.ItemIsEditable
    assert d.table.cellWidget(0,3).currentText()=="m²"
    assert d.table.cellWidget(2,3).currentText()=="m³"
    d.table.cellWidget(2,1).setCurrentText("Riego de adherencia ECR-1")
    assert d.table.item(2,2).text()=="—"
    assert d.table.item(3,2).text()=="—"
    assert not d.table.item(3,2).flags() & Qt.ItemFlag.ItemIsEditable
    assert d.table.cellWidget(3,3).currentText()=="m²"
    d.accept()
    s.sections=d.sections
    assert s.sections["CALZADA"]["layers"][1]["thickness_m"] is None
    assert s.sections["CALZADA"]["layers"][3]["thickness_m"] is None
    d2=SectionsDialog(s)
    assert d2.draft_section()==s.sections["CALZADA"]
    d2.reject()


def test_manual_curb_mark_remove_cut_and_export(tmp_path):
    from pavimenta.sections import measure
    from pavimenta.cad import export_hatches
    from pavimenta.project import save_project, read_project, restore_faces
    from PySide6.QtWidgets import QTabWidget
    from pavimenta.curbs import manual_lengths
    app=QApplication.instance() or QApplication([])
    doc=ezdxf.new()
    doc.units=6
    m=doc.modelspace()
    m.add_line((0,0),(20,0),dxfattribs={"layer":"ACERA_LIN"})
    m.add_line((10,0),(10,5),dxfattribs={"layer":"ACERA_LIN"})
    src=tmp_path/"t.dxf"
    doc.saveas(src)
    w=MainWindow()
    w.load(src)
    wait_for_worker(w,app)
    w.findChild(QTabWidget).setCurrentIndex(2)
    assert w.mode.currentData()=="MARK"
    w.hover_snap(4,0)
    assert w.manual.preview.pen().color().name()=="#42ffad"
    w.canvas_click(4,0)
    assert manual_lengths(w.analysis)["III"]==pytest.approx(10)
    w.hover_snap(4,0)
    assert w.manual.preview.pen().color().name()=="#ff264c"
    w.canvas_click(4,0)
    assert not w.analysis.curbs
    w.undo_active_tool()
    w.manual.kind.setCurrentIndex(w.manual.kind.findData("IV"))
    w.canvas_click(4,0)
    assert manual_lengths(w.analysis)["IV"]==pytest.approx(10)
    w.manual.activate("CUT")
    w.canvas_click(6,0)
    w.manual.activate("ERASE")
    w.canvas_click(8,0)
    assert manual_lengths(w.analysis)["IV"]==pytest.approx(6)
    w.manual.activate("MARK")
    w.manual.kind.setCurrentIndex(w.manual.kind.findData("VI"))
    w.canvas_click(8,0)
    assert manual_lengths(w.analysis)["VI"]==pytest.approx(4)
    w.manual.kind.setCurrentIndex(w.manual.kind.findData("II"))
    w.canvas_click(15,0)
    assert manual_lengths(w.analysis)["II"]==pytest.approx(10)
    w.hover_snap(15,0)
    assert w.manual.preview.pen().color().name()=="#ff264c"
    w.canvas_click(15,0)
    assert manual_lengths(w.analysis)["II"]==0
    w.undo_active_tool()
    assert sum(manual_lengths(w.analysis).values())==pytest.approx(20)
    p=tmp_path/"p.json"
    save_project(p,src,w.analysis,[])
    _,settings,_,saved=read_project(p)
    a=analyze(w.drawing,settings)
    restore_faces(a,saved)
    rows=[r for r in measure(a).materials if r.unit=="m"]
    assert len(rows)==3 and all(r.scope=="Proyecto" and not r.street for r in rows)
    assert any("II" in r.material and r.quantity==pytest.approx(10) for r in rows)
    out=tmp_path/"curbs.dxf"
    export_hatches(a,out,src,manual_only=True)
    assert {e.dxf.layer for e in ezdxf.readfile(out).modelspace()}=={"BORDILLO_II","BORDILLO_IV","BORDILLO_VI"}
    w.dirty=False
    w.close()
