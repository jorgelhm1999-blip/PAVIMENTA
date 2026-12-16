from pathlib import Path
import math

import ezdxf
import pytest
from shapely import union_all
from shapely.geometry import LineString, Point, box

from pavimenta.cad import load_drawing, export_hatches, flatten_entity
from pavimenta.demo import create_demo
from pavimenta.geometry import analyze, propose
from pavimenta.model import Settings, Drawing, SourceLine, CATEGORIES
from pavimenta.project import save_project, read_project, restore_faces


def tagged(coords, category):
    return SourceLine(LineString(coords), category)


def rectangle(x1, y1, x2, y2, category="CONTORNO"):
    return tagged([(x1,y1),(x2,y1),(x2,y2),(x1,y2),(x1,y1)], category)


def drawing(lines):
    return Drawing(Path("test.dxf"), lines, [], [])


def test_roundabout_category_holes_and_full_coverage(tmp_path):
    path = tmp_path / "demo.dxf"
    create_demo(path)
    settings = Settings()
    a = analyze(load_drawing(path, settings), settings)
    assert len(a.faces) == 10
    assert union_all([f.geometry for f in a.faces]).symmetric_difference(a.domain).area < 1e-6
    assert sum(f.geometry.area for f in a.faces) == pytest.approx(a.domain.area, abs=1e-5)
    center = Point(440000, 4460000)
    island = next(f for f in a.faces if f.geometry.contains(center))
    road = next(f for f in a.faces if f.geometry.contains(Point(440023, 4460000)))
    ring = next(f for f in a.faces if f.geometry.contains(Point(440014.5, 4460000)))
    assert (island.material, road.material, ring.material) == ("ISLETA", "CALZADA", "ACERA")
    assert len(road.geometry.interiors) == 3
    assert not road.geometry.covers(center)
    assert not any(f.confirmed for f in a.faces)
    assert {f.material for f in a.faces} == {"CALZADA", "ACERA", "ISLETA", "MEDIANA", "APARCAMIENTO", "CARRIL BICI"}


def test_clips_geometry_and_excludes_nested_contour():
    lines = [rectangle(0,0,20,20), rectangle(8,8,12,12), tagged([(-10,5),(30,5)], "ACERA")]
    a = analyze(drawing(lines), Settings())
    assert a.domain.area == pytest.approx(384)
    assert sum(f.geometry.area for f in a.faces) == pytest.approx(384)
    assert not any(f.geometry.covers(Point(10,10)) for f in a.faces)
    assert all(a.domain.covers(f.geometry) for f in a.faces)


def test_disjoint_contours_are_not_filled_between():
    a = analyze(drawing([rectangle(0,0,10,10),rectangle(20,0,30,10)]),Settings())
    assert len(a.faces) == 2
    assert a.domain.area == 200
    assert not a.domain.covers(Point(15,5))


def test_no_fallback_to_bounding_box_on_open_contour():
    d = drawing([tagged([(0,0),(10,0),(10,10),(0,10)],"CONTORNO")])
    partial = analyze(d,Settings())
    assert not partial.contour_complete
    assert partial.faces == []
    assert partial.domain.is_empty
    assert len(partial.issue_points) == 2
    a = analyze(d,Settings(),[tagged([(0,10),(0,0)],"CONTORNO")])
    assert a.domain.area == 100
    assert a.contour_complete


def test_closed_piece_does_not_hide_unclosed_second_contour():
    d = drawing([rectangle(0,0,10,10),tagged([(20,0),(30,0),(30,10)],"CONTORNO")])
    a = analyze(d,Settings())
    assert not a.contour_complete
    assert len(a.faces) == 1
    assert a.domain.area == 100
    assert any("límite global" in message for message in a.warnings)


