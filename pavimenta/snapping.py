"""One indexed target resolver shared by hover highlighting and click capture."""
from shapely import STRtree
from shapely.geometry import Point, box
from shapely.ops import nearest_points


class SnapIndex:
    def __init__(self, lines=()):
        self.lines = [l.geometry for l in lines]
        self.ends = [Point(p) for line in self.lines for p in (line.coords[0], line.coords[-1])]
        self.line_tree, self.end_tree = STRtree(self.lines), STRtree(self.ends)

    def target(self, x, y, reach):
        point = Point(x, y)
        region = box(x-reach, y-reach, x+reach, y+reach)
        for geometries, tree, kind in ((self.ends, self.end_tree, "Extremo"),
                                       (self.lines, self.line_tree, "Sobre línea")):
            candidates = [int(i) for i in tree.query(region) if geometries[int(i)].distance(point) <= reach]
            if candidates:
                geometry = min((geometries[i] for i in candidates), key=point.distance)
                target = geometry if kind == "Extremo" else nearest_points(point, geometry)[1]
                return target.coords[0], kind
        return (x, y), None
