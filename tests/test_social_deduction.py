"""Unit tests for Social Deduction mechanics: report, meetings, voting, win checks."""

from __future__ import annotations

from server.game_state import GameState
from server.logic_interface import GameStateLogic
from server.map_loader import Portal, Rect, SpawnPoint, WorldMap, ZoneData
from shared import protocol as p
from shared.constants import GamePhase, Role


def _build_test_world() -> WorldMap:
    wm = WorldMap(zones_dir=None)
    wm.zones["entrance_hall"] = ZoneData(
        zone_id="entrance_hall",
        width=400.0,
        height=400.0,
        tile_width=24,
        tile_height=24,
        spawns={"spawn_main": SpawnPoint(name="spawn_main", x=100.0, y=100.0)},
        portals=[
            Portal(
                rect=Rect(x=200.0, y=200.0, width=40.0, height=40.0),
                target_zone="library",
                target_spawn="from_entrance_hall",
                name="to_library",
            )
        ],
    )
    wm.zones["library"] = ZoneData(
        zone_id="library",
        width=400.0,
        height=400.0,
        tile_width=24,
        tile_height=24,
        spawns={"from_entrance_hall": SpawnPoint(name="from_entrance_hall", x=50.0, y=50.0)},
    )
    return wm


def _setup_match(num_players: int = 4) -> GameState:
    gs = GameState(world_map=_build_test_world())
    for pid in range(1, num_players + 1):
        gs.add_player(pid, f"P{pid}")
    gs.start_game()
    return gs


# ---------------------------------------------------------------------------
# 1. Report Body & Emergency Meeting Tests
# ---------------------------------------------------------------------------


def test_report_body_same_zone_triggers_meeting_and_fails_otherwise() -> None:
    gs = _setup_match(4)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    victim_id, far_id, reporter_id = [pid for pid in gs.players if pid != sab_id]

    body = gs.kill_player(sab_id, victim_id)
    assert body is not None

    # Ghost (victim) cannot report.
    assert gs.report_body(victim_id) is False
    assert gs.phase == GamePhase.PLAYING

    # Player in a different zone cannot report.
    gs.players[far_id].zone_id = "library"
    assert gs.report_body(far_id) is False
    assert gs.report_body(far_id, body_player_id=victim_id) is False
    assert gs.phase == GamePhase.PLAYING

    # Alive player in the same zone within REPORT_RANGE triggers meeting.
    assert gs.report_body(reporter_id) is True
    assert gs.phase == GamePhase.MEETING
    assert gs.meeting_info == {
        "caller_id": reporter_id,
        "reason": "body",
        "body_player_id": victim_id,
    }
    assert gs.bodies == []


# ---------------------------------------------------------------------------
# 2. Voting, Ejection, Ties & Skip Tests
# ---------------------------------------------------------------------------


def test_voting_ejects_plurality_target_and_turns_into_ghost() -> None:
    gs = _setup_match(5)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    crew_ids = [pid for pid in gs.players if pid != sab_id]
    victim_id, caller_id, other_a, other_b = crew_ids

    gs.players[caller_id].zone_id = "library"
    assert gs.call_emergency_meeting(caller_id) is True
    assert gs.phase == GamePhase.MEETING

    # Plurality votes for a non-Saboteur player.
    assert gs.cast_vote(sab_id, victim_id) is True
    assert gs.cast_vote(caller_id, victim_id) is True
    assert gs.cast_vote(other_a, victim_id) is True
    assert gs.cast_vote(victim_id, "skip") is True
    assert gs.cast_vote(other_b, sab_id) is True
    # Double vote rejected.
    assert gs.cast_vote(sab_id, other_a) is False

    result = gs.resolve_votes()
    assert result["ejected_id"] == victim_id
    assert result["winner"] is None
    assert gs.players[victim_id].is_alive is False
    assert gs.players[victim_id].is_ghost is True
    assert gs.phase == GamePhase.PLAYING

    # Alive players teleported back to entrance_hall spawn.
    spawn = gs.zones["entrance_hall"].spawns["spawn_main"]
    assert gs.players[caller_id].zone_id == "entrance_hall"
    assert (gs.players[caller_id].x, gs.players[caller_id].y) == (spawn.x, spawn.y)


def test_vote_tie_and_skip_cause_no_ejection_and_resume_playing() -> None:
    gs = _setup_match(4)
    assert gs.call_emergency_meeting(2) is True

    # Tie: 2 votes for player 1, 2 votes for player 3.
    assert gs.cast_vote(1, 3) is True
    assert gs.cast_vote(2, 1) is True
    assert gs.cast_vote(3, 1) is True
    assert gs.cast_vote(4, 3) is True

    tie_res = gs.resolve_votes()
    assert tie_res["ejected_id"] is None
    assert gs.phase == GamePhase.PLAYING
    assert all(pl.is_alive for pl in gs.players.values())

    # Skip wins: 2 skips vs 1 vote for player 1 vs 1 vote for player 3.
    assert gs.call_emergency_meeting(3) is True
    assert gs.cast_vote(1, "skip") is True
    assert gs.cast_vote(2, "skip") is True
    assert gs.cast_vote(3, 1) is True
    assert gs.cast_vote(4, 3) is True

    skip_res = gs.resolve_votes()
    assert skip_res["ejected_id"] is None
    assert gs.phase == GamePhase.PLAYING
    assert all(pl.is_alive for pl in gs.players.values())


# ---------------------------------------------------------------------------
# 3. Win Condition Tests
# ---------------------------------------------------------------------------


def test_crew_wins_when_last_impostor_ejected() -> None:
    gs = _setup_match(4)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    voters = [pid for pid in gs.players if pid != sab_id]

    assert gs.call_emergency_meeting(voters[0]) is True
    gs.cast_vote(sab_id, "skip")
    for vid in voters:
        gs.cast_vote(vid, sab_id)

    res = gs.resolve_votes()
    assert res["ejected_id"] == sab_id
    assert res["winner"] == "crew"
    assert gs.winner == "crew"
    assert gs.phase == GamePhase.GAME_OVER
    assert gs.check_win_condition() == "crew"


def test_impostor_wins_when_alive_impostors_equal_alive_crew() -> None:
    gs = _setup_match(3)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    victim_id = next(pid for pid in gs.players if pid != sab_id)
    # 1 Saboteur vs 2 Crew. Killing 1 crew leaves 1 vs 1.
    body = gs.kill_player(sab_id, victim_id)
    assert body is not None
    assert gs.check_win_condition() == "impostor"
    assert gs.winner == "impostor"
    assert gs.phase == GamePhase.GAME_OVER


def test_logic_interface_social_deduction_flow() -> None:
    gs = _setup_match(3)
    logic = GameStateLogic(gs)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    v1, v2 = [pid for pid in gs.players if pid != sab_id]

    # Emergency meeting -> all vote out Saboteur -> VOTE_RESULT + GAME_OVER.
    meeting_out = logic.handle_action(v1, p.make(p.EMERGENCY_MEETING))
    assert meeting_out == [(None, p.make(p.MEETING_STARTED, caller=v1, reason="emergency"))]

    assert logic.handle_action(sab_id, p.make(p.CAST_VOTE, target=None)) == []
    assert logic.handle_action(v1, p.make(p.CAST_VOTE, target=sab_id)) == []
    final_out = logic.handle_action(v2, p.make(p.CAST_VOTE, target=sab_id))
    assert final_out == [
        (None, p.make(p.VOTE_RESULT, ejected=sab_id)),
        (None, p.make(p.GAME_OVER, winner="crew")),
    ]
