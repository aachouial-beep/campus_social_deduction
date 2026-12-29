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
    # Player 1 is Saboteur, kills Player 2 in exterior.
    body = gs.kill_player(1, 2)
    assert body is not None

    # Ghost (victim) cannot report.
    assert gs.report_body(2) is False
    assert gs.phase == GamePhase.PLAYING

    # Player in a different zone cannot report.
    gs.players[3].zone_id = "library"
    assert gs.report_body(3) is False
    assert gs.report_body(3, body_player_id=2) is False
    assert gs.phase == GamePhase.PLAYING

    # Alive player in the same zone within REPORT_RANGE triggers meeting.
    assert gs.report_body(4) is True
    assert gs.phase == GamePhase.MEETING
    assert gs.meeting_info == {
        "caller_id": 4,
        "reason": "body",
        "body_player_id": 2,
    }
    assert gs.bodies == []


# ---------------------------------------------------------------------------
# 2. Voting, Ejection, Ties & Skip Tests
# ---------------------------------------------------------------------------


def test_voting_ejects_plurality_target_and_turns_into_ghost() -> None:
    gs = _setup_match(5)
    # Player 1 is Saboteur; move everyone away then call emergency meeting.
    gs.players[3].zone_id = "library"
    assert gs.call_emergency_meeting(3) is True
    assert gs.phase == GamePhase.MEETING

    # Alive players: 1, 2, 3, 4, 5. Plurality votes for Player 4 (not impostor).
    assert gs.cast_vote(1, 4) is True
    assert gs.cast_vote(2, 4) is True
    assert gs.cast_vote(3, 4) is True
    assert gs.cast_vote(4, "skip") is True
    assert gs.cast_vote(5, 1) is True
    # Double vote rejected.
    assert gs.cast_vote(1, 2) is False

    result = gs.resolve_votes()
    assert result["ejected_id"] == 4
    assert result["winner"] is None
    assert gs.players[4].is_alive is False
    assert gs.players[4].is_ghost is True
    assert gs.phase == GamePhase.PLAYING

    # Alive players teleported back to entrance_hall spawn.
    spawn = gs.zones["entrance_hall"].spawns["spawn_main"]
    assert gs.players[3].zone_id == "entrance_hall"
    assert (gs.players[3].x, gs.players[3].y) == (spawn.x, spawn.y)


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
    assert gs.players[1].role == Role.SABOTEUR

    assert gs.call_emergency_meeting(2) is True
    gs.cast_vote(1, "skip")
    gs.cast_vote(2, 1)
    gs.cast_vote(3, 1)
    gs.cast_vote(4, 1)

    res = gs.resolve_votes()
    assert res["ejected_id"] == 1
    assert res["winner"] == "crew"
    assert gs.winner == "crew"
    assert gs.phase == GamePhase.GAME_OVER
    assert gs.check_win_condition() == "crew"


def test_impostor_wins_when_alive_impostors_equal_alive_crew() -> None:
    gs = _setup_match(3)
    # 1 Saboteur (pid 1) vs 2 Crew (pids 2, 3). Killing 1 crew leaves 1 vs 1.
    body = gs.kill_player(1, 2)
    assert body is not None
    assert gs.check_win_condition() == "impostor"
    assert gs.winner == "impostor"
    assert gs.phase == GamePhase.GAME_OVER


def test_logic_interface_social_deduction_flow() -> None:
    gs = _setup_match(3)
    logic = GameStateLogic(gs)

    # Emergency meeting -> all vote out Saboteur (pid 1) -> VOTE_RESULT + GAME_OVER.
    meeting_out = logic.handle_action(2, p.make(p.EMERGENCY_MEETING))
    assert meeting_out == [(None, p.make(p.MEETING_STARTED, caller=2, reason="emergency"))]

    assert logic.handle_action(1, p.make(p.CAST_VOTE, target=None)) == []
    assert logic.handle_action(2, p.make(p.CAST_VOTE, target=1)) == []
    final_out = logic.handle_action(3, p.make(p.CAST_VOTE, target=1))
    assert final_out == [
        (None, p.make(p.VOTE_RESULT, ejected=1)),
        (None, p.make(p.GAME_OVER, winner="crew")),
    ]
