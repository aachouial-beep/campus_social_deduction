"""Client-side 2.5D occlusion (Y-sorting) helper for flat zone PNG maps.

Pre-slices foreground occlusion pieces once at map load time so rendering incurs
zero per-frame masking overhead. Designed to be plugged into ``client/renderer.py``.

Usage example::

    from client.occlusion import build_occlusion_sprites, draw_occlusions_for_player
    from server.map_loader import WorldMap

    world_map = WorldMap()
    zone = world_map.get_zone("entrance_hall")
    map_surface = pygame.image.load("assets/maps/images/entrance_hall.png").convert_alpha()
    occlusions = build_occlusion_sprites(map_surface, zone.occlusions)

    # Each frame:
    screen.blit(map_surface, (-cam_x, -cam_y))
    draw_player(screen, player_x - cam_x, player_y - cam_y)
    draw_occlusions_for_player(
        screen,
        occlusions,
        player_y=player_feet_y,
        camera_offset=(cam_x, cam_y),
    )
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import pygame

from server.map_loader import OcclusionShape


@dataclass(slots=True)
class OcclusionSprite:
    """Pre-cropped foreground sprite ready to blit over players behind ``base_y``."""

    surface: pygame.Surface
    x: float
    y: float
    base_y: float
    name: str = ""


def build_occlusion_sprites(
    map_surface: pygame.Surface,
    occlusions: Iterable[OcclusionShape],
) -> list[OcclusionSprite]:
    """Slice all ``rect`` and ``polygon`` occlusion regions from ``map_surface`` once.

    - ``rect`` shapes extract a zero-copy ``subsurface`` view from ``map_surface``.
    - ``polygon`` shapes crop their bounding box onto a ``SRCALPHA`` surface and
      mask out pixels outside the polygon using ``pygame.draw.polygon`` and
      ``BLEND_RGBA_MULT``.
    - Results are sorted ascending by ``base_y``.
    """
    bounds = map_surface.get_rect()
    sprites: list[OcclusionSprite] = []

    for shape in occlusions:
        raw_rect = pygame.Rect(
            int(round(shape.rect.x)),
            int(round(shape.rect.y)),
            int(round(shape.rect.width)),
            int(round(shape.rect.height)),
        )
        clipped = raw_rect.clip(bounds)
        if clipped.width <= 0 or clipped.height <= 0:
            continue

        if shape.shape_type == "rect":
            surf = map_surface.subsurface(clipped)
            sprites.append(
                OcclusionSprite(
                    surface=surf,
                    x=float(clipped.x),
                    y=float(clipped.y),
                    base_y=shape.base_y,
                    name=shape.name,
                )
            )
            continue

        if shape.shape_type == "polygon" and len(shape.points) >= 3:
            crop = pygame.Surface((clipped.width, clipped.height), pygame.SRCALPHA)
            crop.blit(map_surface, (0, 0), area=clipped)

            mask_surf = pygame.Surface((clipped.width, clipped.height), pygame.SRCALPHA)
            local_pts = [
                (px - clipped.x, py - clipped.y) for px, py in shape.points
            ]
            pygame.draw.polygon(mask_surf, (255, 255, 255, 255), local_pts)
            mask_surf.blit(crop, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

            sprites.append(
                OcclusionSprite(
                    surface=mask_surf,
                    x=float(clipped.x),
                    y=float(clipped.y),
                    base_y=shape.base_y,
                    name=shape.name,
                )
            )

    sprites.sort(key=lambda s: s.base_y)
    return sprites


def draw_occlusions_for_player(
    surface: pygame.Surface,
    occlusions: Iterable[OcclusionSprite],
    player_y: float,
    camera_offset: tuple[float, float] = (0.0, 0.0),
) -> None:
    """Blit every occlusion sprite whose ``base_y`` is strictly below ``player_y``.

    When ``player_y < occ.base_y``, the player is visually behind the object, so
    the occlusion sprite is drawn over the player.
    """
    cam_x, cam_y = camera_offset
    for occ in occlusions:
        if player_y < occ.base_y:
            surface.blit(occ.surface, (occ.x - cam_x, occ.y - cam_y))
