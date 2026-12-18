from pathlib import Path
import csv
import math
import pytest
from shapely.geometry import box
from shapely import union_all

from pavimenta.model import Settings, Face, Analysis
from pavimenta.sections import measure, write_reports, validate_section
from pavimenta.project import save_project, read_project, restore_faces
from pavimenta.cad import export_hatches
import ezdxf


def section(base, *layers):
    return {"subgrade": base, "layers": [{"material": name, "thickness_m": t} for name, t in layers]}


def make_analysis():
    # Coordinates in mm: each square covers exactly 100 m².
    settings = Settings(meters_per_unit=.001, tolerance=20, curve_error=10,
                        finishes={"PAV_juegos": ["Juegos infantiles", "ACERA"]},
                        streets=["Calle Norte", "Calle Sur"],
                        sections={
                            "CALZADA": section("E2", ("AC-16 surf", .05), ("Zahorra", .3)),
                            "ACERA": section("E1", ("Loseta", .08), ("Zahorra", .15)),
                            "PAV_juegos": section("E3", ("Caucho", .04), ("zahorra", .2)),
                        })
    roles = [
        ("CALZADA", "Calle Norte", "", True),
        ("CALZADA", "Calle Sur", "", True),
        ("ACERA", "Calle Norte", "", True),
        ("ACERA", "Calle Norte", "PAV_juegos", True),
        ("MEDIANA", "", "", True),
        ("CALZADA", "Calle Norte", "", False),
        ("EXCLUIR", "", "", True),
    ]
    faces = [Face(i+1, box(i*10000, 0, (i+1)*10000, 10000), material, confirmed, finish=finish, street=street)
             for i, (material, street, finish, confirmed) in enumerate(roles)]
    return Analysis(faces, union_all([f.geometry for f in faces]), [], [], [], {}, settings)


def test_measure_thickness_units_project_street_custom_subgrade_and_missing_area(tmp_path):
    a = make_analysis()
    a.settings.validate()
    m = measure(a)
    assert m.area == pytest.approx(500)
    assert m.missing_area == 100 and m.missing_count == 1 and m.pending_count == 1
    assert m.volume == pytest.approx(117)  # 2*35 + 23 + 24
    totals = {(r.scope, r.street, r.material.casefold(), r.unit): r.quantity for r in m.materials}
    assert totals["Proyecto", "", "zahorra", "m³"] == pytest.approx(95)
    assert totals["Calle", "Calle Norte", "zahorra", "m³"] == pytest.approx(65)
    assert totals["Proyecto", "", "explanada compactada e2", "m²"] == pytest.approx(200)
    assert all(r.volume is None and r.thickness is None for r in m.layers if r.unit == "m²")
    p, layers, totals_path = write_reports(m, tmp_path/"mediciones.csv")
    with p.open(encoding="utf-8-sig") as src:
        rows = list(csv.DictReader(src, delimiter=";"))
    missing, = [r for r in rows if r["Estado"] == "Sin sección"]
    assert missing["Volumen_m3"] == "" and missing["Superficie_m2"] == "100,0000"
    assert "Zahorra" in totals_path.read_text(encoding="utf-8-sig") and "Explanada" in layers.read_text(encoding="utf-8-sig")


@pytest.mark.parametrize("bad", [
    {"subgrade": "", "layers": [{"material": "Zahorra", "thickness_m": .1}]},
    section("E1"), section("E2", ("", .1)), section("E3", ("Zahorra", 0)),
    section("E2", ("Zahorra", -0.1)), section("E1", ("Zahorra", math.inf)),
    section("E1", ("Zahorra", math.nan)),
])
def test_invalid_sections_rejected(bad):
    with pytest.raises(ValueError):
        validate_section(bad)


def test_project_roundtrip_and_optional_cad_groups(tmp_path):
    a = make_analysis()
    source = tmp_path/"source.dxf"
    ezdxf.new().saveas(source)
    project = tmp_path/"project.json"
    save_project(project, source, a, [])
    _, settings, _, saved = read_project(project)
    assert settings.sections == a.settings.sections
    assert settings.finishes == a.settings.finishes
    restored = make_analysis()
    restored.settings = settings
    restore_faces(restored, saved)
    assert measure(restored).volume == pytest.approx(measure(a).volume)
    out = tmp_path/"out.dxf"
    assert export_hatches(a, out, source, include_curbs=False, include_street_groups=False) == 5
    doc = ezdxf.readfile(out)
    assert len(list(doc.groups)) == 0
    assert not doc.audit().has_errors


