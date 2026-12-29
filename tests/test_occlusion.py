"""Unit tests for TMX occlusion parsing, non-blocking physics, and client Y-sorting."""

from __future__ import annotations

from pathlib import Path

import pygame
import pytest

from client.occlusion import build_occlusion_sprites, draw_occlusions_for_player
from server.map_loader import OcclusionShape, WorldMap
from server.physics import move_and_collide


def _write_occlusion_tmx(tmp_path: Path) -> Path:
    tmx_file = tmp_path / "occ_zone.tmx"
    tmx_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<map version="1.10" orientation="orthogonal" width="10" height="10" '
        'tilewidth="24" tileheight="24">\n'
        '  <objectgroup name="collisions">\n'
        '    <object id="1" name="wall_top" x="0" y="0" width="240" height="24"/>\n'
        "  </objectgroup>\n"
        '  <objectgroup name="occlusion">\n'
        '    <object id="2" name="tree_rect" x="40" y="40" width="40" height="60">\n'
        '      <properties>\n'
        '        <property name="base_y" type="float" value="95"/>\n'
        "      </properties>\n"
        "    </object>\n"
        '    <object id="3" name="pillar_rect_default" x="120" y="30" width="30" height="50"/>\n'
        '    <object id="4" name="bush_poly" x="50" y="120">\n'
        '      <properties>\n'
        '        <property name="base_y" type="float" value="155.5"/>\n'
        "      </properties>\n"
        '      <polygon points="0,0 40,0 20,40"/>\n'
        "    </object>\n"
        '    <object id="5" name="canopy_poly_default" x="140" y="120">\n'
        '      <polygon points="0,0 50,0 50,40 0,40"/>\n'
        "    </object>\n"
        "  </objectgroup>\n"
        "</map>\n",
        encoding="utf-8",
    )
    return tmx_file


def test_parse_occlusion_rects_polygons_and_base_y_fallback(tmp_path: Path) -> None:
    _write_occlusion_tmx(tmp_path)
    wm = WorldMap(tmp_path)
    zone = wm.get_zone("occ_zone")

    assert len(zone.occlusions) == 4
    by_name: dict[str, OcclusionShape] = {o.name: o for o in zone.occlusions}

    # Rect with explicit base_y
    tree = by_name["tree_rect"]
    assert tree.shape_type == "rect"
    assert (tree.rect.x, tree.rect.y, tree.rect.width, tree.rect.height) == (40.0, 40.0, 40.0, 60.0)
    assert tree.base_y == pytest.approx(95.0)
    assert tree.points == ()

    # Rect with missing base_y defaults to max_y (rect.bottom = 30 + 50 = 80)
    pillar = by_name["pillar_rect_default"]
    assert pillar.shape_type == "rect"
    assert pillar.base_y == pytest.approx(80.0)

    # Polygon with explicit base_y
    bush = by_name["bush_poly"]
    assert bush.shape_type == "polygon"
    assert bush.points == ((50.0, 120.0), (90.0, 120.0), (70.0, 160.0))
    assert bush.base_y == pytest.approx(155.5)

    # Polygon with missing base_y defaults to bbox bottom (120 + 40 = 160)
    canopy = by_name["canopy_poly_default"]
    assert canopy.shape_type == "polygon"
    assert canopy.base_y == pytest.approx(160.0)


def test_occlusion_shapes_never_block_player_movement(tmp_path: Path) -> None:
    _write_occlusion_tmx(tmp_path)
    wm = WorldMap(tmp_path)
    zone = wm.get_zone("occ_zone")

    # Only the explicit collision wall should be in collision_rects; none from occlusion.
    assert len(zone.collision_rects) == 1
    assert zone.collision_polygons == []

    # Moving straight through tree_rect (x=40..80, y=40..100) should be completely unblocked.
    new_x, new_y = move_and_collide(30.0, 70.0, dx=60.0, dy=0.0, zone=zone, is_ghost=False)
    assert new_x == pytest.approx(90.0)
    assert new_y == pytest.approx(70.0)


def test_client_occlusion_sprites_and_y_sorting(tmp_path: Path) -> None:
    _write_occlusion_tmx(tmp_path)
    wm = WorldMap(tmp_path)
    zone = wm.get_zone("occ_zone")

    # Solid red map surface with full alpha (no display init required).
    map_surf = pygame.Surface((240, 240), pygame.SRCALPHA)
    map_surf.fill((200, 50, 50, 255))

    sprites = build_occlusion_sprites(map_surf, zone.occlusions)
    assert len(sprites) == 4
    # Sorted ascending by base_y: 80, 95, 155.5, 160
    assert [s.base_y for s in sprites] == pytest.approx([80.0, 95.0, 155.5, 160.0])

    # Check triangle polygon mask (bush_poly): corner outside triangle must be transparent.
    bush_sprite = next(s for s in sprites if s.name == "bush_poly")
    assert bush_sprite.surface.get_at((2, 38)).a == 0
    assert bush_sprite.surface.get_at((20, 10)).a == 255

    # Draw over player when player_y == 100: only sprites with base_y > 100 (bush_poly, canopy_poly_default) draw.
    target = pygame.Surface((240, 240), pygame.SRCALPHA)
    target.fill((0, 0, 0, 0))
    draw_occlusions_for_player(target, sprites, player_y=100.0)

    # tree_rect (base_y=95) should NOT be drawn over player at y=100.
    assert target.get_at((60, 60)).a == 0
    # canopy_poly_default (base_y=160) SHOULD be drawn over player at y=100.
    assert target.get_at((160, 140)).a == 255
