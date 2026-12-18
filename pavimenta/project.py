"""Small, human-readable session files; never deserialize executable objects."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

from shapely.geometry import LineString

from .model import Settings, SourceLine, CATEGORIES, polygon_key
from .curbs import Curb, CURB_TYPES


class SavedFaces(list):
    """List-compatible face assignments plus optional curb review metadata."""
    curbs = ()
    curbs_signature = ""


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def face_key(face):
    return polygon_key(face.geometry)


def save_project(destination, source, analysis, extra_lines):
    destination, source = Path(destination).resolve(), Path(source).resolve()
    if destination == source or destination.suffix.lower() != ".json":
        raise ValueError("Guarda el proyecto con extensión .pavimenta.json y conserva el CAD de origen.")
    payload = {
        "format": "PAVIMENTA", "version": 1,
        "source": os.path.relpath(source, destination.parent),
        "source_sha256": file_hash(source), "settings": asdict(analysis.settings),
        "closures": [{"coordinates": list(l.geometry.coords), "category": l.category} for l in extra_lines],
        "faces": [{"key": face_key(f), "material": f.material, "confirmed": f.confirmed, "street":f.street, "finish":f.finish, "reason":f.reason} for f in analysis.faces],
        "curbs": [{"coordinates": list(c.geometry.coords), "kind": c.kind,
                   "confirmed": c.confirmed, "enabled": c.enabled,
                   "manual": c.manual, "reason": c.reason} for c in analysis.curbs],
        "curbs_signature": analysis.curbs_signature,
    }
    fd, temp = tempfile.mkstemp(dir=destination.parent, suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
        os.replace(temp, destination)
    finally:
        Path(temp).unlink(missing_ok=True)


def read_project(path):
    path = Path(path).resolve()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("format") != "PAVIMENTA" or payload.get("version") != 1:
        raise ValueError("El archivo no es un proyecto PAVIMENTA compatible.")
    source = (path.parent / payload["source"]).resolve()
    if not source.is_file():
        raise ValueError("No se encuentra el CAD de origen del proyecto. Colócalo de nuevo junto al proyecto, en su ubicación original.")
    if file_hash(source) != payload["source_sha256"]:
        raise ValueError("El CAD de origen ha cambiado. Ábrelo como dibujo nuevo para recalcular y revisar los recintos.")
    settings = Settings(**payload["settings"])
    settings.validate()
    # Normalise recognised V15 materials, including any old dummy thickness for sprays.
    from .materials import layer_values
    for section in settings.sections.values():
        for layer in section["layers"]:
            name, unit, t = layer_values(layer)
            layer.update(material=name, thickness_m=t)
            if "unit" in layer:
                layer["unit"] = unit
    closures = []
    for row in payload["closures"]:
        if row["category"] not in {"CIERRE", "CONTORNO"}:
            raise ValueError("Tipo de cierre de proyecto no válido.")
        closures.append(SourceLine(LineString(row["coordinates"]), row["category"], "CIERRE_MANUAL"))
    saved = SavedFaces(payload["faces"])
    saved.curbs = []
    for row in payload.get("curbs", []):
        if row["kind"] not in CURB_TYPES:
            raise ValueError("Tipo de bordillo de proyecto no válido.")
        geometry = LineString(row["coordinates"])
        if geometry.is_empty or geometry.length <= 1e-10:
            raise ValueError("Bordillo de proyecto sin longitud.")
        saved.curbs.append(Curb(geometry, row["kind"], bool(row["confirmed"]),
                                bool(row["enabled"]), bool(row["manual"]), str(row.get("reason", ""))[:500]))
    saved.curbs_signature = payload.get("curbs_signature", "")
    return source, settings, closures, saved


def restore_faces(analysis, saved):
    lookup = {row["key"]: row for row in saved}
    restored = 0
    for face in analysis.faces:
        row = lookup.get(face_key(face))
        if row and row["material"] in CATEGORIES:
            face.material, face.confirmed = row["material"], bool(row["confirmed"])
            face.street = row.get("street", "") if row.get("street") in analysis.settings.streets else ""
            face.finish = row.get("finish", "") if row.get("finish") in analysis.settings.finishes else ""
            if face.confirmed:
                face.reason = "Asignación confirmada recuperada del proyecto."
            elif isinstance(row.get("reason"),str):
                face.reason = row["reason"][:500]
            restored += 1
    if isinstance(saved, SavedFaces):
        analysis.curbs = list(saved.curbs)
        analysis.curbs_signature = saved.curbs_signature
    return restored