def test_catalogue_area_pay_items_are_not_geometric_volumes(tmp_path):
    from pavimenta.sections import total_thickness
    a = make_analysis()
    a.faces = a.faces[:1]
    a.settings.sections["CALZADA"] = section("E2",
        ("Slurry rojo óxido férrico", None),
        ("AC16 SURF B 50/70 D", .05), ("Riego de adherencia ECR-1", None),
        ("AC22 BIN 50/70 S", .07), ("Riego de imprimación ECI", None),
        ("Base de hormigón HM-20", .22), ("Zahorra artificial", .25))
    a.settings.validate()
    m = measure(a)
    assert total_thickness(a.settings.sections["CALZADA"]) == pytest.approx(.59)
    assert m.volume == pytest.approx(59)
    assert [r.unit for r in m.layers] == ["m²"]*5 + ["m³", "m³", "m²"]
    assert [r.quantity for r in m.layers] == pytest.approx([100,100,100,100,100,22,25,100])
    assert [r.thickness for r in m.layers[:5]] == [None, .05, None, .07, None]
    _, layer_file, _ = write_reports(m,tmp_path/"p.csv")
    with layer_file.open(encoding="utf-8-sig") as src:
        rows = list(csv.DictReader(src, delimiter=";"))
    assert rows[0]["Volumen_m3"] == "" and rows[0]["Medición"] == "100,0000"
    assert rows[0]["Espesor_m"] == "" and rows[0]["Unidad"] == "m²"
    assert any(r.material == "Slurry rojo óxido férrico" and r.quantity == 100 and r.unit == "m²" for r in m.materials)


@pytest.mark.parametrize("name", ["AC22 BIN 50/70 G","Losa de hormigon 60 x 40",
                                  "Adoquín hormigón color albero 10x20",
                                  "adoquin hormigon color crema 10x20",
                                  "Adoquín hormigón color rojo 10x20"])
def test_wearing_courses_and_pavers_need_thickness_but_are_paid_by_area(name):
    a=make_analysis()
    a.faces=a.faces[:1]
    a.settings.sections["CALZADA"]=section("E1",(name,.08))
    m=measure(a)
    assert m.layers[0].quantity==100 and m.layers[0].unit=="m²" and m.volume==pytest.approx(8)
    with pytest.raises(ValueError):
        validate_section(section("E1",(name,None)))


def test_manual_source_candidates_preserve_native_circle_and_split_block_sides(tmp_path):
    from pavimenta.cad import load_drawing
    from pavimenta.geometry import analyze
    from pavimenta.curbs import selectable_lines
    doc=ezdxf.new()
    m=doc.modelspace()
    m.add_lwpolyline([(0,0),(10,0),(10,10),(0,10)],close=True,dxfattribs={"layer":"ACERA_LIN"})
    m.add_circle((5,5),2,dxfattribs={"layer":"ISLETA_LIN"})
    path=tmp_path/"block.dxf"
    doc.saveas(path)
    s=Settings()
    candidates=selectable_lines(analyze(load_drawing(path,s),s))
    assert len(candidates)==5
    assert sum(c.is_ring for c in candidates)==1
    assert all(c.length==pytest.approx(10) for c in candidates if not c.is_ring)


def test_excel_workbook_street_quantities_detail_and_project_totals(tmp_path):
    from openpyxl import load_workbook
    from shapely.geometry import LineString
    from pavimenta.curbs import Curb
    from pavimenta.measurements_xlsx import write_workbook

    a = make_analysis()
    a.settings.sections["CALZADA"] = section("E2",
        ("AC22 BIN 50/70 S", .08), ("Riego de adherencia ECR-1", None),
        ("Base de hormigón HM-20", .2), ("Zahorra artificial", .25))
    a.settings.sections["ACERA"] = section("E1",
        ("Slurry rojo óxido férrico", None), ("Zahorra artificial", .15))
    # One confirmed assigned section with no street; another still has no section.
    a.faces[3].street = ""
    a.settings.sections["PAV_juegos"] = section("E3", ("=Material personalizado", .04))
    a.curbs = [Curb(LineString([(0, 0), (10000, 0)]), "II", True, True, True, "Manual")]
    a.settings.validate()
    wb = load_workbook(write_workbook(measure(a), tmp_path/"mediciones.xlsx"))
    assert wb.sheetnames == ["Mediciones por calle", "Desglose de capas", "Superficies", "Total proyecto"]

    def rows(name):
        return list(wb[name].iter_rows(min_row=7, values_only=True))

    by_street = {(street, material, unit): quantity for street, material, unit, quantity in rows("Mediciones por calle")}
    assert by_street["Calle Norte", "Zahorra artificial", "m³"] == pytest.approx(40)
    assert by_street["Calle Sur", "Zahorra artificial", "m³"] == pytest.approx(25)
    assert by_street["Calle Norte", "AC22 BIN 50/70 S", "m²"] == 100
    assert by_street["Calle Norte", "Slurry rojo óxido férrico", "m²"] == 100
    assert by_street["Calle Norte", "Riego de adherencia ECR-1", "m²"] == 100
    assert by_street["Sin calle", "=Material personalizado", "m³"] == 4
    assert by_street["Sin calle", "Explanada compactada E3", "m²"] == 100
    assert not any(unit == "m" for _, _, unit in by_street)
    detail = rows("Desglose de capas")
    assert ("Calle Norte", "Calzada", 1, "AC22 BIN 50/70 S", .08, 100, "m²", 100) in detail
    assert any(r[3] == "Slurry rojo óxido férrico" and r[4] is None for r in detail)
    assert any(r[-1] == "Sin sección" and r[-2] is None and r[3] == 100 for r in rows("Superficies"))
    totals = {(material, unit): quantity for material, unit, quantity in rows("Total proyecto")}
    assert totals["Zahorra artificial", "m³"] == pytest.approx(65)
    assert totals["Bordillo tipo II", "m"] == 10
    for ws in wb:
        assert ws.freeze_panes == "B7" and ws.tables
        assert all(cell.data_type != "f" for row in ws for cell in row)
    wb.close()
