from dataclasses import dataclass, field
from hashlib import sha256
from shapely import normalize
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
DEFAULT_LAYERS["APARCAM_LIN"] = DEFAULT_LAYERS.pop("APARCAMIENTO_LIN")
DEFAULT_LAYERS["CONTORNO_LIN"] = "CONTORNO"
DEFAULT_LAYERS["CIERRE_LIN"] = "CIERRE"


def normalize_layer(name):
    # XREF|CAPA and nested XREF|XREF|CAPA are common in project drawings.
    normalized = " ".join(name.rsplit("|", 1)[-1].strip().upper().split())
    # Keep projects made with V1/V2 compatible with the corrected layer name.
    return {"APARCAMIENTO_LIN": "APARCAM_LIN"}.get(normalized, normalized)


@dataclass
class Settings:
    tolerance: float = 0.02
    curve_error: float = 0.01
    min_area: float = 0.01
    meters_per_unit: float = 1.0
    layer_map: dict = field(default_factory=lambda: dict(DEFAULT_LAYERS))
    pavement_names: dict = field(default_factory=dict)

    exact_layers: bool = False

    finishes: dict = field(default_factory=dict)  # id -> [display name, base role]

    streets: list = field(default_factory=list)
    local_faces: bool = False
    recovered_faces: list = field(default_factory=list)  # keys of explicitly recovered closed polygons
    sections: dict = field(default_factory=dict)  # pavement key -> layers and compacted subgrade

    def pavement_keys(self):
        return [k for k in CATEGORIES if k not in {"SIN ASIGNAR", "EXCLUIR"}] + list(self.finishes)

    def pavement_color(self, key):
        if key in self.finishes:
            colors = ("#4ebbdc", "#e593c3", "#f0d760", "#48b6a1", "#bd88ef", "#eb985c",
                      "#8aafe8", "#c5e488", "#dc7891", "#80d9cc", "#a695d0", "#b9a17c")
            return colors[list(self.finishes).index(key) % len(colors)]
        return CATEGORIES[key][1]

    def face_key(self, face):
        entry = self.finishes.get(face.finish)
        return face.finish if entry and entry[1] == face.material else face.material

    def layer_key(self, name):
        return name.upper() if self.exact_layers else normalize_layer(name)

    def __post_init__(self):
        self.layer_map = {self.layer_key(k): v for k, v in self.layer_map.items()}

    def validate(self):
        if self.tolerance < 0 or self.curve_error <= 0 or self.min_area < 0:
            raise ValueError("Las tolerancias y el área mínima deben ser positivas (cierre admite 0).")
        if self.meters_per_unit <= 0:
            raise ValueError("El factor de unidades debe ser mayor que cero.")
        names = []
        for key in CATEGORIES:
            name = self.pavement_names.get(key, CATEGORIES[key][0])
            if not isinstance(name, str) or not name.strip() or len(name) > 100:
                raise ValueError("Los nombres de pavimento deben tener entre 1 y 100 caracteres.")
            names.append(name.strip().casefold())
        for key, (name, role) in self.finishes.items():
            if key in CATEGORIES or role not in CATEGORIES or role in {"SIN ASIGNAR", "EXCLUIR"} or not name.strip() or len(name)>100:
                raise ValueError("Nombre o función de pavimento no válido.")
            names.append(name.strip().casefold())
        if len(set(names)) != len(names):
            raise ValueError("Cada pavimento debe tener un nombre distinto.")

        from .sections import validate_section
        if not isinstance(self.sections, dict):
            raise ValueError("Catálogo de secciones no válido.")
        for key, section in self.sections.items():
            if key not in self.pavement_keys():
                raise ValueError("Una sección tiene un tipo de pavimento desconocido.")
            validate_section(section)

    def pavement_name(self, category):
        if category in self.finishes:
            return self.finishes[category][0]
        return self.pavement_names.get(category, CATEGORIES[category][0]).strip()


def polygon_key(geometry):
    return sha256(normalize(geometry).wkb).hexdigest()


@dataclass
class SourceLine:
    geometry: LineString
    category: str
    layer: str = ""
    handle: str = ""
    arcs: tuple = ()  # original circular chords and WCS centres


@dataclass
class Face:
    id: int
    geometry: Polygon
    material: str = "SIN ASIGNAR"
    confirmed: bool = False
    reason: str = "Recinto pendiente de asignación."
    finish: str = ""
    street: str = ""

    @property
    def shaded(self):
        return self.confirmed and self.material not in {"SIN ASIGNAR", "EXCLUIR"}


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
    contour_complete: bool = True
    issue_points: list = field(default_factory=list)
    curbs: list = field(default_factory=list)
    curbs_signature: str = ""

    def area(self, face):
        return face.geometry.area * self.settings.meters_per_unit ** 2
