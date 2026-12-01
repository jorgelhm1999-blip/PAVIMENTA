"""Small, human-readable session files; never deserialize executable objects."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

from shapely import normalize
from shapely.geometry import LineString

from .model import Settings, SourceLine, CATEGORIES


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def face_key(face):
    return hashlib.sha256(normalize(face.geometry).wkb).hexdigest()


def save_project(destination, source, analysis, extra_lines):
    destination, source = Path(destination).resolve(), Path(source).resolve()
    if destination == source or destination.suffix.lower() != ".json":
        raise ValueError("Guarda el proyecto con extensión .pavimenta.json y conserva el CAD de origen.")
    payload = {
        "format": "PAVIMENTA", "version": 1,
        "source": os.path.relpath(source, destination.parent),
        "source_sha256": file_hash(source), "settings": asdict(analysis.settings),
        "closures": [{"coordinates": list(l.geometry.coords), "category": l.category} for l in extra_lines],
        "faces": [{"key": face_key(f), "material": f.material, "confirmed": f.confirmed, "reason":f.reason} for f in analysis.faces],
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
    closures = []
    for row in payload["closures"]:
        if row["category"] not in {"CIERRE", "CONTORNO"}:
            raise ValueError("Tipo de cierre de proyecto no válido.")
        closures.append(SourceLine(LineString(row["coordinates"]), row["category"], "CIERRE_MANUAL"))
    return source, settings, closures, payload["faces"]


def restore_faces(analysis, saved):
    lookup = {row["key"]: row for row in saved}
    restored = 0
    for face in analysis.faces:
        row = lookup.get(face_key(face))
        if row and row["material"] in CATEGORIES:
            face.material, face.confirmed = row["material"], bool(row["confirmed"])
            if face.confirmed:
                face.reason = "Asignación confirmada recuperada del proyecto."
            elif isinstance(row.get("reason"),str):
                face.reason = row["reason"][:500]
            restored += 1
    return restored
