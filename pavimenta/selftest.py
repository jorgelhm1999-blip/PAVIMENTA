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
        from .curbs import generate, split, current
        from shapely import union_all
        generate(analysis)
        assert analysis.curbs and any(c.kind == "VI" for c in analysis.curbs)
        assert any(c.kind == "III" and c.reason == "Encuentro mediana–calzada." for c in analysis.curbs)
        assert any(c.kind == "VI" and c.reason == "Encuentro carril bici–acera." for c in analysis.curbs)
        assert abs(sum(c.geometry.length for c in analysis.curbs) - union_all([c.geometry for c in analysis.curbs]).length) < 1e-5
        selected = analysis.curbs[0]
        pieces = split(selected, selected.geometry.interpolate(.4, normalized=True))
        pieces[0].enabled = False
        analysis.curbs[0:1] = pieces
        generate(analysis)
        assert any(not c.enabled for c in analysis.curbs)
        for curb in analysis.curbs:
            curb.confirmed = True
        analysis.settings.pavement_names["ACERA"] = "Loseta hidráulica"
        assert export_hatches(analysis, output, source) == 10
        exported = ezdxf.readfile(output)
        assert not exported.audit().has_errors
        assert "PAV_SOMB_LOSETA_HIDRAULICA" in exported.layers
        assert any(e.dxf.layer.startswith("BORDILLO_") for e in exported.modelspace())
        from .project import save_project, read_project, restore_faces
        saved_path = Path(folder)/"curbs.pavimenta.json"
        save_project(saved_path, source, analysis, [])
        src, saved_settings, extras, saved = read_project(saved_path)
        recovered = analyze(load_drawing(src, saved_settings), saved_settings, extras)
        restore_faces(recovered, saved)
        assert current(recovered) and len(recovered.curbs) == len(analysis.curbs)
        assert any(not c.enabled for c in recovered.curbs)
        assert all(entity.dxf.color == 256 and not entity.dxf.hasattr("true_color")
                   for entity in exported.modelspace().query("HATCH LWPOLYLINE"))
        window = MainWindow(enable_curbs=True)
        window.source, window.drawing, window.analysis = source, drawing, analysis
        window.refresh(fit=True)
        window.show()
        app.processEvents()
        assert window.table.rowCount() == 10
        erase_index = next(i for i, c in enumerate(analysis.curbs) if c.enabled)
        erase_point = analysis.curbs[erase_index].geometry.interpolate(.37, normalized=True)
        window.mode.setCurrentIndex(window.mode.findData("CURB_REMOVE"))
        window.hover_snap(erase_point.x, erase_point.y)
        assert window.canvas.hovered_curb == erase_index
        assert window.canvas.curb_items[erase_index].pen().color().name() == "#ff526f"
        window.canvas_click(erase_point.x, erase_point.y)
        assert not analysis.curbs[erase_index].enabled
        assert not window.canvas.curb_items[erase_index].isVisible()
        window.undo_curb()
        assert analysis.curbs[erase_index].enabled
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
        # Exercise the AI request contract, PNG rendering, parsing and GUI
        # proposal application offline. No API key or paid request in the build.
        from . import ai
        from .ai_ui import AIRunDialog,AIConfigDialog
        run_dialog=AIRunDialog(partial,True,"",window)
        assert not run_dialog.run_button.isEnabled()
        run_dialog.ready.setChecked(True)
        assert run_dialog.run_button.isEnabled()
        run_dialog.reject()
        config_dialog=AIConfigDialog("",ai.DEFAULT_MODEL,False,window)
        config_dialog.reject()
        original_request=ai.request_json
        def fake_request(path,key,payload=None,timeout=60):
            parts=payload["contents"][0]["parts"]
            assert len(parts)==3 and parts[1]["inlineData"]["mimeType"]=="image/png"
            ids=json.loads(parts[0]["text"].split("IDs objetivo: ",1)[1].split("\n",1)[0])
            rows=[{"id":i,"material":"ACERA","confianza":"media","motivo":"Prueba simulada del ejecutable"} for i in ids]
            return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps({"propuestas":rows})}]}}]}
        ai.request_json=fake_request
        try:
            result=ai.classify(partial,"dummy-offline-test")
        finally:
            ai.request_json=original_request
        stats=window.apply_ai_result(result)
        assert stats["changed"]>0
        assert any(f.material=="ISLETA" and f.confirmed for f in partial.faces)
        assert window.ai_runs==1 and "Actuar de nuevo" in window.ai_run_btn.text()
        window.undo()
        if os.name=="nt":
            from .credentials import protect_key,unprotect_key
            assert unprotect_key(protect_key("dummy-offline-test"))=="dummy-offline-test"
        window.dirty = False
        window.close()
        # Current user interface and section quantities must also work in the frozen build.
        from .sections_ui import SectionsDialog
        from .sections import measure, write_reports
        from .measurements_xlsx import write_workbook
        from openpyxl import load_workbook
        active = MainWindow()
        active.source, active.drawing, active.analysis, active.settings = source, drawing, analysis, settings
        active.refresh(fit=True)
        assert not active.canvas.curb_items and active.mode.findData("CURB_INSPECT") == -1
        editor = SectionsDialog(settings, analysis, active, "CALZADA")
        editor.set_rows([("AC-16 surf", "0,05"), ("Zahorra", "0,20")])
        editor.subgrade.setCurrentIndex(editor.subgrade.findData("E2"))
        editor.show()
        app.processEvents()
        assert not editor.grab().isNull()
        editor.accept()
        settings.sections = editor.sections
        reports = measure(analysis)
        expected = sum(analysis.area(f)*.25 for f in analysis.faces if f.material == "CALZADA" and f.shaded)
        assert expected > 0 and abs(reports.volume - expected) < 1e-8
        assert all(p.is_file() for p in write_reports(reports, Path(folder)/"secciones.csv"))
        workbook = load_workbook(write_workbook(reports, Path(folder)/"mediciones.xlsx"))
        assert workbook["Mediciones por calle"]["D7"].data_type == "n"
        workbook.close()
        export_hatches(analysis, Path(folder)/"pavimentos_solos.dxf", source, include_curbs=False, include_street_groups=False)
        assert not any(e.dxf.layer.startswith("BORDILLO_") for e in ezdxf.readfile(Path(folder)/"pavimentos_solos.dxf").modelspace())
        active.manual.activate("MARK")
        assert active.manual.kind.count() == 4
        assert active.mode.currentData() == "MARK"
        active.close()
    Path(marker).write_text(json.dumps({"ok": True, "version": __version__, "faces": 10, "hatches": 10,
                                      "open_contour_islet_assignment": True, "hatches_bylayer": True,
                                      "curbs_review_export_project":True,"custom_pavement_names":True,
                                      "direct_curb_eraser":True,"median_and_cycleway_curbs":True,
                                      "ai_offline_contract":True,"live_api_tested":False,"section_quantities":True}), encoding="utf-8")