def test_endpoint_to_segment_snap_and_no_large_gap_repair():
    d = drawing([rectangle(0,0,10,10),tagged([(5,.009),(5,9.991)],"ACERA")])
    a = analyze(d,Settings(tolerance=.02))
    assert len(a.faces) == 2
    assert not a.issues
    assert any("extremos" in msg for msg in a.warnings)
    a = analyze(d,Settings(tolerance=.001))
    assert len(a.faces) == 1
    assert a.issues


def test_dangling_pavement_edges_are_reported():
    a = analyze(drawing([rectangle(0,0,10,10),tagged([(2,2),(4,4)],"ACERA")]),Settings())
    assert len(a.faces) == 1
    assert a.issues


def test_tiny_faces_are_retained_without_proposal():
    a = analyze(drawing([rectangle(0,0,10,10),rectangle(1,1,1.05,1.05,"ISLETA")]),Settings())
    tiny = min(a.faces,key=lambda f:f.geometry.area)
    assert tiny.geometry.area == pytest.approx(.0025)
    assert tiny.material == "SIN ASIGNAR"
    assert sum(f.geometry.area for f in a.faces) == pytest.approx(100)


def test_manual_seed_preserves_confirmed_materials(tmp_path):
    path = tmp_path / "demo.dxf"
    create_demo(path)
    a = analyze(load_drawing(path,Settings()),Settings())
    island = next(f for f in a.faces if f.material == "ISLETA")
    island.material, island.confirmed = "EXCLUIR", True
    road = next(f for f in a.faces if f.material == "CALZADA")
    propose(a,road.id-1)
    assert island.material == "EXCLUIR" and island.confirmed


def test_read_layers_blocks_curves_and_ignore_markings(tmp_path):
    doc = ezdxf.new("R2018")
    doc.units=6
    msp=doc.modelspace()
    doc.layers.new("XREF|ACERA_LIN")
    doc.layers.new("CONTORNO_LIN")
    msp.add_lwpolyline([(0,0),(100,0),(100,100),(0,100)],close=True,dxfattribs={"layer":"CONTORNO_LIN"})
    block=doc.blocks.new("PAVIMENTO")
    block.add_circle((0,0),5)
    msp.add_blockref("PAVIMENTO",(40,40),dxfattribs={"layer":"XREF|ACERA_LIN","xscale":2,"yscale":2})
    msp.add_line((0,0),(100,100))
    msp.add_hatch(dxfattribs={"layer":"XREF|ACERA_LIN"})
    path=tmp_path/"blocks.dxf"
    doc.saveas(path)
    loaded=load_drawing(path,Settings())
    assert len(loaded.lines)==2
    assert any("HATCH" in msg for msg in loaded.warnings)
    a=analyze(loaded,Settings())
    assert len(a.faces)==2
    inner=min(a.faces,key=lambda f:f.geometry.area)
    assert inner.geometry.area==pytest.approx(math.pi*100,abs=.7)


def test_export_has_real_hatches_and_interior_loops(tmp_path):
    path=tmp_path/"demo.dxf"
    create_demo(path)
    before=path.read_bytes()
    a=analyze(load_drawing(path,Settings()),Settings())
    out=tmp_path/"result.dxf"
    with pytest.raises(ValueError,match="confirmados"):
        export_hatches(a,out,path)
    # Confirm only road: the other proposed faces must not be exported.
    road=next(f for f in a.faces if f.material=="CALZADA")
    road.confirmed=True
    assert export_hatches(a,out,path)==1
    result=ezdxf.readfile(out)
    hatches=list(result.modelspace().query("HATCH"))
    assert len(hatches)==1
    assert len(hatches[0].paths)==1+len(road.geometry.interiors)
    assert hatches[0].dxf.hatch_style==0
    assert result.header["$INSUNITS"]==6
    assert not result.audit().has_errors
    assert path.read_bytes()==before
    with pytest.raises(ValueError,match="origen"):
        export_hatches(a,path,path)
    export_hatches(a,out,path,pattern="ANSI31",scale=2)
    assert ezdxf.readfile(out).modelspace().query("HATCH")[0].dxf.pattern_name=="ANSI31"


