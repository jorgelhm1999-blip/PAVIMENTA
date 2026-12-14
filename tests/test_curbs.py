from pathlib import Path
import math

import ezdxf
import pytest
from shapely import union_all
from shapely.geometry import LineString, Point, box

from pavimenta.model import Analysis, Face, Settings, SourceLine
from pavimenta.curbs import generate, split, current, geometry_key
from pavimenta.project import save_project, read_project, restore_faces
from pavimenta.cad import export_hatches, pavement_layer_names, load_drawing
from pavimenta.geometry import analyze
from pavimenta.snapping import SnapIndex


def street():
    faces = [Face(1, box(0, 0, 20, 2), 'ACERA', True),
             Face(2, box(0, 2, 20, 6), 'CALZADA', True),
             Face(3, box(0, 6, 10, 8), 'APARCAMIENTO', True),
             Face(4, box(10, 6, 20, 8), 'ACERA', True)]
    lines = [SourceLine(LineString([(0, 0), (20, 0)]), 'CONTORNO'),
             SourceLine(LineString([(10, 0), (10, -8), (20, -8)]), 'CONTORNO')]
    return Analysis(faces, union_all([f.geometry for f in faces]), lines, [], [], {}, Settings())


def test_shared_edges_and_parcel_divisions():
    a = street()
    generate(a)
    totals = {kind: sum(c.geometry.length for c in a.curbs if c.kind == kind) for kind in ('III', 'IV')}
    assert totals == pytest.approx({'III': 32, 'IV': 30})
    assert not any(c.geometry.intersects(Point(10, -4)) for c in a.curbs)
    assert all(not c.confirmed for c in a.curbs)
    assert sum(c.geometry.length for c in a.curbs) == pytest.approx(union_all([c.geometry for c in a.curbs]).length)
    # The parcel junction splits the back-of-sidewalk into editable sections.
    assert len([c for c in a.curbs if c.geometry.distance(Point(5, 0)) < 1e-8]) == 1
    assert all(c.geometry.length <= 10.001 for c in a.curbs if c.geometry.distance(Point(5, 0)) < 1e-8)
    assert current(a)


def test_roundabout_ring_without_special_crossing_inference():
    island = Point(0, 0).buffer(10, quad_segs=48)
    outer = Point(0, 0).buffer(12, quad_segs=48)
    a = Analysis([Face(1, island, 'ISLETA'), Face(2, outer.difference(island), 'ACERA')],
                 outer, [], [], [], {}, Settings())
    generate(a)
    assert len(a.curbs) == 1
    assert a.curbs[0].kind == 'VI'
    assert a.curbs[0].geometry.length == pytest.approx(2*math.pi*10, rel=.001)


def test_split_remove_and_recalculate_keeps_manual_review():
    a = street()
    generate(a)
    index = next(i for i, c in enumerate(a.curbs) if c.geometry.distance(Point(5, 0)) < 1e-8)
    original = a.curbs[index]
    pieces = split(original, Point(4, 0))
    pieces[0].enabled = False
    pieces[0].confirmed = True
    pieces[1].kind = 'II'
    pieces[1].confirmed = True
    a.curbs[index:index+1] = pieces
    generate(a)
    for piece in pieces:
        match = next(c for c in a.curbs if geometry_key(c.geometry) == geometry_key(piece.geometry))
        assert (match.kind, match.enabled, match.confirmed) == (piece.kind, piece.enabled, piece.confirmed)
    assert not any(c.geometry.equals(original.geometry) for c in a.curbs)
    assert sum(c.geometry.length for c in a.curbs) == pytest.approx(62)
    with pytest.raises(ValueError):
        split(pieces[0], Point(pieces[0].geometry.coords[0]))


def test_export_review_layers_lengths_units_and_custom_names(tmp_path):
    a = street()
    a.settings.pavement_names = {'ACERA': 'Loseta hidráulica', 'APARCAMIENTO': 'Adoquín color crema'}
    a.settings.meters_per_unit = .001
    a.settings.validate()
    generate(a)
    for c in a.curbs:
        c.confirmed = True
    a.curbs[0].enabled = False
    path = tmp_path/'result.dxf'
    export_hatches(a, path)
    doc = ezdxf.readfile(path)
    assert not doc.audit().has_errors
    assert 'PAV_SOMB_LOSETA_HIDRAULICA' in doc.layers
    assert 'PAV_SOMB_ADOQUIN_COLOR_CREMA' in doc.layers
    exported = [e for e in doc.modelspace().query('LWPOLYLINE') if e.dxf.layer.startswith('BORDILLO_')]
    assert len(exported) == len(a.curbs)-1
    for e in exported:
        assert e.dxf.color == 256
        assert e.get_xdata('PAVIMENTA')[-1].value == pytest.approx(LineString(e.get_points('xy')).length*.001)
    a.faces[0].material = 'EXCLUIR'
    assert not current(a)
    with pytest.raises(ValueError, match='han cambiado'):
        export_hatches(a, path)
    export_hatches(a, path, include_curbs=False)
    assert not any(e.dxf.layer.startswith('BORDILLO_') for e in ezdxf.readfile(path).modelspace())


