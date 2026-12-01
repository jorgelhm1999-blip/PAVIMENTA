"""Synthetic exercise, deliberately not a reconstruction of the reference image."""
from pathlib import Path
import math
import ezdxf

from .model import DEFAULT_LAYERS


def create_demo(destination):
    doc = ezdxf.new("R2018")
    doc.units = 6
    for layer in DEFAULT_LAYERS:
        doc.layers.new(layer)
    msp = doc.modelspace()
    # UTM-scale coordinates test numerical and display stability.
    x0, y0 = 440000.0, 4460000.0

    def poly(points, layer):
        msp.add_lwpolyline([(x+x0, y+y0) for x, y in points], close=True, dxfattribs={"layer": layer})

    poly([(-90, -65), (90, -65), (90, 65), (-90, 65)], "CONTORNO_LIN")
    # Road union: a roundabout with three approaches; polygon boundary is ACERA.
    from shapely.geometry import Point, box
    from shapely import union_all
    road = union_all([Point(0, 0).buffer(31, quad_segs=64), box(-90, -8, 90, 8), box(-8, -65, 8, 0)])
    poly(list(road.exterior.coords)[:-1], "ACERA_LIN")
    msp.add_circle((x0, y0), 16, dxfattribs={"layer": "ACERA_LIN"})
    msp.add_circle((x0, y0), 13, dxfattribs={"layer": "ISLETA_LIN"})
    poly([(-62, -1), (-36, -1), (-34, 1)], "ISLETA_LIN")
    poly([(37, -1), (64, -1), (37, 1)], "MEDIANA_LIN")
    poly([(40, 8), (76, 8), (76, 13), (40, 13)], "APARCAM_LIN")
    poly([(-78, 13), (-40, 13), (-40, 16), (-78, 16)], "CARRIL BICI_LIN")
    # Paint and axes should be ignored even when they cross the road.
    msp.add_line((x0-85, y0), (x0-36, y0), dxfattribs={"layer": "0"})
    for x in range(-76, -70):
        msp.add_line((x0+x, y0-8), (x0+x, y0+8))
    doc.saveas(Path(destination))


def create_open_demo(destination):
    """Same drawing with an intentionally incomplete global project limit."""
    create_demo(destination)
    doc = ezdxf.readfile(destination)
    for entity in doc.modelspace().query('LWPOLYLINE[layer=="CONTORNO_LIN"]'):
        entity.closed = False
    doc.saveas(destination)
