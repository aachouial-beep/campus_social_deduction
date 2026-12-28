"""Headless collision detection and movement physics for Campus Fest.

Provides deterministic axis-separated AABB resolution against wall rectangles,
SAT-based Minimum Translation Vector (MTV) resolution against polygons (with
ear-clipping triangulation for concave Tiled polygons), and ghost boundary
clamping. Zero pygame or networking dependencies.
"""

from __future__ import annotations

import math
from typing import Iterable

from server.map_loader import Polygon, Rect, ZoneData
from shared.constants import PLAYER_HITBOX_SIZE

Point = tuple[float, float]
Triangle = tuple[Point, Point, Point]

_EPS: float = 1e-6
_POLYGON_TRI_CACHE: dict[int, tuple[Triangle, ...]] = {}


def player_rect_from_center(
    x: float, y: float, hitbox_size: tuple[int, int] = PLAYER_HITBOX_SIZE
) -> Rect:
    """Build a player AABB :class:`Rect` centered at ``(x, y)``."""
    w, h = hitbox_size
    return Rect(x=x - w * 0.5, y=y - h * 0.5, width=float(w), height=float(h))


def _signed_area(pts: list[Point]) -> float:
    area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _point_in_triangle(p: Point, a: Point, b: Point, c: Point) -> bool:
    c1 = _cross(a, b, p)
    c2 = _cross(b, c, p)
    c3 = _cross(c, a, p)
    return c1 >= -_EPS and c2 >= -_EPS and c3 >= -_EPS


def _triangulate_polygon(polygon: Polygon) -> tuple[Triangle, ...]:
    """Decompose a simple (convex or concave) polygon into CCW triangles."""
    cache_key = id(polygon)
    cached = _POLYGON_TRI_CACHE.get(cache_key)
    if cached is not None:
        return cached

    # Deduplicate consecutive identical points.
    pts: list[Point] = []
    for p in polygon.points:
        if not pts or abs(p[0] - pts[-1][0]) > _EPS or abs(p[1] - pts[-1][1]) > _EPS:
            pts.append(p)
    if len(pts) >= 2 and abs(pts[0][0] - pts[-1][0]) <= _EPS and abs(pts[0][1] - pts[-1][1]) <= _EPS:
        pts.pop()

    if len(pts) < 3:
        _POLYGON_TRI_CACHE[cache_key] = ()
        return ()

    # Ensure counter-clockwise winding for ear-clipping.
    if _signed_area(pts) < 0:
        pts.reverse()

    triangles: list[Triangle] = []
    remaining = list(pts)
    guard = 0
    max_iters = len(remaining) * len(remaining) + 10

    while len(remaining) > 3 and guard < max_iters:
        guard += 1
        ear_found = False
        n = len(remaining)
        for i in range(n):
            prev_p = remaining[(i - 1) % n]
            curr_p = remaining[i]
            next_p = remaining[(i + 1) % n]

            if _cross(prev_p, curr_p, next_p) <= _EPS:
                continue

            contains_other = False
            for j in range(n):
                if j in ((i - 1) % n, i, (i + 1) % n):
                    continue
                if _point_in_triangle(remaining[j], prev_p, curr_p, next_p):
                    contains_other = True
                    break

            if not contains_other:
                triangles.append((prev_p, curr_p, next_p))
                remaining.pop(i)
                ear_found = True
                break

        if not ear_found:
            break

    if len(remaining) == 3 and abs(_cross(remaining[0], remaining[1], remaining[2])) > _EPS:
        triangles.append((remaining[0], remaining[1], remaining[2]))

    result = tuple(triangles)
    _POLYGON_TRI_CACHE[cache_key] = result
    return result


def _sat_aabb_triangle_mtv(rect: Rect, tri: Triangle) -> tuple[float, float] | None:
    """Return Minimum Translation Vector to push ``rect`` out of ``tri``, or None."""
    r_verts: tuple[Point, ...] = (
        (rect.left, rect.top),
        (rect.right, rect.top),
        (rect.right, rect.bottom),
        (rect.left, rect.bottom),
    )

    axes: list[Point] = [(1.0, 0.0), (0.0, 1.0)]
    for i in range(3):
        p1 = tri[i]
        p2 = tri[(i + 1) % 3]
        ex = p2[0] - p1[0]
        ey = p2[1] - p1[1]
        length = math.hypot(ex, ey)
        if length > _EPS:
            axes.append((-ey / length, ex / length))

    min_overlap = float("inf")
    best_axis: Point = (0.0, 0.0)

    for ax, ay in axes:
        r_proj = [vx * ax + vy * ay for vx, vy in r_verts]
        t_proj = [vx * ax + vy * ay for vx, vy in tri]
        r_min, r_max = min(r_proj), max(r_proj)
        t_min, t_max = min(t_proj), max(t_proj)

        overlap = min(r_max, t_max) - max(r_min, t_min)
        if overlap <= _EPS:
            return None

        if overlap < min_overlap:
            min_overlap = overlap
            best_axis = (ax, ay)

    # Orient MTV from triangle centroid toward rect center.
    rcx, rcy = rect.center
    tcx = (tri[0][0] + tri[1][0] + tri[2][0]) / 3.0
    tcy = (tri[0][1] + tri[1][1] + tri[2][1]) / 3.0
    if (rcx - tcx) * best_axis[0] + (rcy - tcy) * best_axis[1] < 0.0:
        best_axis = (-best_axis[0], -best_axis[1])

    return (best_axis[0] * min_overlap, best_axis[1] * min_overlap)


