from collections import Counter
from pathlib import Path
import os
import tempfile
import math
import re
import unicodedata

import ezdxf
from ezdxf.math import Vec3
from shapely.geometry import LineString

from .model import Drawing, SourceLine, normalize_layer, CATEGORIES
from . import __version__
from .curbs import CURB_TYPES, current


def pavement_layer_names(settings):
    result, used = {}, set()
    for key in [*CATEGORIES, *settings.finishes]:
        text = unicodedata.normalize("NFKD", settings.pavement_name(key)).encode("ascii", "ignore").decode()
        suffix = re.sub(r"[^A-Z0-9_-]+", "_", text.upper()).strip("_") or key.replace(" ", "_")
        if suffix in used:
            suffix += "_" + key.replace(" ", "_")
        while suffix in used:
            suffix += "_"
        used.add(suffix)
        result[key] = suffix
    return result


def flatten_entity(entity, distance):
    """Use native circular geometry, avoiding cubic-Bezier arc approximation.

    At large radii the Bezier conversion error alone can exceed the requested
    chord tolerance, even with arbitrarily fine subsequent subdivision.
    """
    kind = entity.dxftype()
    if kind == "LINE":
        return [Vec3(entity.dxf.start), Vec3(entity.dxf.end)]
    if kind in {"ARC", "CIRCLE"}:
        # Preserve tiny circles too: a loose tolerance must not collapse their
        # entire ring into a point or a two-edge line.
        effective = min(distance, abs(entity.dxf.radius) * (1-math.cos(math.pi/8)))
        return list(entity.flattening(effective)) if effective > 0 else []
    if kind in {"ELLIPSE", "SPLINE"}:
        return list(entity.flattening(distance, segments=8))
    if kind == "POLYLINE" and entity.is_3d_polyline:
        points = list(entity.points_in_wcs())
        if entity.is_closed and points and not points[0].isclose(points[-1]):
            points.append(points[0])
        return points
    vertices = list(entity.vertices_in_wcs() if kind == "LWPOLYLINE" else entity.points_in_wcs())
    if not vertices:
        return []
    result, anchor = [], Vec3(vertices[0])
    for part in entity.virtual_entities():
        points = flatten_entity(part, distance)
        if not points:
            continue
        if anchor.distance(points[-1]) < anchor.distance(points[0]):
            points.reverse()
        result.extend(points if not result else points[1:])
        anchor = points[-1]
    closed = entity.closed if kind == "LWPOLYLINE" else entity.is_closed
    if closed and result and not result[0].isclose(result[-1]):
        result.append(result[0])
    return result


def native_chords(entity, distance):
    kind = entity.dxftype()
    if kind in {"ARC", "CIRCLE"}:
        normal = entity.dxf.extrusion
        if abs(normal.x) + abs(normal.y) > 1e-10:
            return  # the XY projection is an ellipse
        center = entity.ocs().to_wcs(entity.dxf.center)
        points = flatten_entity(entity, distance)
        if kind == "CIRCLE" and points:
            points[-1] = points[0]
        for a, b in zip(points, points[1:]):
            yield ((a.x, a.y), (b.x, b.y), (center.x, center.y))
    elif kind in {"LWPOLYLINE", "POLYLINE"} and not getattr(entity, "is_3d_polyline", False):
        for part in entity.virtual_entities():
            if part.dxftype() == "ARC":
                yield from native_chords(part, distance)


def circular_paths(analysis):
    """Match only complete, unmodified native chords on the analysis precision grid."""
    from shapely import set_precision
    from shapely.geometry import Point
    from functools import lru_cache
    grid = max(1e-8, min(analysis.settings.curve_error,
                          analysis.settings.tolerance or analysis.settings.curve_error)/1000)
    @lru_cache(maxsize=65536)
    def key(xy):
        return set_precision(Point(xy), grid).coords[0]
    lookup = {}
    for line in analysis.lines:
        for a, b, center in line.arcs:
            a, b = key(a), key(b)
            if a != b:
                lookup[a,b] = lookup[b,a] = center
    def vertices(ring):
        coords = list(ring.coords)
        out = []
        prev, sweep = None, 0.
        for a, b in zip(coords, coords[1:]):
            center = lookup.get((key(a),key(b))) if lookup else None
            if center is None:
                out.append((*a, 0.))
                prev, sweep = None, 0.
                continue
            x, y = center
            ax, ay, bx, by = a[0]-x, a[1]-y, b[0]-x, b[1]-y
            angle = math.atan2(ax*by-ay*bx, ax*bx+ay*by)
            if prev == center and sweep*angle > 0 and abs(sweep+angle) <= math.pi:
                sweep += angle
                out[-1] = (*out[-1][:2], math.tan(sweep/4))
            else:
                sweep = angle
                out.append((*a, math.tan(angle/4)))
            prev = center
        return out
    return vertices