@pytest.mark.parametrize("pattern",["SOLID","ANSI31","ANSI32","AR-CONC"])
def test_exported_hatches_take_color_from_their_layer(tmp_path,pattern):
    source = tmp_path/"demo.dxf"
    create_demo(source)
    a = analyze(load_drawing(source,Settings()),Settings())
    for face in a.faces:
        face.confirmed = True
    output = tmp_path/"bylayer.dxf"
    export_hatches(a,output,source,pattern=pattern)
    doc = ezdxf.readfile(output)
    entities = list(doc.modelspace().query("HATCH LWPOLYLINE"))
    assert len(doc.modelspace().query("HATCH")) == 10
    assert entities
    for entity in entities:
        assert entity.dxf.color == 256, (entity.dxftype(),entity.dxf.layer)
        assert not entity.dxf.hasattr("true_color")
        assert not entity.dxf.hasattr("color_name")
    for material,(_,color) in CATEGORIES.items():
        if material in {"SIN ASIGNAR","EXCLUIR"}:
            continue
        expected = tuple(int(color[i:i+2],16) for i in (1,3,5))
        layer = doc.layers.get("PAV_SOMB_"+material.replace(" ","_"))
        assert layer.rgb == expected


def test_units_change_areas_not_coordinates(tmp_path):
    s=Settings(meters_per_unit=.001,tolerance=20,curve_error=10)
    a=analyze(drawing([rectangle(0,0,10000,10000)]),s)
    f=a.faces[0]
    assert a.area(f)==pytest.approx(100)
    f.material,f.confirmed="CALZADA",True
    path=tmp_path/"mm.dxf"
    export_hatches(a,path)
    doc=ezdxf.readfile(path)
    assert doc.units==4
    assert max(x for x,y,*_ in doc.modelspace().query("LWPOLYLINE")[0].get_points())==10000


def test_session_restores_by_geometry_and_rejects_modified_source(tmp_path):
    source=tmp_path/"demo.dxf"
    create_demo(source)
    a=analyze(load_drawing(source,Settings()),Settings())
    a.faces[0].material,a.faces[0].confirmed="EXCLUIR",True
    session=tmp_path/"demo.pavimenta.json"
    save_project(session,source,a,[])
    src,settings,extras,saved=read_project(session)
    new=analyze(load_drawing(src,settings),settings,extras)
    assert restore_faces(new,saved)==len(a.faces)
    assert new.faces[0].material=="EXCLUIR" and new.faces[0].confirmed
    source.write_bytes(source.read_bytes()+b"\n")
    with pytest.raises(ValueError,match="cambiado"):
        read_project(session)


def test_source_cannot_be_overwritten_by_project(tmp_path):
    source=tmp_path/"demo.dxf"
    create_demo(source)
    a=analyze(load_drawing(source,Settings()),Settings())
    with pytest.raises(ValueError,match="origen"):
        save_project(source,source,a,[])


def test_large_radius_arcs_keep_requested_sagitta_and_bulges_keep_direction():
    doc=ezdxf.new("R2018")
    circle=doc.modelspace().add_circle((440000,4460000),10000)
    points=flatten_entity(circle,.01)
    center=Point(440000,4460000)
    for left,right in zip(points,points[1:]):
        midpoint=Point((left.x+right.x)/2,(left.y+right.y)/2)
        assert 10000-midpoint.distance(center) <= .010001
    # Clockwise semicircle plus straight closing chord, followed by another
    # vertex: reversed ARC storage must not break polyline connectivity.
    pl=doc.modelspace().add_lwpolyline([(0,0,-1),(10,0,0),(10,5,0)],format="xyb",close=True)
    points=flatten_entity(pl,.01)
    assert points[0].isclose(points[-1])
    assert points[0].isclose((0,0,0))
    assert max(a.distance(b) for a,b in zip(points,points[1:])) <= math.sqrt(125)+1e-8
    assert any(p.y > 4.9 for p in points[:-2])