def test_names_keep_distinct_valid_cad_layers_and_internal_roles():
    s = Settings(pavement_names={'ACERA': 'A/B', 'ISLETA': 'A:B'})
    s.validate()
    names = pavement_layer_names(s)
    assert names['ACERA'] != names['ISLETA']
    with pytest.raises(ValueError, match='distinto'):
        Settings(pavement_names={'ACERA': 'Calzada'}).validate()


def test_project_restores_curb_edits_and_names_and_old_projects(tmp_path):
    from pavimenta.demo import create_demo
    source = tmp_path/'demo.dxf'
    create_demo(source)
    settings = Settings(pavement_names={'ACERA': 'Loseta hidráulica'})
    a = analyze(load_drawing(source, settings), settings)
    generate(a)
    assert a.curbs
    a.curbs[0].kind, a.curbs[0].enabled, a.curbs[0].manual = 'IX-B', False, True
    saved = tmp_path/'test.pavimenta.json'
    save_project(saved, source, a, [])
    src, s, extras, rows = read_project(saved)
    restored = analyze(load_drawing(src, s), s, extras)
    restore_faces(restored, rows)
    assert restored.settings.pavement_name('ACERA') == 'Loseta hidráulica'
    assert [(c.kind, c.enabled, c.manual) for c in restored.curbs] == [(c.kind, c.enabled, c.manual) for c in a.curbs]
    assert current(restored)
    import json
    payload = json.loads(saved.read_text())
    del payload['curbs']
    del payload['curbs_signature']
    del payload['settings']['pavement_names']
    saved.write_text(json.dumps(payload))
    src, s, extras, rows = read_project(saved)
    old = analyze(load_drawing(src, s), s, extras)
    restore_faces(old, rows)
    assert old.curbs == []
    assert s.pavement_name('ACERA') == 'Acera'


def test_snap_prioritizes_endpoint_even_when_other_segment_is_closer():
    index = SnapIndex([SourceLine(LineString([(0, 0), (10, 0)]), 'ACERA'),
                       SourceLine(LineString([(-100, .001), (100, .001)]), 'CONTORNO')])
    assert index.target(.002, .001, .01) == ((0., 0.), 'Extremo')
    assert index.target(4, .0005, .01)[1] == 'Sobre línea'
    assert index.target(4, 1, .01) == ((4, 1), None)


@pytest.mark.parametrize('left,right,kind', [
    ('MEDIANA', 'CALZADA', 'III'), ('CALZADA', 'MEDIANA', 'III'),
    ('CARRIL BICI', 'ACERA', 'VI'), ('ACERA', 'CARRIL BICI', 'VI'),
])
def test_additional_curb_rules_ignore_display_names_and_export_by_type(tmp_path, left, right, kind):
    faces = [Face(1, box(0, 0, 4, 10), left, True), Face(2, box(4, 0, 8, 10), right, True)]
    settings = Settings(pavement_names={'MEDIANA': 'Adoquín color crema', 'ACERA': 'Loseta hidráulica'})
    a = Analysis(faces, box(0, 0, 8, 10), [], [], [], {}, settings)
    generate(a)
    assert len(a.curbs) == 1
    curb = a.curbs[0]
    assert curb.kind == kind
    assert curb.geometry.length == pytest.approx(10)
    assert curb.geometry.equals(LineString([(4, 0), (4, 10)]))
    assert not curb.confirmed
    curb.confirmed = True
    output = tmp_path/'new_rules.dxf'
    export_hatches(a, output)
    doc = ezdxf.readfile(output)
    exported = [e for e in doc.modelspace() if e.dxf.layer.startswith('BORDILLO_')]
    assert len(exported) == 1
    assert exported[0].dxf.layer == 'BORDILLO_'+kind
    assert not doc.audit().has_errors


def test_finish_project_and_one_text_per_exported_hatch(tmp_path):
    a = street()
    a.settings.finishes['PAV_test'] = ['Loseta hidráulica', 'ACERA']
    a.faces[0].finish = 'PAV_test'
    a.faces[1].confirmed = False
    a.faces[2].material = 'EXCLUIR'
    output = tmp_path/'acabados.dxf'
    export_hatches(a, output)
    model = ezdxf.readfile(output).modelspace()
    assert {e.dxf.layer for e in model.query('HATCH')} == {'PAV_SOMB_LOSETA_HIDRAULICA','PAV_SOMB_ACERA'}
    labels = list(model.query('TEXT[layer=="PAV_NODOS_TXT"]'))
    assert sorted(e.dxf.text for e in labels) == ['1','4']
    for e in labels:
        assert a.faces[int(e.dxf.text)-1].geometry.contains(Point(tuple(e.dxf.align_point)[:2]))
    saved = tmp_path/'proyecto.json'
    save_project(saved, output, a, [])
    _, settings, _, rows = read_project(saved)
    restored = street()
    restored.settings = settings
    restore_faces(restored, rows)
    assert settings.pavement_name(settings.face_key(restored.faces[0])) == 'Loseta hidráulica'
    assert restored.faces[0].material == 'ACERA'
