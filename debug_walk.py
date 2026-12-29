"""Standalone visual debug tool for walking Campus Fest maps with Pygame.

Usage (from campus_social_deduction/):
    python debug_walk.py

Controls:
    WASD / Arrow Keys : Move player
    G                 : Toggle Ghost mode (pass through walls, clamp to bounds)
    O                 : Toggle debug overlay (walls, occlusion shapes, base_y lines)
    Shift             : Hold to sprint (2.5x speed)
    Esc / Close       : Quit
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pygame

from client.occlusion import (
    OcclusionSprite,
    build_occlusion_sprites,
    draw_occlusions_for_player,
)
from server.map_loader import DEFAULT_ZONES_DIR, WorldMap, ZoneData
from server.physics import move_and_collide, player_rect_from_center
from shared.constants import PLAYER_HITBOX_SIZE, PLAYER_SPEED, TICK_RATE

WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 720
IMAGES_DIR = Path(__file__).resolve().parent / "assets" / "maps" / "images"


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

    for path in candidates:
        if path.is_file():
            return pygame.image.load(str(path)).convert_alpha()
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


def _draw_dashed_hline(
    surface: pygame.Surface,
    color: tuple[int, int, int],
    x_start: int,
    x_end: int,
    y: int,
    dash: int = 8,
    gap: int = 5,
    width: int = 2,
) -> None:
    x = x_start
    while x < x_end:
        seg_end = min(x + dash, x_end)
        pygame.draw.line(surface, color, (x, y), (seg_end, y), width)
        x += dash + gap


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
    small_font = pygame.font.SysFont("consolas", 12, bold=True)

    world_map = WorldMap(DEFAULT_ZONES_DIR)
    bg_cache: dict[str, pygame.Surface | None] = {}
    occ_cache: dict[str, list[OcclusionSprite]] = {}

    def get_bg(zid: str) -> pygame.Surface | None:
        if zid not in bg_cache:
            bg_cache[zid] = _find_zone_background(zid)
        return bg_cache[zid]

    def get_occlusions(zid: str, zdata: ZoneData) -> list[OcclusionSprite]:
        if zid not in occ_cache:
            bg_surf = get_bg(zid)
            if bg_surf is not None and zdata.occlusions:
                occ_cache[zid] = build_occlusion_sprites(bg_surf, zdata.occlusions)
            else:
                occ_cache[zid] = []
        return occ_cache[zid]

    zone_id = "entrance_hall"
    zone = world_map.get_zone(zone_id)
    if zone.spawns:
        first_spawn = next(iter(zone.spawns.values()))
        px, py = first_spawn.x, first_spawn.y
    else:
        px, py = zone.width * 0.5, zone.height * 0.5

    is_ghost = False
    show_overlay = True
    portal_cooldown = 0.0

    # Reusable overlay surface for semi-transparent collision/occlusion debug outlines.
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
                    show_overlay = not show_overlay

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
            speed = PLAYER_SPEED * (
                2.5 if (keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]) else 1.0
            )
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

        # 1. Background map image
        bg = get_bg(zone_id)
        if bg is not None:
            screen.fill((12, 12, 16))
            screen.blit(bg, (-int(cam_x), -int(cam_y)))
        else:
            _draw_dark_grid(screen, zone, cam_x, cam_y)

        # 2. Player hitbox (drawn BEFORE foreground occlusions)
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

        # 3. 2.5D Occlusion crops drawn OVER player when player.y < base_y
        occlusions = get_occlusions(zone_id, zone)
        draw_occlusions_for_player(
            screen,
            occlusions,
            player_y=py,
            camera_offset=(cam_x, cam_y),
        )

        # 4. Toggleable debug overlay (press O)
        if show_overlay:
            overlay.fill((0, 0, 0, 0))

            # Walls / collision footprints (red)
            for r in zone.collision_rects:
                sr = pygame.Rect(
                    int(r.x - cam_x), int(r.y - cam_y), int(r.width), int(r.height)
                )
                pygame.draw.rect(overlay, (220, 40, 40, 75), sr)
                pygame.draw.rect(overlay, (255, 60, 60, 210), sr, 2)

            for poly in zone.collision_polygons:
                pts = [(int(x - cam_x), int(y - cam_y)) for x, y in poly.points]
                if len(pts) >= 3:
                    pygame.draw.polygon(overlay, (220, 40, 40, 75), pts)
                    pygame.draw.polygon(overlay, (255, 60, 60, 210), pts, 2)

            # Occlusion shapes (magenta) + base_y dashed line (cyan)
            for occ in zone.occlusions:
                if occ.shape_type == "rect":
                    or_rect = pygame.Rect(
                        int(occ.rect.x - cam_x),
                        int(occ.rect.y - cam_y),
                        int(occ.rect.width),
                        int(occ.rect.height),
                    )
                    pygame.draw.rect(overlay, (220, 60, 220, 35), or_rect)
                    pygame.draw.rect(overlay, (255, 90, 255, 220), or_rect, 2)
                elif occ.shape_type == "polygon" and len(occ.points) >= 3:
                    pts = [(int(x - cam_x), int(y - cam_y)) for x, y in occ.points]
                    pygame.draw.polygon(overlay, (220, 60, 220, 35), pts)
                    pygame.draw.polygon(overlay, (255, 90, 255, 220), pts, 2)

            screen.blit(overlay, (0, 0))

            for occ in zone.occlusions:
                line_x0 = int(occ.rect.left - cam_x)
                line_x1 = int(occ.rect.right - cam_x)
                line_y = int(occ.base_y - cam_y)
                _draw_dashed_hline(screen, (0, 240, 255), line_x0, line_x1, line_y)
                tag = small_font.render(
                    f"base_y={occ.base_y:.0f}", True, (0, 240, 255)
                )
                screen.blit(tag, (line_x0 + 2, line_y - 14))

            # Portals (blue outlines + target_zone label)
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

            # Spawns (green dots)
            for spawn in zone.spawns.values():
                sx = int(spawn.x - cam_x)
                sy = int(spawn.y - cam_y)
                pygame.draw.circle(screen, (50, 220, 90), (sx, sy), 6)
                pygame.draw.circle(screen, (20, 80, 35), (sx, sy), 6, 1)

        # 5. Window title
        ghost_str = "ON" if is_ghost else "OFF"
        ovl_str = "ON" if show_overlay else "OFF"
        pygame.display.set_caption(
            f"Campus Fest Debug | Zone: {zone_id} | Pos: ({px:.1f}, {py:.1f}) "
            f"| Ghost(G): {ghost_str} | Overlay(O): {ovl_str} | Occ: {len(occlusions)}"
        )
        pygame.display.flip()

    pygame.quit()


if __name__ == "__main__":
    main()
