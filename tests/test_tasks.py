"""Unit tests for the Tasks System in GameState and logic_interface."""

from __future__ import annotations

from server.game_state import GameState
from server.logic_interface import GameStateLogic
from server.map_loader import (
    DEFAULT_ZONES_DIR,
    Rect,
    SpawnPoint,
    TaskZone,
    WorldMap,
    ZoneData,
)
from shared import protocol as p
from shared.constants import GamePhase, Role


def _build_task_world() -> WorldMap:
    wm = WorldMap(zones_dir=None)
    wm.zones["entrance_hall"] = ZoneData(
        zone_id="entrance_hall",
        width=500.0,
        height=500.0,
        tile_width=24,
        tile_height=24,
        spawns={"spawn_main": SpawnPoint(name="spawn_main", x=100.0, y=100.0)},
        tasks=[
            TaskZone(
                task_id="task_near",
                task_type="solo",
                rect=Rect(x=90.0, y=90.0, width=20.0, height=20.0),
            ),
            TaskZone(
                task_id="task_far",
                task_type="solo",
                rect=Rect(x=400.0, y=400.0, width=20.0, height=20.0),
            ),
        ],
    )
    return wm


def test_task_assignment_gives_tasks_to_crew_and_skips_impostors() -> None:
    gs = GameState(world_map=WorldMap(DEFAULT_ZONES_DIR))
    gs.add_player(1, "Sab")
    gs.add_player(2, "CrewA")
    gs.add_player(3, "CrewB")
    gs.start_game()

    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    crew_ids = [pid for pid in gs.players if pid != sab_id]

    assert len(gs.players[sab_id].tasks) == 4
    assert len(gs.players[crew_ids[0]].tasks) == 4
    assert len(gs.players[crew_ids[1]].tasks) == 4

    # Globally unique across all 3 players (3 * 4 = 12 <= 28 tasks in pool).
    all_ids = [t.task_id for pl in gs.players.values() for t in pl.tasks]
    assert len(set(all_ids)) == 12

    completed, total = gs.get_task_progress()
    assert (completed, total) == (0, 8)

    # Snapshot only includes viewer's own tasks and global crew task_progress.
    snap_sab = gs.get_snapshot_for_player(sab_id)
    assert len(snap_sab["tasks"]) == 4
    assert snap_sab["task_progress"] == {"completed": 0, "total": 8, "ratio": 0.0}

    snap_crew = gs.get_snapshot_for_player(crew_ids[0])
    assert len(snap_crew["tasks"]) == 4
    assert snap_crew["task_progress"]["total"] == 8


def test_complete_task_updates_progress_and_prevents_double_completion() -> None:
    gs = GameState(world_map=_build_task_world())
    gs.add_player(1, "Sab")
    gs.add_player(2, "CrewA")
    gs.add_player(3, "CrewB")
    gs.start_game()
    gs.assign_tasks(tasks_per_player=2)

    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    crew_id = next(pid for pid in gs.players if pid != sab_id)

    assert gs.get_task_progress() == (0, 4)

    # Proximity check rejects living player too far from task_far.
    assert gs.complete_task(crew_id, "task_far") is False
    assert gs.get_task_progress() == (0, 4)

    # Living player within TASK_INTERACT_RADIUS succeeds for task_near.
    assert gs.complete_task(crew_id, "task_near") is True
    assert gs.get_task_progress() == (1, 4)

    # Double-completion is rejected.
    assert gs.complete_task(crew_id, "task_near") is False
    assert gs.get_task_progress() == (1, 4)

    # Impostor cannot complete tasks.
    assert gs.complete_task(sab_id, "task_near") is False


def test_ghost_can_complete_remaining_tasks() -> None:
    gs = GameState(world_map=_build_task_world())
    gs.add_player(1, "Sab")
    gs.add_player(2, "Victim")
    gs.add_player(3, "CrewB")
    gs.add_player(4, "CrewC")
    gs.start_game()
    gs.assign_tasks(tasks_per_player=2)

    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    victim_id = next(pid for pid in gs.players if pid != sab_id)

    # Saboteur kills Victim; Victim becomes a ghost (1 Sab vs 2 Crew -> still PLAYING).
    assert gs.kill_player(sab_id, victim_id) is not None
    assert gs.players[victim_id].is_alive is False
    assert gs.players[victim_id].is_ghost is True
    assert gs.phase == GamePhase.PLAYING

    # Ghost can complete both of their tasks regardless of distance.
    assert gs.complete_task(victim_id, "task_near") is True
    assert gs.complete_task(victim_id, "task_far") is True
    assert gs.get_task_progress() == (2, 6)


def test_crew_wins_when_all_crew_tasks_completed() -> None:
    gs = GameState(world_map=_build_task_world())
    gs.add_player(1, "Sab")
    gs.add_player(2, "CrewA")
    gs.add_player(3, "CrewB")
    gs.start_game()
    gs.assign_tasks(tasks_per_player=2)

    logic = GameStateLogic(gs)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    c1, c2 = [pid for pid in gs.players if pid != sab_id]

    # Complete all tasks for Crew (using check_proximity=False for task_far).
    assert gs.complete_task(c1, "task_near") is True
    assert gs.complete_task(c1, "task_far", check_proximity=False) is True
    assert gs.complete_task(c2, "task_far", check_proximity=False) is True
    assert gs.phase == GamePhase.PLAYING

    # Final task completed via logic_interface triggers TASK_COMPLETED + GAME_OVER.
    outputs = logic.handle_action(c2, p.make(p.COMPLETE_TASK, task_id="task_near"))
    assert len(outputs) == 2
    assert outputs[0][1]["name"] == "TASK_COMPLETED"
    assert outputs[0][1]["completed"] == 4
    assert outputs[0][1]["total"] == 4
    assert outputs[1] == (None, p.make(p.GAME_OVER, winner="crew"))
    assert gs.phase == GamePhase.GAME_OVER
    assert gs.winner == "crew"


def test_four_players_get_disjoint_tasks_zero_overlap() -> None:
    gs = GameState(world_map=WorldMap(DEFAULT_ZONES_DIR))
    for pid in range(1, 5):
        gs.add_player(pid, f"P{pid}")
    gs.start_game()

    seen: set[str] = set()
    for pid, pl in gs.players.items():
        ids = {t.task_id for t in pl.tasks}
        assert len(ids) == 4, f"Player {pid} did not receive 4 unique tasks"
        assert seen.isdisjoint(ids), f"Player {pid} shares tasks with another player!"
        seen.update(ids)
    assert len(seen) == 16
