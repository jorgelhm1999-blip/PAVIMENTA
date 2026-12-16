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
