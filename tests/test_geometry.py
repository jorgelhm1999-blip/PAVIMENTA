from pathlib import Path
import math

import ezdxf
import pytest
from shapely import union_all
from shapely.geometry import LineString, Point, box

from pavimenta.cad import load_drawing, export_hatches, flatten_entity
from pavimenta.demo import create_demo
from pavimenta.geometry import analyze, propose
from pavimenta.model import Settings, Drawing, SourceLine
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
    with pytest.raises(ValueError,match="CONTORNO_LIN"):
        analyze(d,Settings())
    a = analyze(d,Settings(),[tagged([(0,10),(0,0)],"CONTORNO")])
    assert a.domain.area == 100


def test_closed_piece_does_not_hide_unclosed_second_contour():
    d = drawing([rectangle(0,0,10,10),tagged([(20,0),(30,0),(30,10)],"CONTORNO")])
    with pytest.raises(ValueError,match="abiertos"):
        analyze(d,Settings())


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
