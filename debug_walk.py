"""Standalone visual debug tool for walking Campus Fest maps with Pygame.

Usage (from campus_social_deduction/):
    .\\venv\\Scripts\\python.exe debug_walk.py

Controls:
    WASD / Arrow Keys : Move player
    G                 : Toggle Ghost mode (pass through walls, clamp to bounds)
    O                 : Toggle Occlusion debug overlay (outlines + base_y lines)
    Shift             : Hold to sprint (2.5x speed)
    Esc / Close       : Quit
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import pygame

from server.map_loader import DEFAULT_ZONES_DIR, WorldMap, ZoneData
from server.physics import move_and_collide, player_rect_from_center
from shared.constants import PLAYER_HITBOX_SIZE, PLAYER_SPEED, TICK_RATE

WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 720
IMAGES_DIR = Path(__file__).resolve().parent / "assets" / "maps" / "images"


@dataclass
class OcclusionPiece:
    kind: str  # "rect" or "polygon"
    surface: pygame.Surface  # Pre-cropped (with alpha mask for polygons)
    x: float
    y: float
    width: float
    height: float
    base_y: float
    points: list[tuple[float, float]] | None = None


def _parse_base_y(obj_elem: ET.Element, fallback_y: float) -> float:
    """Read custom property 'base_y' from a Tiled <object>, or use fallback_y."""
    props = obj_elem.find("properties")
    if props is not None:
        for prop in props.findall("property"):
            if prop.attrib.get("name") == "base_y":
                try:
                    return float(prop.attrib["value"])
                except (KeyError, ValueError):
                    pass
    return fallback_y


def _load_occlusions(zone_id: str, bg: pygame.Surface | None) -> list[OcclusionPiece]:
    """Parse the 'occlusion' object layer from the zone TMX and pre-crop surfaces."""
    if bg is None:
        return []

    tmx_path = DEFAULT_ZONES_DIR / f"{zone_id}.tmx"
    if not tmx_path.is_file():
        return []

    try:
        root = ET.parse(tmx_path).getroot()
    except ET.ParseError:
        return []

    bg_w, bg_h = bg.get_size()
    pieces: list[OcclusionPiece] = []

    for og in root.findall("objectgroup"):
        if og.attrib.get("name", "").lower() != "occlusion":
            continue

        for obj in og.findall("object"):
            ox = float(obj.attrib.get("x", 0.0))
            oy = float(obj.attrib.get("y", 0.0))
            poly_elem = obj.find("polygon")

            if poly_elem is not None and "points" in poly_elem.attrib:
                raw_pts = poly_elem.attrib["points"].strip().split()
                pts: list[tuple[float, float]] = []
                for token in raw_pts:
                    px_s, py_s = token.split(",")
                    pts.append((ox + float(px_s), oy + float(py_s)))
                if len(pts) < 3:
                    continue

                min_x = max(0, int(min(p[0] for p in pts)))
                min_y = max(0, int(min(p[1] for p in pts)))
                max_x = min(bg_w, int(max(p[0] for p in pts)) + 1)
                max_y = min(bg_h, int(max(p[1] for p in pts)) + 1)
                w = max_x - min_x
                h = max_y - min_y
                if w <= 0 or h <= 0:
                    continue

                base_y = _parse_base_y(obj, float(max_y))

                # Crop bounding box from background and apply polygon alpha mask
                crop = bg.subsurface(pygame.Rect(min_x, min_y, w, h)).convert_alpha()
                mask = pygame.Surface((w, h), pygame.SRCALPHA)
                local_pts = [(p[0] - min_x, p[1] - min_y) for p in pts]
                pygame.draw.polygon(mask, (255, 255, 255, 255), local_pts)
                crop.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

                pieces.append(
                    OcclusionPiece(
                        kind="polygon",
                        surface=crop,
                        x=float(min_x),
                        y=float(min_y),
                        width=float(w),
                        height=float(h),
                        base_y=base_y,
                        points=pts,
                    )
                )
            else:
                ow = float(obj.attrib.get("width", 0.0))
                oh = float(obj.attrib.get("height", 0.0))
                if ow <= 0 or oh <= 0:
                    continue

                min_x = max(0, int(ox))
                min_y = max(0, int(oy))
                max_x = min(bg_w, int(ox + ow))
                max_y = min(bg_h, int(oy + oh))
                w = max_x - min_x
                h = max_y - min_y
                if w <= 0 or h <= 0:
                    continue

                base_y = _parse_base_y(obj, float(oy + oh))
                crop = bg.subsurface(pygame.Rect(min_x, min_y, w, h)).convert_alpha()

                pieces.append(
                    OcclusionPiece(
                        kind="rect",
                        surface=crop,
                        x=float(min_x),
                        y=float(min_y),
                        width=float(w),
                        height=float(h),
                        base_y=base_y,
                    )
                )

    # Sort once by base_y for consistent back-to-front draw order
    pieces.sort(key=lambda p: p.base_y)
    return pieces


def _find_zone_background(zone_id: str) -> pygame.Surface | None:
    """Locate and load the background image for ``zone_id`` if available."""
    candidates: list[Path] = []

    tmx_path = DEFAULT_ZONES_DIR / f"{zone_id}.tmx"
    if tmx_path.is_file():
        try:
            root = ET.parse(tmx_path).getroot()
            img_elem = root.find("imagelayer/image")
            if img_elem is not None and "source" in img_elem.attrib:
                rel = Path(img_elem.attrib["source"])
                candidates.append((tmx_path.parent / rel).resolve())
                candidates.append(IMAGES_DIR / rel.name)
        except ET.ParseError:
            pass

    candidates.append(IMAGES_DIR / f"{zone_id}.png")
    if zone_id == "exterior":
        candidates.append(IMAGES_DIR / "full_map.png")

    for path in candidates:
        if path.is_file():
            return pygame.image.load(str(path)).convert()
    return None


def _draw_dark_grid(
    surface: pygame.Surface, zone: ZoneData, cam_x: float, cam_y: float
) -> None:
    surface.fill((22, 24, 30))
    grid = max(zone.tile_width, 24)
    start_x = int(cam_x // grid) * grid
    start_y = int(cam_y // grid) * grid
    for gx in range(start_x, int(cam_x + WINDOW_WIDTH) + grid, grid):
        if 0 <= gx <= zone.width:
            sx = int(gx - cam_x)
            pygame.draw.line(surface, (38, 42, 52), (sx, 0), (sx, WINDOW_HEIGHT), 1)
    for gy in range(start_y, int(cam_y + WINDOW_HEIGHT) + grid, grid):
        if 0 <= gy <= zone.height:
            sy = int(gy - cam_y)
            pygame.draw.line(surface, (38, 42, 52), (0, sy), (WINDOW_WIDTH, sy), 1)


def _compute_camera(px: float, py: float, zone: ZoneData) -> tuple[float, float]:
    if zone.width <= WINDOW_WIDTH:
        cam_x = (zone.width - WINDOW_WIDTH) * 0.5
    else:
        cam_x = max(0.0, min(px - WINDOW_WIDTH * 0.5, zone.width - WINDOW_WIDTH))

    if zone.height <= WINDOW_HEIGHT:
        cam_y = (zone.height - WINDOW_HEIGHT) * 0.5
    else:
        cam_y = max(0.0, min(py - WINDOW_HEIGHT * 0.5, zone.height - WINDOW_HEIGHT))
    return cam_x, cam_y


def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT))
    clock = pygame.time.Clock()
    font = pygame.font.SysFont("consolas", 15, bold=True)

    world_map = WorldMap(DEFAULT_ZONES_DIR)
    bg_cache: dict[str, pygame.Surface | None] = {}
    occ_cache: dict[str, list[OcclusionPiece]] = {}

    def get_bg(zid: str) -> pygame.Surface | None:
        if zid not in bg_cache:
            bg_cache[zid] = _find_zone_background(zid)
        return bg_cache[zid]

    def get_occlusions(zid: str) -> list[OcclusionPiece]:
        if zid not in occ_cache:
            occ_cache[zid] = _load_occlusions(zid, get_bg(zid))
        return occ_cache[zid]

    zone_id = "exterior"
    zone = world_map.get_zone(zone_id)
    if zone.spawns:
        first_spawn = next(iter(zone.spawns.values()))
        px, py = first_spawn.x, first_spawn.y
    else:
        px, py = zone.width * 0.5, zone.height * 0.5

    is_ghost = False
    show_occlusion_debug = True
    portal_cooldown = 0.0

    # Reusable overlay surface for semi-transparent debug shapes.
    overlay = pygame.Surface((WINDOW_WIDTH, WINDOW_HEIGHT), pygame.SRCALPHA)

    running = True
    while running:
        dt = clock.tick(TICK_RATE) / 1000.0
        if portal_cooldown > 0.0:
            portal_cooldown = max(0.0, portal_cooldown - dt)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                elif event.key == pygame.K_g:
                    is_ghost = not is_ghost
                elif event.key == pygame.K_o:
                    show_occlusion_debug = not show_occlusion_debug

        keys = pygame.key.get_pressed()
        vx = 0.0
        vy = 0.0
        if keys[pygame.K_a] or keys[pygame.K_LEFT]:
            vx -= 1.0
        if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            vx += 1.0
        if keys[pygame.K_w] or keys[pygame.K_UP]:
            vy -= 1.0
        if keys[pygame.K_s] or keys[pygame.K_DOWN]:
            vy += 1.0

        if vx != 0.0 or vy != 0.0:
            length = (vx * vx + vy * vy) ** 0.5
            speed = PLAYER_SPEED * (2.5 if (keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]) else 1.0)
            dx = (vx / length) * speed * dt
            dy = (vy / length) * speed * dt
            px, py = move_and_collide(px, py, dx, dy, zone, is_ghost=is_ghost)

            if portal_cooldown <= 0.0:
                player_rect = player_rect_from_center(px, py, PLAYER_HITBOX_SIZE)
                transition = world_map.check_portal_transition(zone_id, player_rect)
                if transition is not None:
                    zone_id, px, py = transition
                    zone = world_map.get_zone(zone_id)
                    portal_cooldown = 0.35

        cam_x, cam_y = _compute_camera(px, py, zone)
        occlusions = get_occlusions(zone_id)

        # 1. Background
        bg = get_bg(zone_id)
        if bg is not None:
            screen.fill((12, 12, 16))
            screen.blit(bg, (-int(cam_x), -int(cam_y)))
        else:
            _draw_dark_grid(screen, zone, cam_x, cam_y)

        # 2. Collisions (semi-transparent red fill + outline)
        overlay.fill((0, 0, 0, 0))
        for r in zone.collision_rects:
            sr = pygame.Rect(
                int(r.x - cam_x), int(r.y - cam_y), int(r.width), int(r.height)
            )
            pygame.draw.rect(overlay, (220, 40, 40, 80), sr)
            pygame.draw.rect(overlay, (255, 60, 60, 210), sr, 2)

        for poly in zone.collision_polygons:
            pts = [(int(x - cam_x), int(y - cam_y)) for x, y in poly.points]
            if len(pts) >= 3:
                pygame.draw.polygon(overlay, (220, 40, 40, 80), pts)
                pygame.draw.polygon(overlay, (255, 60, 60, 210), pts, 2)

        screen.blit(overlay, (0, 0))

        # 3. Portals (blue outlines + target_zone label)
        for portal in zone.portals:
            pr = pygame.Rect(
                int(portal.rect.x - cam_x),
                int(portal.rect.y - cam_y),
                int(portal.rect.width),
                int(portal.rect.height),
            )
            pygame.draw.rect(screen, (60, 150, 255), pr, 2)
            label = font.render(portal.target_zone, True, (130, 200, 255))
            screen.blit(label, (pr.x + 4, pr.y + 4))

        # 4. Spawns (green dots)
        for spawn in zone.spawns.values():
            sx = int(spawn.x - cam_x)
            sy = int(spawn.y - cam_y)
            pygame.draw.circle(screen, (50, 220, 90), (sx, sy), 6)
            pygame.draw.circle(screen, (20, 80, 35), (sx, sy), 6, 1)

        # 5. Player hitbox (yellow square)
        prect = player_rect_from_center(px, py, PLAYER_HITBOX_SIZE)
        screen_prect = pygame.Rect(
            int(prect.x - cam_x),
            int(prect.y - cam_y),
            int(prect.width),
            int(prect.height),
        )
        pygame.draw.rect(screen, (255, 225, 40), screen_prect)
        pygame.draw.rect(
            screen, (0, 220, 255) if is_ghost else (40, 30, 0), screen_prect, 2
        )

        # 6. Occlusion pieces drawn OVER the player when player is behind (py < base_y)
        for occ in occlusions:
            if py < occ.base_y:
                screen.blit(occ.surface, (int(occ.x - cam_x), int(occ.y - cam_y)))

        # 7. Optional Occlusion Debug Overlay (toggle with 'O')
        if show_occlusion_debug and occlusions:
            for occ in occlusions:
                color = (220, 110, 255) if py < occ.base_y else (110, 240, 220)
                if occ.kind == "polygon" and occ.points:
                    pts = [(int(x - cam_x), int(y - cam_y)) for x, y in occ.points]
                    pygame.draw.polygon(screen, color, pts, 2)
                else:
                    or_rect = pygame.Rect(
                        int(occ.x - cam_x),
                        int(occ.y - cam_y),
                        int(occ.width),
                        int(occ.height),
                    )
                    pygame.draw.rect(screen, color, or_rect, 2)

                # Horizontal line showing base_y threshold
                by_screen = int(occ.base_y - cam_y)
                x1 = int(occ.x - cam_x)
                x2 = int(occ.x + occ.width - cam_x)
                pygame.draw.line(screen, (255, 165, 0), (x1, by_screen), (x2, by_screen), 2)
                lbl = font.render(f"base_y={occ.base_y:.0f}", True, (255, 200, 90))
                screen.blit(lbl, (x1 + 2, by_screen + 2))

        # 8. Window title
        ghost_str = "ON" if is_ghost else "OFF"
        occ_str = f"{len(occlusions)} ({'DBG ON' if show_occlusion_debug else 'DBG OFF'})"
        pygame.display.set_caption(
            f"Campus Fest Debug | Zone: {zone_id} | Pos: ({px:.1f}, {py:.1f}) | "
            f"Ghost: {ghost_str} | Occlusions: {occ_str}"
        )
        pygame.display.flip()

    pygame.quit()


if __name__ == "__main__":
    main()