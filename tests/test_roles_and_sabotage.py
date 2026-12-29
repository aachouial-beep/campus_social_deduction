"""Unit tests for the 6 balanced roles, abilities, sabotage, and anti-wallhack."""

from __future__ import annotations

from server.game_state import GameState
from server.map_loader import SpawnPoint, WorldMap, ZoneData
from shared.constants import (
    CRITICAL_SABOTAGE_DURATION,
    GamePhase,
    PHOTOGRAPHER_FLASH_COOLDOWN,
    Role,
)


def _build_simple_world() -> WorldMap:
    wm = WorldMap(zones_dir=None)
    wm.zones["entrance_hall"] = ZoneData(
        zone_id="entrance_hall",
        width=600.0,
        height=600.0,
        tile_width=24,
        tile_height=24,
        spawns={"spawn_main": SpawnPoint(name="spawn_main", x=100.0, y=100.0)},
    )
    return wm


def _start_with_players(n: int) -> GameState:
    gs = GameState(world_map=_build_simple_world())
    for pid in range(1, n + 1):
        gs.add_player(pid, f"P{pid}")
    gs.start_game()
    return gs


# ---------------------------------------------------------------------------
# 1. Role Assignment Tests
# ---------------------------------------------------------------------------


def test_assign_roles_excludes_inspecteur_under_6_and_includes_at_6() -> None:
    gs5 = _start_with_players(5)
    roles5 = {pl.role for pl in gs5.players.values()}
    assert Role.DEANS_INSPECTOR not in roles5
    assert "inspecteur" not in {str(r) for r in roles5}

    gs6 = _start_with_players(6)
    roles6 = {pl.role for pl in gs6.players.values()}
    assert Role.DEANS_INSPECTOR in roles6
    assert "inspecteur" in {str(r) for r in roles6}

    gs7 = _start_with_players(7)
    roles7 = {pl.role for pl in gs7.players.values()}
    assert {
        Role.SABOTEUR,
        Role.GOSSIP,
        Role.DEANS_INSPECTOR,
        Role.CLUB_PRESIDENT,
        Role.PHOTOGRAPHER,
        Role.STANDARD_ORGANIZER,
    }.issubset(roles7)


# ---------------------------------------------------------------------------
# 2. Club President Vote Weight & Inspector Neutral Win Tests
# ---------------------------------------------------------------------------


def test_president_club_vote_weight_is_two() -> None:
    gs = _start_with_players(5)
    pres_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.CLUB_PRESIDENT
    )
    other_ids = [pid for pid in gs.players if pid != pres_id]
    target_a, target_b, voter_c, voter_d = other_ids

    assert gs.call_emergency_meeting(pres_id) is True

    # President votes for target_a (weight 2) vs two voters for target_b (1 + 1 = 2) -> tie!
    gs.cast_vote(pres_id, target_a)
    gs.cast_vote(voter_c, target_b)
    gs.cast_vote(voter_d, target_b)
    gs.cast_vote(target_a, "skip")
    gs.cast_vote(target_b, "skip")

    res_tie = gs.resolve_votes()
    assert res_tie["votes"][target_a] == 2
    assert res_tie["votes"][target_b] == 2
    assert res_tie["ejected_id"] is None

    # Second meeting: President votes for target_a (weight 2) vs 1 vote each elsewhere -> target_a ejected!
    assert gs.call_emergency_meeting(voter_c) is True
    gs.cast_vote(pres_id, target_a)
    gs.cast_vote(voter_c, target_b)
    gs.cast_vote(voter_d, voter_c)
    gs.cast_vote(target_a, "skip")
    gs.cast_vote(target_b, voter_d)

    res_win = gs.resolve_votes()
    assert res_win["ejected_id"] == target_a
    assert gs.players[target_a].is_alive is False


def test_inspecteur_wins_on_normal_ejection_but_not_first_free_emergency() -> None:
    # Case A: Ejected during the very first free emergency meeting -> blocked.
    gs1 = _start_with_players(6)
    insp_id = next(
        pid for pid, pl in gs1.players.items() if pl.role == Role.DEANS_INSPECTOR
    )
    assert gs1.call_emergency_meeting(1) is True
    for pid in gs1.players:
        gs1.cast_vote(pid, insp_id if pid != insp_id else "skip")
    res1 = gs1.resolve_votes()
    assert res1["ejected_id"] == insp_id
    assert gs1.players[insp_id].is_alive is False
    assert gs1.phase == GamePhase.PLAYING
    assert gs1.winner is None

    # Case B: Ejected in a subsequent meeting (or body report) -> immediate neutral win!
    gs2 = _start_with_players(6)
    insp_id2 = next(
        pid for pid, pl in gs2.players.items() if pl.role == Role.DEANS_INSPECTOR
    )
    # First emergency meeting skips.
    assert gs2.call_emergency_meeting(1) is True
    for pid in gs2.players:
        gs2.cast_vote(pid, "skip")
    gs2.resolve_votes()
    assert gs2.phase == GamePhase.PLAYING

    # Second meeting ejects inspecteur -> inspecteur wins immediately.
    assert gs2.call_emergency_meeting(2) is True
    for pid in gs2.players:
        gs2.cast_vote(pid, insp_id2 if pid != insp_id2 else "skip")
    res2 = gs2.resolve_votes()
    assert res2["ejected_id"] == insp_id2
    assert res2["winner"] == "inspecteur"
    assert gs2.phase == GamePhase.GAME_OVER
    assert gs2.winner == "inspecteur"