def configure_oda(executable=""):
    if executable:
        path = Path(executable)
        if not path.is_file() or path.suffix.lower() != ".exe":
            raise ValueError("Selecciona ODAFileConverter.exe instalado en tu equipo.")
        ezdxf.options.set("odafc-addon", "win_exec_path", str(path.resolve()))
        return
    if os.name == "nt":
        roots = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ODA"]
        paths = [p for root in roots for p in root.glob("*/ODAFileConverter.exe")]
        if paths:
            ezdxf.options.set("odafc-addon", "win_exec_path", str(sorted(paths)[-1]))


def read_document(path, oda_path=""):
    path = Path(path)
    if path.suffix.lower() == ".dwg":
        from ezdxf.addons import odafc
        configure_oda(oda_path)
        if not odafc.is_installed():
            raise ValueError("Para abrir DWG instala ODA File Converter y selecciona su ejecutable en Ajustes. También puedes guardar el dibujo como DXF desde AutoCAD/Civil 3D.")
        return odafc.readfile(path, audit=True)
    if path.suffix.lower() != ".dxf":
        raise ValueError("Selecciona un archivo DXF o DWG.")
    return ezdxf.readfile(path)


def load_drawing(path, settings, oda_path="", document=None):
    settings.validate()
    doc = document if document is not None else read_document(path, oda_path)
    lines, warnings, ignored = [], [], Counter()
    layers = [layer.dxf.name for layer in doc.layers]
    layer_map = {settings.layer_key(k): v for k, v in settings.layer_map.items()}
    visited = 0
    nonplanar = False

    def visit(entity, inherited_layer="0", depth=0):
        nonlocal visited, nonplanar
        visited += 1
        if visited > 1000000:
            raise ValueError("El dibujo supera un millón de entidades. Exporta una copia con las capas de pavimentación.")
        layer = entity.dxf.get("layer", "0")
        if layer == "0":
            layer = inherited_layer
        kind = entity.dxftype()
        if kind == "INSERT":
            if depth >= 12:
                warnings.append("Bloque con anidación excesiva: no se ha procesado.")
                return
            block = doc.blocks.get(entity.dxf.name)
            if block is not None and block.block.dxf.flags & (4 | 8):
                warnings.append(f"Referencia externa no cargada: {entity.dxf.name}. Vincúlala o exporta sus líneas a DXF.")
                return
            inserts = entity.multi_insert() if entity.mcount > 1 else [entity]
            for insert in inserts:
                def skipped(child, reason):
                    ignored[f"bloque: {child.dxftype()} ({reason})"] += 1
                for child in insert.virtual_entities(skipped_entity_callback=skipped):
                    visit(child, layer, depth+1)
            return
        category = layer_map.get(settings.layer_key(layer))
        if category is None:
            return
        if kind not in {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"}:
            ignored[kind] += 1
            return
        if kind == "POLYLINE" and (entity.is_poly_face_mesh or entity.is_polygon_mesh):
            ignored["MALLA"] += 1
            return
        try:
            points = flatten_entity(entity, settings.curve_error)
            if len(points) < 2:
                return
            if max(p.z for p in points) - min(p.z for p in points) > settings.curve_error:
                nonplanar = True
            coords = [(p.x, p.y) for p in points]
            # A full native circle must close exactly, even at UTM coordinates.
            if kind == "CIRCLE" and coords[0] != coords[-1]:
                coords[-1] = coords[0]
            geometry = LineString(coords)
            if geometry.length > 1e-10:
                lines.append(SourceLine(geometry, category, layer, entity.dxf.get("handle", ""), tuple(native_chords(entity, settings.curve_error))))
        except Exception as exc:
            ignored[f"{kind} ({type(exc).__name__})"] += 1

    for entity in doc.modelspace():
        visit(entity)
    if ignored:
        warnings.append("Entidades no utilizadas en capas seleccionadas: " + ", ".join(f"{k}: {v}" for k, v in ignored.items()))
    if nonplanar:
        warnings.append("Hay geometría con cotas Z variables: el cálculo utiliza su proyección XY.")
    if not lines:
        raise ValueError("No se han encontrado líneas en las capas configuradas. Revisa sus nombres y si están en referencias externas.")
    units = doc.header.get("$INSUNITS", 0)
    if units != 6:
        warnings.append(f"INSUNITS={units}. Verifica el factor de unidades: el valor predeterminado es 1 unidad = 1 m.")
    return Drawing(Path(path).resolve(), lines, list(dict.fromkeys(warnings)), layers, units)


def export_hatches(analysis, destination, source=None, oda_path="", include_unreviewed=False, pattern="SOLID", scale=1.0, angle=45.0, include_curbs=True, include_street_groups=True, manual_only=False):
    """Overlay by default: safe to insert at 0,0,0 in the untouched Civil 3D file."""
    destination = Path(destination).resolve()
    if destination.suffix.lower() not in {".dxf", ".dwg"}:
        raise ValueError("La salida debe ser DXF o DWG.")
    if source and destination == Path(source).resolve():
        raise ValueError("Elige otro nombre: el archivo de origen se conserva.")
    selected = [f for f in analysis.faces if f.material not in {"SIN ASIGNAR", "EXCLUIR"}
                and (f.confirmed or include_unreviewed)]
    selected_curbs = [c for c in analysis.curbs if c.enabled and c.confirmed] if include_curbs else []
    if manual_only:
        from .curbs import manual_active
        selected_curbs = [c for c in selected_curbs if manual_active(c)]
    if selected_curbs and not manual_only and not current(analysis):
        raise ValueError("Los pavimentos han cambiado. Actualiza los bordillos y revísalos antes de exportar.")
    if not selected and not selected_curbs:
        raise ValueError("No hay recintos confirmados para exportar. Asigna o confirma los pavimentos en la vista previa.")
    doc = ezdxf.new("R2018")
    # Overlay retains original drawing units/coordinates; no rescaling of geometry.
    factors = {1.0: 6, .001: 4, .01: 5, .3048: 2, .0254: 1}
    doc.header["$INSUNITS"] = factors.get(analysis.settings.meters_per_unit, 0)
    doc.header["$MEASUREMENT"] = 1
    doc.appids.add("PAVIMENTA")
    msp = doc.modelspace()
    ring_vertices = circular_paths(analysis)
    suffixes = pavement_layer_names(analysis.settings)
    for material in suffixes:
        color = analysis.settings.pavement_color(material)
        if material in {"SIN ASIGNAR", "EXCLUIR"}:
            continue
        rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
        for prefix in ("PAV_SOMB_", "PAV_LIM_"):
            layer = doc.layers.new(prefix + suffixes[material])
            layer.rgb = rgb
    if selected:
        doc.layers.new("PAV_NODOS_TXT")
    street_hatches = {}
    for face in selected:
        suffix = suffixes[analysis.settings.face_key(face)]
        # add_hatch's color argument overrides dxfattribs["color"]. Its default
        # is ACI 7 (white/black), so BYLAYER must be passed explicitly here.
        hatch = msp.add_hatch(color=256, dxfattribs={"layer": "PAV_SOMB_" + suffix, "hatch_style": 0})
        if include_street_groups and face.street and face.shaded:
            street_hatches.setdefault(face.street, []).append(hatch)
        if pattern != "SOLID":
            hatch.set_pattern_fill(pattern, color=256, angle=angle, scale=scale)
        rings = [face.geometry.exterior, *face.geometry.interiors]
        hatch.set_xdata("PAVIMENTA", [(1000, __version__), (1070, face.id), (1000, face.material), (1040, analysis.area(face))])
        for i, ring in enumerate(rings):
            vertices = ring_vertices(ring)
            hatch.paths.add_polyline_path(vertices, is_closed=True, flags=0 if i else 1)
            msp.add_lwpolyline(vertices, format="xyb", close=True, dxfattribs={"layer": "PAV_LIM_" + suffix, "color": 256})
    for i, (name, hatches) in enumerate(street_hatches.items(), 1):
        doc.groups.new(name=f"PAV_CALLE_{i}", description=name).set_data(hatches)
    from ezdxf.enums import TextEntityAlignment
    for face in selected:
        point = face.geometry.representative_point()
        label = msp.add_text(str(face.id), dxfattribs={"layer": "PAV_NODOS_TXT", "height": 1.5 / analysis.settings.meters_per_unit})
        label.set_placement((point.x, point.y), align=TextEntityAlignment.MIDDLE_CENTER)
    for kind, color in CURB_TYPES.items():
        if any(c.kind == kind for c in selected_curbs):
            layer = doc.layers.new("BORDILLO_" + kind)
            layer.rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
    for curb in selected_curbs:
        coords = list(curb.geometry.coords)
        closed = coords[0] == coords[-1]
        entity = msp.add_lwpolyline(coords[:-1] if closed else coords, close=closed,
                                    dxfattribs={"layer": "BORDILLO_" + curb.kind, "color": 256})
        entity.set_xdata("PAVIMENTA", [(1000, __version__), (1000, "BORDILLO"),
                                      (1000, curb.kind), (1040, curb.geometry.length * analysis.settings.meters_per_unit)])
    if destination.suffix.lower() == ".dwg":
        from ezdxf.addons import odafc
        configure_oda(oda_path)
        if not odafc.is_installed():
            raise ValueError("La salida DWG requiere ODA File Converter. Puedes exportar DXF directamente.")
        # The converter's replace flag is only applied to the user's chosen output.
        with tempfile.TemporaryDirectory() as folder:
            temporary = Path(folder) / "salida.dwg"
            odafc.export_dwg(doc, temporary, version="R2018")
            os.replace(temporary, destination) if temporary.drive == destination.drive else __import__("shutil").copyfile(temporary, destination)
    else:
        # Atomic write prevents leaving half a DXF at the chosen destination.
        fd, tmp = tempfile.mkstemp(suffix=".dxf", dir=destination.parent)
        os.close(fd)
        try:
            doc.saveas(tmp)
            os.replace(tmp, destination)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return len(selected)
