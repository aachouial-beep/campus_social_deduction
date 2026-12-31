"""Unit tests for headless TMX map loading, portal validation, and physics."""

from __future__ import annotations

from pathlib import Path

import pytest

from server.map_loader import (
    DEFAULT_ZONES_DIR,
    Polygon,
    Portal,
    Rect,
    SpawnPoint,
    WorldMap,
    ZoneData,
    ZoneManager,
)
from server.physics import move_and_collide, player_rect_from_center
from shared.constants import PLAYER_HITBOX_SIZE


EXPECTED_ZONES: set[str] = {
    "admin_office",
    "back_corridor_building",
    "cafeteria",
    "corridor_1_entrance",
    "entrance_hall",
    "room1_gym",
    "room2_office",
    "room3_print",
    "room4_club",
    "room5_meeting",
    "room6_storage",
}


@pytest.fixture(scope="module")
def world_map() -> WorldMap:
    return WorldMap(DEFAULT_ZONES_DIR)


# ---------------------------------------------------------------------------
# 1. TMX Parsing Tests
# ---------------------------------------------------------------------------


def test_all_tmx_zones_parse_cleanly(world_map: WorldMap) -> None:
    tmx_files = list(DEFAULT_ZONES_DIR.glob("*.tmx"))
    assert len(tmx_files) == len(EXPECTED_ZONES)
    assert set(world_map.zones.keys()) == EXPECTED_ZONES
    assert ZoneManager is WorldMap

    for zone_id, zone in world_map.zones.items():
        assert zone.width > 0, f"{zone_id} has non-positive width"
        assert zone.height > 0, f"{zone_id} has non-positive height"
        assert isinstance(zone.tasks, list)


def test_missing_or_empty_tasks_layer_is_handled(tmp_path: Path, world_map: WorldMap) -> None:
    # Corridor now contains official tasks T1 and T2.
    corridor = world_map.get_zone("corridor_1_entrance")
    assert {t.task_id for t in corridor.tasks} == {"T1", "T2"}

    # Completely missing <objectgroup name="tasks"> should also yield [].
    tmx_file = tmp_path / "minimal_zone.tmx"
    tmx_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<map version="1.10" orientation="orthogonal" width="10" height="10" '
        'tilewidth="24" tileheight="24">\n'
        '  <objectgroup name="collisions">\n'
        '    <object id="1" x="0" y="0" width="240" height="24"/>\n'
        "  </objectgroup>\n"
        '  <objectgroup name="spawns">\n'
        '    <object id="2" name="spawn_main" x="120" y="120"><point/></object>\n'
        "  </objectgroup>\n"
        "</map>\n",
        encoding="utf-8",
    )
    wm = WorldMap(tmp_path)
    zone = wm.get_zone("minimal_zone")
    assert zone.tasks == []
    assert len(zone.collision_rects) == 1
    assert "spawn_main" in zone.spawns


# ---------------------------------------------------------------------------
# 2. Portal Integrity Tests
# ---------------------------------------------------------------------------


def test_all_portals_reference_valid_zones_and_spawns(world_map: WorldMap) -> None:
    broken = world_map.validate_portals()
    assert broken == [], "Broken portals detected:\n" + "\n".join(broken)


# ---------------------------------------------------------------------------
# 3. Living Player Collision & Sliding Tests
# ---------------------------------------------------------------------------


def test_living_player_blocked_by_wall_rect_and_slides_smoothly() -> None:
    zone = ZoneData(
        zone_id="test_rect_room",
        width=500.0,
        height=500.0,
        tile_width=24,
        tile_height=24,
        collision_rects=[Rect(x=200.0, y=100.0, width=40.0, height=200.0)],
    )
    half_w = PLAYER_HITBOX_SIZE[0] * 0.5
    # Start just to the left of the wall and move diagonally (+X into wall, +Y along wall).
    start_x = 200.0 - half_w - 2.0
    start_y = 150.0

    new_x, new_y = move_and_collide(start_x, start_y, dx=10.0, dy=12.0, zone=zone, is_ghost=False)

    # X is stopped flush against wall.left (200.0 - half_w), while Y slides freely.
    assert new_x == pytest.approx(200.0 - half_w)
    assert new_y == pytest.approx(162.0)


