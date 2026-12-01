from dataclasses import dataclass, field
from pathlib import Path
from shapely.geometry import LineString, Polygon

CATEGORIES = {
    "CALZADA": ("Calzada", "#596a7b"),
    "ACERA": ("Acera", "#e6bb7c"),
    "ISLETA": ("Isleta", "#8abf7a"),
    "MEDIANA": ("Mediana", "#b0ce7d"),
    "APARCAMIENTO": ("Aparcamiento", "#a69bdb"),
    "CARRIL BICI": ("Carril bici", "#e47e75"),
    "SIN ASIGNAR": ("Sin asignar", "#e7eaf0"),
    "EXCLUIR": ("Excluir", "#263447"),
}
DEFAULT_LAYERS = {k + "_LIN": k for k in CATEGORIES
                  if k not in {"CALZADA", "SIN ASIGNAR", "EXCLUIR"}}
DEFAULT_LAYERS["CONTORNO_LIN"] = "CONTORNO"
DEFAULT_LAYERS["CIERRE_LIN"] = "CIERRE"


def normalize_layer(name):
    # XREF|CAPA and nested XREF|XREF|CAPA are common in project drawings.
    return " ".join(name.rsplit("|", 1)[-1].strip().upper().split())


@dataclass
class Settings:
    tolerance: float = 0.02
    curve_error: float = 0.01
    min_area: float = 0.01
    meters_per_unit: float = 1.0
    layer_map: dict = field(default_factory=lambda: dict(DEFAULT_LAYERS))

    def validate(self):
        if self.tolerance < 0 or self.curve_error <= 0 or self.min_area < 0:
            raise ValueError("Las tolerancias y el área mínima deben ser positivas (cierre admite 0).")
        if self.meters_per_unit <= 0:
            raise ValueError("El factor de unidades debe ser mayor que cero.")


@dataclass
class SourceLine:
    geometry: LineString
    category: str
    layer: str = ""
    handle: str = ""


@dataclass
class Face:
    id: int
    geometry: Polygon
    material: str = "SIN ASIGNAR"
    confirmed: bool = False
    reason: str = "Recinto pendiente de asignación."


@dataclass
class Drawing:
    path: Path
    lines: list[SourceLine]
    warnings: list[str]
    layers: list[str]
    units: int = 0


@dataclass
class Analysis:
    faces: list[Face]
    domain: object
    lines: list[SourceLine]
    issues: list[LineString]
    warnings: list[str]
    adjacency: dict
    settings: Settings

    def area(self, face):
        return face.geometry.area * self.settings.meters_per_unit ** 2