def test_tiny_circle_is_not_collapsed_by_curve_tolerance():
    doc=ezdxf.new("R2018")
    circle=doc.modelspace().add_circle((0,0),.001)
    points=flatten_entity(circle,.01)
    from shapely.geometry import Polygon
    assert len(points) >= 9
    assert Polygon([(p.x,p.y) for p in points]).area > 0


def test_closed_islet_with_open_global_limit_is_assignable_and_exportable(tmp_path):
    # Regression of the screenshot: open outer limit, two closed central rings.
    d = drawing([tagged([(0,0),(100,0),(100,100),(0,100)],"CONTORNO"),
                 SourceLine(Point(50,50).buffer(10,quad_segs=32).exterior,"ISLETA"),
                 SourceLine(Point(50,50).buffer(12,quad_segs=32).exterior,"ACERA")])
    a = analyze(d,Settings())
    assert not a.contour_complete
    assert len(a.faces) == 2
    assert a.domain.area == pytest.approx(Point(50,50).buffer(12,quad_segs=32).area,abs=1e-3)
    island = next(f for f in a.faces if f.geometry.covers(Point(50,50)))
    assert island.material == "ISLETA"
    assert not any(f.material == "CALZADA" for f in a.faces)
    # Only the two actual open contour endpoints are markers, never the circles.
    assert len(a.issue_points) == 2
    assert all(p.x == 0 for p in a.issue_points)
    island.confirmed = True
    output = tmp_path/"isleta.dxf"
    assert export_hatches(a,output) == 1
    assert ezdxf.readfile(output).modelspace().query("HATCH")[0].dxf.layer == "PAV_SOMB_ISLETA"


def test_manual_closure_creates_local_face_before_global_contour_is_closed():
    d = drawing([tagged([(0,0),(100,0),(100,100)],"CONTORNO"),
                 tagged([(20,20),(40,20),(40,30),(20,30)],"APARCAMIENTO")])
    before = analyze(d,Settings())
    assert before.faces == []
    closure = tagged([(20,30),(20,20)],"CIERRE")
    after = analyze(d,Settings(),[closure])
    assert not after.contour_complete
    assert len(after.faces) == 1
    assert after.faces[0].geometry.area == 200
    assert after.faces[0].material == "SIN ASIGNAR"


def test_absent_contour_retains_only_bounded_local_regions():
    a = analyze(drawing([rectangle(5,5,10,10,"ISLETA"),
                         tagged([(-100,-100),(100,100)],"ACERA")]),Settings())
    assert not a.contour_complete
    assert a.faces
    assert a.domain.area == pytest.approx(25)


def test_partial_contour_still_respects_known_nested_exclusion():
    d = drawing([rectangle(0,0,20,20),rectangle(5,5,10,10),
                 tagged([(30,0),(40,0)],"CONTORNO")])
    a = analyze(d,Settings())
    assert not a.contour_complete
    assert a.domain.area == pytest.approx(375)
    assert not any(f.geometry.covers(Point(7,7)) for f in a.faces)


@pytest.mark.parametrize("layer",["APARCAM_LIN","XREF|APARCAM_LIN","APARCAMIENTO_LIN"])
def test_corrected_parking_layer_and_legacy_alias(tmp_path,layer):
    doc = ezdxf.new("R2018")
    doc.layers.new(layer)
    doc.modelspace().add_lwpolyline([(0,0),(10,0),(10,5),(0,5)],close=True,dxfattribs={"layer":layer})
    source = tmp_path/"parking.dxf"
    doc.saveas(source)
    loaded = load_drawing(source,Settings())
    assert len(loaded.lines) == 1
    assert loaded.lines[0].category == "APARCAMIENTO"
    a = analyze(loaded,Settings())
    assert a.faces[0].material == "APARCAMIENTO"


def test_old_project_settings_use_corrected_parking_name():
    s = Settings(layer_map={"APARCAMIENTO_LIN":"APARCAMIENTO"})
    assert s.layer_map == {"APARCAM_LIN":"APARCAMIENTO"}