def _clamp_to_zone_bounds(rect: Rect, zone: ZoneData) -> Rect:
    """Strictly clamp ``rect`` within ``[0, zone.width] x [0, zone.height]``."""
    max_x = max(0.0, zone.width - rect.width)
    max_y = max(0.0, zone.height - rect.height)
    clamped_x = min(max(rect.x, 0.0), max_x)
    clamped_y = min(max(rect.y, 0.0), max_y)
    return Rect(x=clamped_x, y=clamped_y, width=rect.width, height=rect.height)


def _resolve_axis_rects(
    rect: Rect, delta: float, axis: str, rects: Iterable[Rect]
) -> Rect:
    """Move ``rect`` along ``axis`` ('x' or 'y') and resolve AABB collisions."""
    if abs(delta) <= _EPS:
        return rect

    if axis == "x":
        moved = Rect(rect.x + delta, rect.y, rect.width, rect.height)
        for wall in rects:
            if moved.intersects(wall):
                if delta > 0:
                    moved = Rect(wall.left - moved.width, moved.y, moved.width, moved.height)
                else:
                    moved = Rect(wall.right, moved.y, moved.width, moved.height)
        return moved

    moved = Rect(rect.x, rect.y + delta, rect.width, rect.height)
    for wall in rects:
        if moved.intersects(wall):
            if delta > 0:
                moved = Rect(moved.x, wall.top - moved.height, moved.width, moved.height)
            else:
                moved = Rect(moved.x, wall.bottom, moved.width, moved.height)
    return moved


def _resolve_polygons(rect: Rect, polygons: Iterable[Polygon]) -> Rect:
    """Push ``rect`` out of any overlapping collision polygons using SAT MTV."""
    resolved = rect
    for _ in range(3):
        moved_any = False
        for poly in polygons:
            if not resolved.intersects(poly.bounding_box):
                continue
            for tri in _triangulate_polygon(poly):
                mtv = _sat_aabb_triangle_mtv(resolved, tri)
                if mtv is not None:
                    resolved = Rect(
                        resolved.x + mtv[0],
                        resolved.y + mtv[1],
                        resolved.width,
                        resolved.height,
                    )
                    moved_any = True
        if not moved_any:
            break
    return resolved


def resolve_rect_movement(
    rect: Rect,
    dx: float,
    dy: float,
    zone: ZoneData,
    is_ghost: bool = False,
) -> Rect:
    """Move ``rect`` by ``(dx, dy)`` inside ``zone`` with collision resolution.

    - Living players resolve X-axis AABB, then Y-axis AABB, then polygon MTVs,
      with sub-stepping to prevent tunneling at high displacements.
    - Ghosts ignore interior walls and polygons but are strictly clamped to
      outer zone boundaries ``[0, zone.width] x [0, zone.height]``.
    """
    if is_ghost:
        moved = Rect(rect.x + dx, rect.y + dy, rect.width, rect.height)
        return _clamp_to_zone_bounds(moved, zone)

    max_step = max(min(rect.width, rect.height) * 0.5, 1.0)
    steps = max(1, int(math.ceil(max(abs(dx), abs(dy)) / max_step)))
    step_dx = dx / steps
    step_dy = dy / steps

    current = rect
    for _ in range(steps):
        current = _resolve_axis_rects(current, step_dx, "x", zone.collision_rects)
        current = _resolve_axis_rects(current, step_dy, "y", zone.collision_rects)
        if zone.collision_polygons:
            current = _resolve_polygons(current, zone.collision_polygons)
        current = _clamp_to_zone_bounds(current, zone)

    return current


def move_and_collide(
    x: float,
    y: float,
    dx: float,
    dy: float,
    zone: ZoneData,
    is_ghost: bool = False,
    hitbox_size: tuple[int, int] = PLAYER_HITBOX_SIZE,
) -> tuple[float, float]:
    """Move a player centered at ``(x, y)`` by ``(dx, dy)`` and return new center."""
    rect = player_rect_from_center(x, y, hitbox_size)
    resolved = resolve_rect_movement(rect, dx, dy, zone, is_ghost=is_ghost)
    return resolved.center
