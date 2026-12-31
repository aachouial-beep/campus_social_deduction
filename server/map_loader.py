"""Headless Tiled (.tmx) map loader for the Campus Fest authoritative server.

Parses multi-zone Tiled XML maps without any pygame or networking dependencies.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_ZONES_DIR: Path = (
    Path(__file__).resolve().parent.parent / "assets" / "maps" / "zones"
)


@dataclass(frozen=True, slots=True)
class Rect:
    """Axis-aligned bounding box in world pixel coordinates."""

    x: float
    y: float
    width: float
    height: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def top(self) -> float:
        return self.y

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.width * 0.5, self.y + self.height * 0.5)

    def intersects(self, other: Rect) -> bool:
        """Return True if this rectangle overlaps with ``other`` (strictly)."""
        return (
            self.left < other.right
            and self.right > other.left
            and self.top < other.bottom
            and self.bottom > other.top
        )

    def contains_point(self, px: float, py: float) -> bool:
        """Return True if point ``(px, py)`` lies inside or on the boundary."""
        return self.left <= px <= self.right and self.top <= py <= self.bottom


@dataclass(frozen=True, slots=True)
class Polygon:
    """Closed polygon in absolute world pixel coordinates."""

    points: tuple[tuple[float, float], ...]
    name: str = ""

    @property
    def bounding_box(self) -> Rect:
        """Compute the axis-aligned bounding box enclosing all vertices."""
        if not self.points:
            return Rect(0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        min_x = min(xs)
        min_y = min(ys)
        return Rect(
            x=min_x,
            y=min_y,
            width=max(xs) - min_x,
            height=max(ys) - min_y,
        )


@dataclass(frozen=True, slots=True)
class TaskZone:
    """Interactive task area parsed from the optional ``tasks`` objectgroup."""

    task_id: str
    task_type: str
    rect: Rect
    name: str = ""


@dataclass(frozen=True, slots=True)
class OcclusionShape:
    """Visual foreground occlusion piece for 2.5D Y-sorting (never blocks movement)."""

    shape_type: str  # "rect" or "polygon"
    rect: Rect
    base_y: float
    points: tuple[tuple[float, float], ...] = ()
    name: str = ""


@dataclass(frozen=True, slots=True)
class SpawnPoint:
    """Named player spawn position in world pixel coordinates."""

    name: str
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class Portal:
    """Zone transition trigger area linking to a target zone and spawn."""

    rect: Rect
    target_zone: str
    target_spawn: str
    name: str = ""


@dataclass(slots=True)
class ZoneData:
    """All parsed geometry and metadata for a single map zone."""

    zone_id: str
    width: float
    height: float
    tile_width: int
    tile_height: int
    collision_rects: list[Rect] = field(default_factory=list)
    collision_polygons: list[Polygon] = field(default_factory=list)
    spawns: dict[str, SpawnPoint] = field(default_factory=dict)
    portals: list[Portal] = field(default_factory=list)
    tasks: list[TaskZone] = field(default_factory=list)
    occlusions: list[OcclusionShape] = field(default_factory=list)


def _read_properties(obj_elem: ET.Element) -> dict[str, str]:
    """Extract Tiled ``<properties><property name=... value=.../></properties>``."""
    props: dict[str, str] = {}
    props_elem = obj_elem.find("properties")
    if props_elem is None:
        return props
    for prop in props_elem.findall("property"):
        name = prop.attrib.get("name")
        if name is not None:
            props[name] = prop.attrib.get("value", prop.text or "")
    return props


def _parse_points(points_str: str, offset_x: float, offset_y: float) -> tuple[tuple[float, float], ...]:
    """Convert Tiled relative ``x1,y1 x2,y2 ...`` string to absolute world coords."""
    vertices: list[tuple[float, float]] = []
    for pair in points_str.strip().split():
        x_str, y_str = pair.split(",")
        vertices.append((offset_x + float(x_str), offset_y + float(y_str)))
    return tuple(vertices)


def _ellipse_to_polygon(
    x: float, y: float, width: float, height: float, segments: int = 16, name: str = ""
) -> Polygon:
    """Approximate a Tiled ``<ellipse/>`` object as a closed convex polygon."""
    rx = width * 0.5
    ry = height * 0.5
    cx = x + rx
    cy = y + ry
    pts = tuple(
        (
            cx + rx * math.cos(2.0 * math.pi * i / segments),
            cy + ry * math.sin(2.0 * math.pi * i / segments),
        )
        for i in range(segments)
    )
    return Polygon(points=pts, name=name)


def parse_tmx_zone(tmx_path: Path | str) -> ZoneData:
    """Parse a single Tiled ``.tmx`` file into a :class:`ZoneData` instance."""
    path = Path(tmx_path)
    zone_id = path.stem
    tree = ET.parse(path)
    root = tree.getroot()

    tiles_w = int(root.attrib["width"])
    tiles_h = int(root.attrib["height"])
    tile_w = int(root.attrib["tilewidth"])
    tile_h = int(root.attrib["tileheight"])

    zone = ZoneData(
        zone_id=zone_id,
        width=float(tiles_w * tile_w),
        height=float(tiles_h * tile_h),
        tile_width=tile_w,
        tile_height=tile_h,
    )

    for obj_group in root.findall("objectgroup"):
        group_name = obj_group.attrib.get("name", "")
        layer_ox = float(obj_group.attrib.get("offsetx", "0"))
        layer_oy = float(obj_group.attrib.get("offsety", "0"))

        if group_name == "collisions":
            _parse_collisions_group(obj_group, layer_ox, layer_oy, zone)
        elif group_name == "spawns":
            _parse_spawns_group(obj_group, layer_ox, layer_oy, zone)
        elif group_name == "portals":
            _parse_portals_group(obj_group, layer_ox, layer_oy, zone)
        elif group_name == "tasks":
            _parse_tasks_group(obj_group, layer_ox, layer_oy, zone)
        elif group_name == "occlusion":
            _parse_occlusion_group(obj_group, layer_ox, layer_oy, zone)

    return zone


def _parse_collisions_group(
    obj_group: ET.Element, layer_ox: float, layer_oy: float, zone: ZoneData
) -> None:
    for obj in obj_group.findall("object"):
        ox = float(obj.attrib.get("x", "0")) + layer_ox
        oy = float(obj.attrib.get("y", "0")) + layer_oy
        name = obj.attrib.get("name", "")

        polygon_elem = obj.find("polygon")
        if polygon_elem is not None:
            pts_str = polygon_elem.attrib.get("points", "")
            pts = _parse_points(pts_str, ox, oy)
            if len(pts) >= 3:
                zone.collision_polygons.append(Polygon(points=pts, name=name))
            continue

        ellipse_elem = obj.find("ellipse")
        if ellipse_elem is not None:
            w = float(obj.attrib.get("width", "0"))
            h = float(obj.attrib.get("height", "0"))
            if w > 0 and h > 0:
                zone.collision_polygons.append(_ellipse_to_polygon(ox, oy, w, h, name=name))
            continue

        # Skip non-closed polylines or point markers in collision layers.
        if obj.find("polyline") is not None or obj.find("point") is not None:
            continue

        w = float(obj.attrib.get("width", "0"))
        h = float(obj.attrib.get("height", "0"))
        if w > 0 and h > 0:
            zone.collision_rects.append(Rect(x=ox, y=oy, width=w, height=h))


def _parse_spawns_group(
    obj_group: ET.Element, layer_ox: float, layer_oy: float, zone: ZoneData
) -> None:
    for obj in obj_group.findall("object"):
        name = obj.attrib.get("name", "").strip()
        if not name:
            continue
        x = float(obj.attrib.get("x", "0")) + layer_ox
        y = float(obj.attrib.get("y", "0")) + layer_oy
        # Keep the first spawn if a layer was duplicated with an off-map offset.
        if name not in zone.spawns:
            zone.spawns[name] = SpawnPoint(name=name, x=x, y=y)


def _rotate_points(
    points: tuple[tuple[float, float], ...],
    origin_x: float,
    origin_y: float,
    angle_deg: float,
) -> tuple[tuple[float, float], ...]:
    """Rotate world-space ``points`` around ``(origin_x, origin_y)`` by ``angle_deg``."""
    if abs(angle_deg) <= 1e-6:
        return points
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    rotated: list[tuple[float, float]] = []
    for px, py in points:
        dx = px - origin_x
        dy = py - origin_y
        rotated.append(
            (origin_x + dx * cos_a - dy * sin_a, origin_y + dx * sin_a + dy * cos_a)
        )
    return tuple(rotated)


def _parse_portals_group(
    obj_group: ET.Element, layer_ox: float, layer_oy: float, zone: ZoneData
) -> None:
    for obj in obj_group.findall("object"):
        props = _read_properties(obj)
        target_zone = props.get("target_zone", "").strip()
        target_spawn = props.get("target_spawn", "").strip()
        if not target_zone or not target_spawn:
            continue
        x = float(obj.attrib.get("x", "0")) + layer_ox
        y = float(obj.attrib.get("y", "0")) + layer_oy
        w = float(obj.attrib.get("width", "0"))
        h = float(obj.attrib.get("height", "0"))
        name = obj.attrib.get("name", "")
        rotation = float(obj.attrib.get("rotation", "0"))

        polygon_elem = obj.find("polygon")
        if (w <= 0 or h <= 0) and polygon_elem is not None:
            pts = _parse_points(polygon_elem.attrib.get("points", ""), x, y)
            if len(pts) >= 3:
                pts = _rotate_points(pts, x, y, rotation)
                portal_rect = Polygon(points=pts, name=name).bounding_box
            else:
                portal_rect = Rect(x=x, y=y, width=w, height=h)
        else:
            portal_rect = Rect(x=x, y=y, width=w, height=h)

        zone.portals.append(
            Portal(
                rect=portal_rect,
                target_zone=target_zone,
                target_spawn=target_spawn,
                name=name,
            )
        )


def _parse_tasks_group(
    obj_group: ET.Element, layer_ox: float, layer_oy: float, zone: ZoneData
) -> None:
    for obj in obj_group.findall("object"):
        props = _read_properties(obj)
        name = obj.attrib.get("name", "")
        task_id = props.get("task_id", name).strip()
        task_type = props.get("type", "solo").strip()
        x = float(obj.attrib.get("x", "0")) + layer_ox
        y = float(obj.attrib.get("y", "0")) + layer_oy
        w = float(obj.attrib.get("width", "0"))
        h = float(obj.attrib.get("height", "0"))
        zone.tasks.append(
            TaskZone(
                task_id=task_id,
                task_type=task_type,
                rect=Rect(x=x, y=y, width=w, height=h),
                name=name,
            )
        )


def _parse_occlusion_group(
    obj_group: ET.Element, layer_ox: float, layer_oy: float, zone: ZoneData
) -> None:
    """Parse foreground ``occlusion`` shapes (rectangles and polygons) for Y-sorting.

    Each object may define a custom float/int property ``base_y``. When omitted
    or invalid, ``base_y`` defaults to the bottom edge (``max_y``) of its
    bounding box. Occlusion shapes are strictly visual and are never added to
    ``collision_rects`` or ``collision_polygons``.
    """
    for obj in obj_group.findall("object"):
        props = _read_properties(obj)
        ox = float(obj.attrib.get("x", "0")) + layer_ox
        oy = float(obj.attrib.get("y", "0")) + layer_oy
        name = obj.attrib.get("name", "")

        polygon_elem = obj.find("polygon")
        if polygon_elem is not None:
            pts_str = polygon_elem.attrib.get("points", "")
            pts = _parse_points(pts_str, ox, oy)
            if len(pts) < 3:
                continue
            bbox = Polygon(points=pts, name=name).bounding_box
            if bbox.width <= 0 or bbox.height <= 0:
                continue
            raw_base_y = props.get("base_y")
            try:
                base_y = float(raw_base_y) if raw_base_y not in (None, "") else bbox.bottom
            except ValueError:
                base_y = bbox.bottom
            zone.occlusions.append(
                OcclusionShape(
                    shape_type="polygon",
                    rect=bbox,
                    base_y=base_y,
                    points=pts,
                    name=name,
                )
            )
            continue

        # Skip non-closed polylines or point markers in occlusion layers.
        if obj.find("polyline") is not None or obj.find("point") is not None:
            continue

        w = float(obj.attrib.get("width", "0"))
        h = float(obj.attrib.get("height", "0"))
        if w <= 0 or h <= 0:
            continue
        bbox = Rect(x=ox, y=oy, width=w, height=h)
        raw_base_y = props.get("base_y")
        try:
            base_y = float(raw_base_y) if raw_base_y not in (None, "") else bbox.bottom
        except ValueError:
            base_y = bbox.bottom
        zone.occlusions.append(
            OcclusionShape(
                shape_type="rect",
                rect=bbox,
                base_y=base_y,
                points=(),
                name=name,
            )
        )


class WorldMap:
    """Container and query interface for all loaded map zones."""

    def __init__(self, zones_dir: Path | str | None = DEFAULT_ZONES_DIR) -> None:
        self.zones: dict[str, ZoneData] = {}
        if zones_dir is not None:
            self.load_directory(zones_dir)

    def load_directory(self, zones_dir: Path | str) -> None:
        """Load every ``*.tmx`` file in ``zones_dir`` keyed by stem name."""
        directory = Path(zones_dir)
        if not directory.is_dir():
            raise FileNotFoundError(f"Zones directory not found: {directory}")

        tmx_files = sorted(directory.glob("*.tmx"))
        if not tmx_files:
            raise FileNotFoundError(f"No .tmx files found in: {directory}")

        for tmx_path in tmx_files:
            zone = parse_tmx_zone(tmx_path)
            self.zones[zone.zone_id] = zone

    def get_zone(self, zone_id: str) -> ZoneData:
        """Return :class:`ZoneData` for ``zone_id`` or raise ``KeyError``."""
        if zone_id not in self.zones:
            raise KeyError(f"Unknown zone: {zone_id!r}")
        return self.zones[zone_id]

    def get_spawn(self, zone_id: str, spawn_name: str) -> SpawnPoint:
        """Return :class:`SpawnPoint` inside ``zone_id`` or raise ``KeyError``."""
        zone = self.get_zone(zone_id)
        if spawn_name not in zone.spawns:
            raise KeyError(f"Spawn {spawn_name!r} not found in zone {zone_id!r}")
        return zone.spawns[spawn_name]

    def check_portal_transition(
        self, zone_id: str, player_rect: Rect, padding: float = 8.0
    ) -> tuple[str, float, float] | None:
        """Return ``(target_zone, spawn_x, spawn_y)`` if ``player_rect`` overlaps a portal.

        Uses full AABB overlap expanded by a forgiving ``padding`` (in pixels)
        so players touching any edge or corner of a doorway trigger cleanly.
        """
        zone = self.get_zone(zone_id)
        for portal in zone.portals:
            pr = portal.rect
            if pr.width <= 0 or pr.height <= 0:
                continue
            padded = Rect(
                x=pr.x - padding,
                y=pr.y - padding,
                width=pr.width + padding * 2.0,
                height=pr.height + padding * 2.0,
            )
            if player_rect.intersects(padded):
                spawn = self.get_spawn(portal.target_zone, portal.target_spawn)
                return (portal.target_zone, spawn.x, spawn.y)
        return None

    def validate_portals(self) -> list[str]:
        """Return a list of broken portal descriptions (empty if all are valid)."""
        errors: list[str] = []
        for zone_id, zone in self.zones.items():
            for portal in zone.portals:
                if portal.target_zone not in self.zones:
                    errors.append(
                        f"{zone_id}.{portal.name or '<unnamed>'}: "
                        f"target_zone {portal.target_zone!r} does not exist"
                    )
                    continue
                target = self.zones[portal.target_zone]
                if portal.target_spawn not in target.spawns:
                    errors.append(
                        f"{zone_id}.{portal.name or '<unnamed>'}: "
                        f"target_spawn {portal.target_spawn!r} missing in {portal.target_zone!r}"
                    )
        return errors


ZoneManager = WorldMap
