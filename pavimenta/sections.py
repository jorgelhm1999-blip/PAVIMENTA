"""Project-specific pavement sections and theoretical quantities in metres."""
import csv
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite, fsum
from pathlib import Path

from .materials import rule, layer_values

SUBGRADES = ("E1", "E2", "E3")


def validate_section(section):
    if not isinstance(section, dict) or section.get("subgrade") not in SUBGRADES:
        raise ValueError("Selecciona el tipo de explanada compactada: E1, E2 o E3.")
    layers = section.get("layers")
    if not isinstance(layers, list) or not layers:
        raise ValueError("Introduce al menos una capa de pavimento.")
    for i, layer in enumerate(layers, 1):
        material = layer.get("material") if isinstance(layer, dict) else None
        thickness = layer.get("thickness_m") if isinstance(layer, dict) else None
        if not isinstance(material, str) or not material.strip() or len(material) > 160:
            raise ValueError(f"Capa {i}: introduce un nombre de material (hasta 160 caracteres).")
        unit, physical = rule(material, layer.get("unit", "m³"))
        if unit not in ("m²", "m³"):
            raise ValueError(f"Capa {i}: selecciona una unidad válida.")
        if not physical:
            continue
        if (isinstance(thickness, bool) or not isinstance(thickness, (int, float))
                or not isfinite(thickness) or thickness <= 0):
            raise ValueError(f"Capa {i}: introduce un espesor mayor que cero, en metros.")


def total_thickness(section):
    return fsum(layer_values(layer)[2] or 0. for layer in section["layers"])


@dataclass(frozen=True)
class SurfaceRow:
    street: str
    pavement: str
    count: int
    area: float
    subgrade: str
    thickness: float | None
    volume: float | None


@dataclass(frozen=True)
class LayerRow:
    street: str
    pavement: str
    order: int
    material: str
    thickness: float | None
    area: float
    volume: float | None

    @property
    def unit(self):
        return "m³" if self.volume is not None else "m²"

    @property
    def quantity(self):
        return self.volume if self.volume is not None else self.area


@dataclass(frozen=True)
class MaterialRow:
    scope: str
    street: str
    material: str
    unit: str
    quantity: float


@dataclass
class Measurements:
    surfaces: list[SurfaceRow]
    layers: list[LayerRow]
    materials: list[MaterialRow]
    verified: bool
    pending_count: int

    @property
    def area(self):
        return fsum(r.area for r in self.surfaces)

    @property
    def missing_area(self):
        return fsum(r.area for r in self.surfaces if r.thickness is None)

    @property
    def missing_count(self):
        return sum(r.count for r in self.surfaces if r.thickness is None)

    @property
    def volume(self):
        return fsum(r.volume for r in self.surfaces if r.volume is not None)


def measure(analysis):
    settings = analysis.settings
    by_surface = defaultdict(list)
    for face in analysis.faces:
        if face.shaded:
            by_surface[face.street, settings.face_key(face)].append(analysis.area(face))
    surfaces, layers = [], []
    for (street, key), areas in sorted(by_surface.items(),
                                      key=lambda item: (item[0][0].casefold(), settings.pavement_name(item[0][1]).casefold())):
        pavement = settings.pavement_name(key)
        area = fsum(areas)
        section = settings.sections.get(key)
        if section is None:
            surfaces.append(SurfaceRow(street, pavement, len(areas), area, "", None, None))
            continue
        thickness = total_thickness(section)
        subgrade = section["subgrade"]
        surfaces.append(SurfaceRow(street, pavement, len(areas), area, subgrade, thickness, area * thickness))
        for order, layer in enumerate(section["layers"], 1):
            name, unit, t = layer_values(layer)
            layers.append(LayerRow(street, pavement, order, name, t, area, area * t if unit == "m³" else None))
        layers.append(LayerRow(street, pavement, len(section["layers"])+1,
                               f"Explanada compactada {subgrade}", None, area, None))
    # A material can occur repeatedly across layers and sections. Combine
    # identical names (case-insensitive) only within the same measurement unit.
    totals = defaultdict(list)
    labels = {}
    for layer in layers:
        normalized = layer.material.casefold()
        labels.setdefault((normalized, layer.unit), layer.material)
        for scope, street in (("Proyecto", ""), ("Calle", layer.street)):
            totals[scope, street, normalized, layer.unit].append(layer.quantity)
    materials = [MaterialRow(scope, street, labels[name, unit], unit, fsum(quantities))
                 for (scope, street, name, unit), quantities in sorted(
                     totals.items(), key=lambda item: (item[0][0] != "Proyecto", item[0][1].casefold(), item[0][2], item[0][3]))]
    from .curbs import manual_lengths
    materials.extend(MaterialRow("Proyecto", "", f"Bordillo tipo {kind}", "m", length)
                     for kind, length in manual_lengths(analysis).items() if length > 0)
    return Measurements(surfaces, layers, materials, analysis.contour_complete,
                        sum(not f.confirmed for f in analysis.faces))


def report_paths(surface_path):
    p = Path(surface_path)
    return (p, p.with_name(p.stem + "_capas.csv"), p.with_name(p.stem + "_materiales.csv"))


def write_reports(measurements, surface_path):
    """Three Excel-friendly CSVs. Missing sections are explicit, not zero volumes."""
    paths = report_paths(surface_path)
    def number(x):
        return "" if x is None else f"{x:.4f}".replace(".", ",")
    def safe(value):
        # Excel should treat user-defined names as text, even if they start with a formula.
        return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
    def write(path, headers, rows):
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(headers)
            writer.writerows([safe(value) for value in row] for row in rows)
    m = measurements
    verified = "Sí" if m.verified else "No"
    write(paths[0], ["Calle", "Pavimento", "Recintos", "Superficie_m2", "Explanada",
                     "Espesor_total_m", "Volumen_m3", "Estado", "Contorno_global_verificado"],
          ([r.street or "Sin calle", r.pavement, r.count, number(r.area), r.subgrade,
            number(r.thickness), number(r.volume), "Sin sección" if r.thickness is None else "Definida", verified]
           for r in m.surfaces))
    write(paths[1], ["Calle", "Pavimento", "Orden_superior_a_inferior", "Material", "Espesor_m",
                     "Superficie_m2", "Volumen_m3", "Unidad", "Medición", "Contorno_global_verificado"],
          ([r.street or "Sin calle", r.pavement, r.order, r.material, number(r.thickness), number(r.area),
            number(r.volume), r.unit, number(r.quantity), verified] for r in m.layers))
    write(paths[2], ["Ámbito", "Calle", "Material", "Unidad", "Medición",
                     "Superficie_sin_sección_m2", "Contorno_global_verificado"],
          ([r.scope, r.street or ("Sin calle" if r.scope == "Calle" else ""), r.material,
            r.unit, number(r.quantity),
            number(m.missing_area if r.scope == "Proyecto" else
                   fsum(s.area for s in m.surfaces if s.street == r.street and s.thickness is None)), verified]
           for r in m.materials))
    return paths