# ---------------------------------------------------------------------------
# 3. Photographer Flash & Gossip Fake Alert Tests
# ---------------------------------------------------------------------------


def test_photographe_30s_cooldown_and_colporteur_2_alert_limit() -> None:
    gs = _start_with_players(7)
    photo_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.PHOTOGRAPHER
    )
    gossip_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.GOSSIP
    )

    # Place another player directly in front of Photographer (+X).
    target_id = next(pid for pid in gs.players if pid not in (photo_id, gossip_id))
    gs.players[photo_id].x, gs.players[photo_id].y = 100.0, 100.0
    gs.players[target_id].x, gs.players[target_id].y = 150.0, 100.0

    revealed = gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0)
    assert revealed is not None
    assert any(entry["id"] == target_id for entry in revealed)
    assert gs.players[target_id].flashed_timer == 2.0

    # Blocked during 30s cooldown.
    assert gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0) is None
    gs.update(PHOTOGRAPHER_FLASH_COOLDOWN - 1.0)
    assert gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0) is None
    gs.update(1.0)
    assert gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0) is not None

    # Colporteur has max 2 fake alerts per match.
    a1 = gs.use_fake_alert(gossip_id, "blackout")
    a2 = gs.use_fake_alert(gossip_id, "fire_alarm")
    a3 = gs.use_fake_alert(gossip_id, "stolen_permit")
    assert a1 is not None and a1["remaining"] == 1
    assert a2 is not None and a2["remaining"] == 0
    assert a3 is None


# ---------------------------------------------------------------------------
# 4. Timed Sabotage System Tests
# ---------------------------------------------------------------------------


def test_sabotage_45s_countdown_and_repair() -> None:
    gs = _start_with_players(6)
    sab_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR
    )
    crew_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.STANDARD_ORGANIZER
    )

    # Crew cannot trigger sabotage.
    assert gs.trigger_sabotage(crew_id, "blackout") is False

    # Saboteur triggers 45s crisis; repair stops it.
    assert gs.trigger_sabotage(sab_id, "blackout") is True
    assert gs.active_sabotage is not None
    assert gs.active_sabotage.timer == CRITICAL_SABOTAGE_DURATION
    assert gs.tick_sabotage(10.0) is False
    assert gs.active_sabotage.timer == CRITICAL_SABOTAGE_DURATION - 10.0
    assert gs.repair_sabotage(crew_id) is True
    assert gs.active_sabotage is None
    assert gs.phase == GamePhase.PLAYING

    # Unrepaired sabotage reaching 0s causes impostor victory.
    assert gs.trigger_sabotage(sab_id, "fire_alarm") is True
    assert gs.tick_sabotage(CRITICAL_SABOTAGE_DURATION) is True
    assert gs.phase == GamePhase.GAME_OVER
    assert gs.winner == "impostor"


# ---------------------------------------------------------------------------
# 5. Anti-Wallhack Filtering Tests
# ---------------------------------------------------------------------------


def test_anti_wallhack_hides_ghosts_and_impostor_roles() -> None:
    gs = _start_with_players(7)
    sab_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR
    )
    gossip_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.GOSSIP
    )
    crew_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.STANDARD_ORGANIZER
    )
    insp_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.DEANS_INSPECTOR
    )

    # Kill another crew player so there is a ghost.
    victim_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.CLUB_PRESIDENT
    )
    assert gs.kill_player(sab_id, victim_id) is not None

    # Living crew & neutral do not see the ghost, and do not see impostor roles.
    for viewer_id in (crew_id, insp_id):
        snap = gs.get_state_for_player(viewer_id)
        ids = {entry["id"] for entry in snap["players"]}
        assert victim_id not in ids
        sab_entry = next(e for e in snap["players"] if e["id"] == sab_id)
        gossip_entry = next(e for e in snap["players"] if e["id"] == gossip_id)
        assert sab_entry["role"] is None
        assert gossip_entry["role"] is None

    # Saboteur sees other Saboteur faction roles (colporteur).
    snap_sab = gs.get_state_for_player(sab_id)
    gossip_from_sab = next(e for e in snap_sab["players"] if e["id"] == gossip_id)
    assert gossip_from_sab["role"] == "colporteur"