def test_living_player_blocked_by_slanted_polygon_and_slides() -> None:
    # 45-degree slanted right-triangle wall: (200, 100), (300, 200), (300, 100)
    slanted_wall = Polygon(
        points=((200.0, 100.0), (300.0, 200.0), (300.0, 100.0)),
        name="slanted",
    )
    zone = ZoneData(
        zone_id="test_poly_room",
        width=500.0,
        height=500.0,
        tile_width=24,
        tile_height=24,
        collision_polygons=[slanted_wall],
    )

    # Place player just outside the 45-degree hypotenuse and push straight right (+X).
    # Player should be pushed along the slanted normal (down-left) so they slide down-right.
    start_x, start_y = 225.0, 145.0
    new_x, new_y = move_and_collide(start_x, start_y, dx=10.0, dy=0.0, zone=zone, is_ghost=False)

    # Must not penetrate past the diagonal (x - y = 100) with hitbox corner (right, top).
    rect = player_rect_from_center(new_x, new_y)
    assert rect.right - rect.top <= 100.0 + 1e-4
    # Sliding along the slope means Y increased while X moved less than full dx.
    assert new_y > start_y
    assert new_x < start_x + 10.0


# ---------------------------------------------------------------------------
# 4. Ghost Movement & Boundary Clamping Tests
# ---------------------------------------------------------------------------


def test_ghost_passes_through_walls_and_polygons_but_clamps_to_bounds() -> None:
    zone = ZoneData(
        zone_id="test_ghost_room",
        width=400.0,
        height=300.0,
        tile_width=24,
        tile_height=24,
        collision_rects=[Rect(x=150.0, y=0.0, width=40.0, height=300.0)],
        collision_polygons=[
            Polygon(points=((220.0, 50.0), (280.0, 150.0), (220.0, 250.0)))
        ],
    )

    # Ghost starts at x=100, y=150 and moves straight through both the rect and polygon.
    new_x, new_y = move_and_collide(100.0, 150.0, dx=200.0, dy=0.0, zone=zone, is_ghost=True)
    assert new_x == pytest.approx(300.0)
    assert new_y == pytest.approx(150.0)

    # Ghost cannot exit outer zone bounds (0..width, 0..height).
    half_w = PLAYER_HITBOX_SIZE[0] * 0.5
    half_h = PLAYER_HITBOX_SIZE[1] * 0.5

    clamped_x, clamped_y = move_and_collide(
        300.0, 150.0, dx=500.0, dy=500.0, zone=zone, is_ghost=True
    )
    assert clamped_x == pytest.approx(zone.width - half_w)
    assert clamped_y == pytest.approx(zone.height - half_h)

    clamped_min_x, clamped_min_y = move_and_collide(
        50.0, 50.0, dx=-500.0, dy=-500.0, zone=zone, is_ghost=True
    )
    assert clamped_min_x == pytest.approx(half_w)
    assert clamped_min_y == pytest.approx(half_h)


# ---------------------------------------------------------------------------
# 5. Portal Transition Tests
# ---------------------------------------------------------------------------


def test_portal_transition_returns_destination_and_spawn(world_map: WorldMap) -> None:
    hall = world_map.get_zone("entrance_hall")
    corridor_portal = next(p for p in hall.portals if p.target_zone == "back_corridor_building")
    expected_spawn = world_map.get_spawn("back_corridor_building", corridor_portal.target_spawn)

    # Player overlapping the portal center should trigger transition.
    px, py = corridor_portal.rect.center
    player_rect = player_rect_from_center(px, py)
    transition = world_map.check_portal_transition("entrance_hall", player_rect)

    assert transition == ("back_corridor_building", expected_spawn.x, expected_spawn.y)

    # Player at main spawn (away from portals) should not trigger any transition.
    main_spawn = world_map.get_spawn("entrance_hall", "spawn_main")
    far_rect = player_rect_from_center(main_spawn.x, main_spawn.y)
    assert world_map.check_portal_transition("entrance_hall", far_rect) is None


def test_portal_full_aabb_edges_and_polygon_portals(world_map: WorldMap) -> None:
    # Every portal across all active zones must have a positive non-zero hitbox.
    for zid, zone in world_map.zones.items():
        for portal in zone.portals:
            assert portal.rect.width > 0 and portal.rect.height > 0, (
                f"{zid}.{portal.name} has zero-size rect: {portal.rect}"
            )

    hall = world_map.get_zone("entrance_hall")
    corridor_portal = next(p for p in hall.portals if p.target_zone == "back_corridor_building")
    expected_spawn = world_map.get_spawn("back_corridor_building", corridor_portal.target_spawn)
    pr = corridor_portal.rect
    cy = pr.y + pr.height * 0.5

    # Left edge, right edge, and center must all trigger immediately.
    for test_x in (pr.left + 1.0, pr.right - 1.0, pr.center[0]):
        rect = player_rect_from_center(test_x, cy)
        assert world_map.check_portal_transition("entrance_hall", rect) == (
            "back_corridor_building",
            expected_spawn.x,
            expected_spawn.y,
        )