def test_open_domain_acera_ring_exports_two_curved_loops(tmp_path):
    doc = ezdxf.new()
    x, y = 440000, 4460000
    m = doc.modelspace()
    m.add_circle((x,y), 10, dxfattribs={'layer':'ISLETA_LIN'})
    m.add_lwpolyline([(x-12,y,1), (x+12,y,1)], format='xyb', close=True,
                     dxfattribs={'layer':'ACERA_LIN'})
    m.add_line((x-30,y-30), (x+30,y-30), dxfattribs={'layer':'CONTORNO_LIN'})
    source = tmp_path/'curvas.dxf'
    doc.saveas(source)
    a = analyze(load_drawing(source, Settings()), Settings())
    ring = next(f for f in a.faces if f.geometry.interiors)
    assert ring.material == 'ACERA' and not a.contour_complete
    ring.confirmed = True
    out = tmp_path/'corona.dxf'
    export_hatches(a, out, source)
    result = ezdxf.readfile(out)
    hatch, = result.modelspace().query('HATCH')
    assert len(hatch.paths) == 2
    for loop in hatch.paths:
        assert 2 <= len(loop.vertices) <= 6
        assert abs(sum(4*math.atan(b) for _,_,b in loop.vertices)) == pytest.approx(2*math.pi, abs=1e-5)
    assert all(p.has_arc for p in result.modelspace().query('LWPOLYLINE'))
    assert not result.audit().has_errors


def test_local_review_recovers_same_layer_annulus_outside_parcel(tmp_path):
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(30,30),(40,30),(40,40),(30,40)],close=True,dxfattribs={"layer":"CONTORNO_LIN"})
    for r in (10,12):
        m.add_circle((0,0),r,dxfattribs={"layer":"ISLETA_LIN"})
    path = tmp_path/"glorieta.dxf"
    doc.saveas(path)
    drawing = load_drawing(path, Settings())
    assert len(analyze(drawing, Settings()).faces) == 1
    analysis = analyze(drawing, Settings(local_faces=True))
    ring, = [f for f in analysis.faces if f.geometry.covers(Point(11,0))]
    assert ring.material == "ACERA" and not ring.confirmed
    assert not ring.geometry.covers(Point(0,0))
    ring.confirmed = True
    export_hatches(analysis, tmp_path/"corona.dxf")
    hatch, = ezdxf.readfile(tmp_path/"corona.dxf").modelspace().query("HATCH")
    assert len(hatch.paths)==2 and all(any(b for x,y,b in loop.vertices) for loop in hatch.paths)


def test_recover_one_excluded_polygon_and_preserve_other_exclusions():
    from pavimenta.geometry import diagnose_point
    from pavimenta.model import polygon_key
    d = drawing([rectangle(0,0,100,100), rectangle(10,10,20,20),
                 rectangle(30,30,40,40)])
    settings = Settings()
    original = analyze(d, settings)
    assert len(original.faces) == 1
    poly, ends = diagnose_point(original, Point(15,15))
    assert poly.area == pytest.approx(100) and not ends
    settings.recovered_faces.append(polygon_key(poly))
    recovered = analyze(d, settings)
    assert len(recovered.faces) == 2 and not recovered.contour_complete
    assert recovered.domain.covers(Point(15,15))
    assert not recovered.domain.covers(Point(35,35))
    assert sum(f.geometry.area for f in recovered.faces) == pytest.approx(recovered.domain.area)
    assert any("recuperados manualmente" in w for w in recovered.warnings)


def test_diagnostics_of_open_loop_do_not_invent_polygon():
    from pavimenta.geometry import diagnose_point
    a = analyze(drawing([tagged([(0,0),(10,0),(10,10),(0,10),(0,1)],"ACERA")]), Settings())
    polygon, ends = diagnose_point(a, Point(5,5))
    assert polygon is None and len(ends) == 2
