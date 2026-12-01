"""Planar subdivision. No inference depends on entity orientation or Z order."""
from collections import defaultdict, deque
from dataclasses import replace
from math import floor

from shapely import STRtree, union_all, polygonize_full, get_parts
from shapely.geometry import Point, LineString, Polygon
from shapely.ops import nearest_points

from .model import SourceLine, Face, Analysis


def line_parts(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type in {"LineString", "LinearRing"}:
        return [LineString(geometry)]
    if hasattr(geometry, "geoms"):
        return [p for g in geometry.geoms for p in line_parts(g)]
    return []


def polygon_parts(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    if hasattr(geometry, "geoms"):
        return [p for g in geometry.geoms for p in polygon_parts(g)]
    return []


def repair_endpoints(lines, tolerance):
    """Cluster endpoints, then project dangling endpoints onto nearby segments.

    Moves only endpoints, never buffers an entire pavement or closes a large gap.
    The original drawing is never modified. The display shows repaired linework.
    """
    if tolerance <= 0 or not lines:
        return lines, 0, 0.0
    endpoints, refs = [], []
    for i, line in enumerate(lines):
        coords = list(line.geometry.coords)
        if not line.geometry.is_ring:
            for end in (0, -1):
                endpoints.append(coords[end][:2])
                refs.append((i, end))
    parent = list(range(len(endpoints)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cells = defaultdict(list)
    for i, (x, y) in enumerate(endpoints):
        cell = floor(x / tolerance), floor(y / tolerance)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in cells[(cell[0] + dx, cell[1] + dy)]:
                    a, b = endpoints[j]
                    if (x-a)**2 + (y-b)**2 <= tolerance**2:
                        parent[root(i)] = root(j)
        cells[cell].append(i)
    groups = defaultdict(list)
    for i in range(len(endpoints)):
        groups[root(i)].append(i)
    coords = [list(line.geometry.coords) for line in lines]
    clustered = set()
    for group in groups.values():
        if len(group) < 2:
            continue
        center = tuple(sum(endpoints[i][d] for i in group)/len(group) for d in (0, 1))
        # A chain of close endpoints must not move any one beyond the tolerance.
        if any(Point(endpoints[i]).distance(Point(center)) > tolerance for i in group):
            continue
        for i in group:
            row, end = refs[i]
            coords[row][end] = center
            clustered.add(i)
    geometries = [LineString(c) for c in coords]
    tree = STRtree(geometries)
    for i, (row, end) in enumerate(refs):
        if i in clustered:
            continue
        p = Point(coords[row][end])
        candidates = [int(j) for j in tree.query(p.buffer(tolerance)) if int(j) != row]
        if candidates:
            j = min(candidates, key=lambda j: p.distance(geometries[j]))
            if p.distance(geometries[j]) <= tolerance:
                target = nearest_points(p, geometries[j])[1]
                coords[row][end] = target.coords[0]
    result, moved, largest = [], 0, 0.0
    for i, line in enumerate(lines):
        geom = LineString(coords[i])
        if geom.length <= 1e-10:
            continue
        for end in (0, -1):
            distance = Point(line.geometry.coords[end]).distance(Point(coords[i][end]))
            if distance > 1e-10:
                moved += 1
                largest = max(largest, distance)
        result.append(replace(line, geometry=geom))
    return result, moved, largest


def _noded(lines, grid):
    return union_all([line.geometry for line in lines], grid_size=grid)


def analyze(drawing, settings, extra_lines=()):
    settings.validate()
    lines, moved, max_move = repair_endpoints(drawing.lines + list(extra_lines), settings.tolerance)
    warnings = list(drawing.warnings)
    grid = max(1e-8, min(settings.curve_error, settings.tolerance or settings.curve_error) / 1000)
    contour = [line for line in lines if line.category == "CONTORNO"]
    if not contour:
        raise ValueError("No se ha encontrado CONTORNO_LIN. Añade un contorno cerrado en el CAD y vuelve a abrirlo.")
    cp, cc, cd, ci = polygonize_full(line_parts(_noded(contour, grid)))
    if cc.length + cd.length + ci.length > grid * 10:
        raise ValueError("CONTORNO_LIN tiene tramos abiertos o inválidos. Ciérralo en CAD o añade cierres de CONTORNO en la vista previa y vuelve a analizar.")
    contour_faces = list(get_parts(cp))
    if not contour_faces:
        raise ValueError("CONTORNO_LIN no encierra ninguna superficie. Revisa cierres y unidades.")
    # Exterior shells produce odd/even nesting: nested contour loops are exclusions.
    shells = [Polygon(p.exterior) for p in contour_faces]
    domain = union_all([p for p in contour_faces if sum(s.covers(p.representative_point()) for s in shells) % 2])
    noded = union_all([_noded(lines, grid), domain.boundary], grid_size=grid)
    noded = noded.intersection(domain)
    polys, cuts, dangles, invalid = polygonize_full(line_parts(noded))
    threshold = settings.min_area / settings.meters_per_unit**2
    all_faces = [p for p in get_parts(polys) if domain.covers(p.representative_point())]
    # Retain tiny faces to make omissions explicit; they remain unassigned.
    all_faces.sort(key=lambda p: (-p.area, p.centroid.x, p.centroid.y))
    faces = [Face(i+1, p) for i, p in enumerate(all_faces)]
    if not faces:
        raise ValueError("No se han podido formar recintos dentro del contorno.")
    if moved:
        warnings.append(f"Ajustados {moved} extremos en la copia de cálculo; desplazamiento máximo {max_move * settings.meters_per_unit:.4f} m.")
    issues = line_parts(union_all([cuts, dangles, invalid]))
    if issues:
        warnings.append(f"{len(issues)} tramos abiertos o sin recinto (rojo). Pueden permitir que dos pavimentos se unan.")
    tiny = sum(f.geometry.area < threshold for f in faces)
    if tiny:
        warnings.append(f"{tiny} recintos inferiores al área mínima: se conservan sin propuesta para su revisión.")

    # STRtree avoids comparing every pair of faces in a large urbanization.
    tree = STRtree([f.geometry for f in faces])
    edge_lines = [l for l in lines if l.category not in {"CONTORNO", "CIERRE"}]
    edge_tree = STRtree([l.geometry for l in edge_lines])
    adjacency = defaultdict(list)
    match_eps = max(grid * 4, 1e-7)
    for i, face in enumerate(faces):
        for j in tree.query(face.geometry):
            j = int(j)
            if j <= i:
                continue
            shared = face.geometry.boundary.intersection(faces[j].geometry.boundary)
            if shared.length <= match_eps:
                continue
            lengths = defaultdict(float)
            for k in edge_tree.query(shared.buffer(match_eps)):
                source = edge_lines[int(k)]
                length = shared.intersection(source.geometry.buffer(match_eps)).length
                if length > match_eps:
                    lengths[source.category] += length
            # A user closure divides faces but supplies no material information.
            labels = tuple(sorted(k for k, v in lengths.items() if v > shared.length * .05))
            adjacency[i].append((j, labels))
            adjacency[j].append((i, labels))

    analysis = Analysis(faces, domain, lines, issues, warnings, dict(adjacency), settings)
    propose(analysis)
    warnings.append("Las propuestas son orientativas. Revisa y confirma los recintos antes de exportar; una capa no define por sí sola el lado del pavimento.")
    return analysis


def propose(analysis, road_face=None):
    """Propagate crossing labels away from a tentative or manually chosen road.

    Equal-distance contradictory routes remain unassigned. No proposal is confirmed.
    Previously confirmed faces are preserved and act as additional seeds.
    """
    faces = analysis.faces
    threshold = analysis.settings.min_area / analysis.settings.meters_per_unit**2
    for f in faces:
        if not f.confirmed:
            f.material, f.reason = "SIN ASIGNAR", "No hay una propuesta inequívoca. Asigna un pavimento con un clic."
    seeds = [(i, f.material) for i, f in enumerate(faces) if f.confirmed and f.material not in {"SIN ASIGNAR", "EXCLUIR"}]
    if road_face is not None:
        seeds.append((road_face, "CALZADA"))
    elif not seeds:
        candidates = [i for i, f in enumerate(faces) if f.geometry.area >= threshold and
                      any("ACERA" in labels for _, labels in analysis.adjacency.get(i, []))]
        if candidates:
            # A road connects multiple ACERA-bounded regions (sidewalks, central
            # ring, corners). Choosing the largest face alone often picks the
            # exterior sidewalk of a roundabout.
            seed = max(candidates, key=lambda i: (
                sum(labels == ("ACERA",) for _, labels in analysis.adjacency.get(i, [])),
                faces[i].geometry.area,
            ))
            seeds.append((seed, "CALZADA"))
    queue, depth, options = deque(), {}, defaultdict(set)
    for i, material in seeds:
        depth[i] = 0
        options[i].add(material)
        queue.append((i, material, 0))
    while queue:
        i, material, d = queue.popleft()
        for j, labels in analysis.adjacency.get(i, []):
            if faces[j].confirmed or faces[j].geometry.area < threshold:
                continue
            if len(labels) != 1:
                continue
            label = labels[0]
            # Two boundaries of the same kind do not reveal what follows them.
            if material == label:
                continue
            if j in depth and depth[j] < d + 1:
                continue
            if j not in depth or depth[j] > d + 1:
                depth[j], options[j] = d + 1, set()
            if label not in options[j]:
                options[j].add(label)
                queue.append((j, label, d + 1))
    for i, values in options.items():
        if faces[i].confirmed or len(values) != 1:
            continue
        faces[i].material = next(iter(values))
        faces[i].reason = ("Propuesta de calzada por superficie y vecindad; revisa su ubicación." if depth[i] == 0 else
                           "Propuesta al atravesar un borde de esa capa desde un recinto interior. Revisar.")
    # Closed, single-material inner regions can be identified without a road seed.
    tagged = defaultdict(list)
    for line in analysis.lines:
        if line.category not in {"CONTORNO", "CIERRE", "ACERA"}:
            tagged[line.category].append(line.geometry)
    eps = max(analysis.settings.curve_error / 1000, 1e-7)
    merged = {k: union_all(v).buffer(eps) for k, v in tagged.items()}
    for face in faces:
        if face.confirmed or face.geometry.area < threshold:
            continue
        # Only the exterior shell is relevant: the face may itself have holes.
        boundary = LineString(face.geometry.exterior.coords)
        candidates = [k for k, g in merged.items() if boundary.intersection(g).length >= .98 * boundary.length]
        if len(candidates) == 1:
            face.material = candidates[0]
            face.reason = "Recinto cerrado delimitado por una única capa de pavimento. Revisar."
