"""Reviewable curb proposals from noded surface boundaries, never whole layers."""
from dataclasses import dataclass
import hashlib
import math

from shapely import STRtree, normalize, union_all, line_merge
from shapely.geometry import LineString
from shapely.ops import substring

from .geometry import line_parts

CURB_TYPES = {
    "II": "#f6cf65", "III": "#ff9866", "IV": "#6ed4ff",
    "VI": "#e68fff", "IX-A": "#f1a8b7", "IX-B": "#b3a5ff", "IX-C": "#8ae0bd",
}


@dataclass
class Curb:
    geometry: LineString
    kind: str
    confirmed: bool = False
    enabled: bool = True
    manual: bool = False
    reason: str = ""


def geometry_key(geometry):
    return hashlib.sha256(normalize(geometry).wkb).hexdigest()


def surface_signature(analysis):
    rows = sorted((geometry_key(f.geometry), f.material) for f in analysis.faces)
    rows += [(geometry_key(l.geometry), l.category) for l in analysis.lines]
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def current(analysis):
    return not analysis.curbs or analysis.curbs_signature == surface_signature(analysis)


def generate(analysis):
    """Split at junctions, deduplicate shared edges and retain explicit edits.

    CONTORNO contributes a type IV only along an ACERA boundary. Interior
    parcel divisions with no sidewalk contact produce no curb proposal.
    """
    faces = analysis.faces
    boundaries = [f.geometry.boundary for f in faces]
    tree = STRtree(boundaries)
    contours = [l.geometry for l in analysis.lines if l.category == "CONTORNO"]
    contour_tree = STRtree(contours)
    eps = max(1e-7, min(analysis.settings.curve_error,
                        analysis.settings.tolerance or analysis.settings.curve_error) / 1000 * 8)
    # Include source linework to split a boundary at parcel junctions as well.
    grid = eps / 8
    network = line_merge(union_all(boundaries + [l.geometry for l in analysis.lines], grid_size=grid))
    previous = {geometry_key(c.geometry): c for c in analysis.curbs if c.manual}
    generated = {}
    def classify(geometry):
        midpoint = geometry.interpolate(.5, normalized=True)
        adjacent = [faces[int(i)] for i in tree.query(midpoint.buffer(eps))
                    if boundaries[int(i)].distance(midpoint) <= eps]
        materials = {f.material for f in adjacent}
        kind, reason = None, ""
        # A circular central island is the roundabout candidate. Other island
        # forms and special curb types remain available for manual assignment.
        if any(f.material == "ISLETA" and not f.geometry.interiors and
               4 * math.pi * f.geometry.area / max(f.geometry.length**2, 1e-20) > .93
               for f in adjacent):
            kind, reason = "VI", "Perímetro de isleta circular: revisar como glorieta."
        elif {"CARRIL BICI", "ACERA"} <= materials:
            kind, reason = "VI", "Encuentro carril bici–acera."
        elif {"MEDIANA", "CALZADA"} <= materials:
            kind, reason = "III", "Encuentro mediana–calzada."
        elif {"ACERA", "CALZADA"} <= materials or {"ACERA", "APARCAMIENTO"} <= materials:
            kind, reason = "III", "Encuentro acera–calzada o acera–aparcamiento."
        elif {"CALZADA", "APARCAMIENTO"} <= materials:
            kind, reason = "IV", "Encuentro calzada–aparcamiento."
        elif "ACERA" in materials and any(contours[int(i)].distance(midpoint) <= eps
                                                   for i in contour_tree.query(midpoint.buffer(eps))):
            kind, reason = "IV", "CONTORNO en contacto con acera: propuesta de trasdós."
        return kind, reason

    def append(coords, kind, reason):
        if kind and len(coords) >= 2:
            geometry = LineString(coords)
            if geometry.length > eps:
                key = geometry_key(geometry)
                generated[key] = previous.get(key, Curb(geometry, kind, reason=reason))

    for chain in line_parts(network):
        coords = list(chain.coords)
        run, last_kind, last_reason = [], None, ""
        for start, end in zip(coords, coords[1:]):
            segment = LineString([start, end])
            if segment.length <= 1e-10:
                continue
            kind, reason = classify(segment)
            if kind != last_kind:
                append(run, last_kind, last_reason)
                run = [start]
            elif not run:
                run = [start]
            run.append(end)
            last_kind, last_reason = kind, reason
        append(run, last_kind, last_reason)
    # Manual splits/suppression must survive regeneration without bringing the
    # unsplit automatic parent back. Manual geometry wins on overlapping edges.
    if previous:
        manual_union = union_all([c.geometry for c in previous.values()])
        for key, curb in list(generated.items()):
            if key in previous:
                continue
            remainder = curb.geometry.difference(manual_union)
            del generated[key]
            for part in line_parts(remainder):
                if part.length > eps:
                    generated[geometry_key(part)] = Curb(part, curb.kind, reason=curb.reason)
        generated.update(previous)
    analysis.curbs = sorted(generated.values(), key=lambda c: (c.kind, c.geometry.bounds))
    analysis.curbs_signature = surface_signature(analysis)
    return analysis.curbs


def split(curb, point):
    distance = curb.geometry.project(point)
    if min(distance, curb.geometry.length-distance) <= 1e-8:
        raise ValueError("Elige un punto interior del tramo para dividirlo.")
    return [Curb(substring(curb.geometry, a, b), curb.kind, curb.confirmed,
                 curb.enabled, True, curb.reason)
            for a, b in ((0, distance), (distance, curb.geometry.length))]
