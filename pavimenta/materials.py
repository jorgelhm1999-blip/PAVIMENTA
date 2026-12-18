"""Common material names, measurement units and thickness rules."""
import re
import unicodedata

# Name -> (pay unit, has physical thickness)
CATALOG = {
    "AC22 BIN 50/70 S": ("m²", True),
    "AC22 BIN 50/70 G": ("m²", True),
    "AC16 SURF B 50/70 D": ("m²", True),
    "Base de hormigón HM-20": ("m³", True),
    "Subbase de zahorra artificial compactada al 98%": ("m³", True),
    "Riego de imprimación ECI": ("m²", False),
    "Riego de adherencia ECR-1": ("m²", False),
    "Slurry rojo óxido férrico": ("m²", False),
    "Hormigón impreso ocre": ("m³", True),
    "Hormigón poroso": ("m³", True),
    "Zahorra artificial": ("m³", True),
    "Losa de hormigón 60x40": ("m²", True),
    "Adoquín hormigón color albero 10x20": ("m²", True),
    "Adoquín hormigón color crema 10x20": ("m²", True),
    "Adoquín hormigón color rojo 10x20": ("m²", True),
}


def token(name):
    value = unicodedata.normalize("NFKD", name.casefold().replace("×", "x"))
    return re.sub(r"[\s-]+", "", "".join(c for c in value if not unicodedata.combining(c)))


_NAMES = {token(name): name for name in CATALOG}


def canonical(name):
    return _NAMES.get(token(name), name.strip())


def rule(name, custom_unit="m³"):
    return CATALOG.get(canonical(name), (custom_unit, True))


def layer_values(layer):
    name = canonical(layer["material"])
    unit, physical = rule(name, layer.get("unit", "m³"))
    return name, unit, layer.get("thickness_m") if physical else None
