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

    assert gs.players[1].role == Role.SABOTEUR
    assert gs.players[1].tasks == []

    assert len(gs.players[2].tasks) == 3
    assert len(gs.players[3].tasks) == 3
    # No duplicate task_ids per player.
    assert len({t.task_id for t in gs.players[2].tasks}) == 3

    completed, total = gs.get_task_progress()
    assert (completed, total) == (0, 6)

    # Snapshot only includes viewer's own tasks and global task_progress.
    snap_sab = gs.get_snapshot_for_player(1)
    assert snap_sab["tasks"] == []
    assert snap_sab["task_progress"] == {"completed": 0, "total": 6, "ratio": 0.0}

    snap_crew = gs.get_snapshot_for_player(2)
    assert len(snap_crew["tasks"]) == 3
    assert snap_crew["task_progress"]["total"] == 6


def test_complete_task_updates_progress_and_prevents_double_completion() -> None:
    gs = GameState(world_map=_build_task_world())
    gs.add_player(1, "Sab")
    gs.add_player(2, "CrewA")
    gs.add_player(3, "CrewB")
    gs.start_game()
    gs.assign_tasks(tasks_per_player=2)

    assert gs.get_task_progress() == (0, 4)

    # Proximity check rejects living player too far from task_far.
    assert gs.complete_task(2, "task_far") is False
    assert gs.get_task_progress() == (0, 4)

    # Living player within TASK_INTERACT_RADIUS succeeds for task_near.
    assert gs.complete_task(2, "task_near") is True
    assert gs.get_task_progress() == (1, 4)

    # Double-completion is rejected.
    assert gs.complete_task(2, "task_near") is False
    assert gs.get_task_progress() == (1, 4)

    # Impostor cannot complete tasks.
    assert gs.complete_task(1, "task_near") is False


def test_ghost_can_complete_remaining_tasks() -> None:
    gs = GameState(world_map=_build_task_world())
    gs.add_player(1, "Sab")
    gs.add_player(2, "Victim")
    gs.add_player(3, "CrewB")
    gs.add_player(4, "CrewC")
    gs.start_game()
    gs.assign_tasks(tasks_per_player=2)

    # Saboteur kills Victim; Victim becomes a ghost (1 Sab vs 2 Crew -> still PLAYING).
    assert gs.kill_player(1, 2) is not None
    assert gs.players[2].is_alive is False
    assert gs.players[2].is_ghost is True
    assert gs.phase == GamePhase.PLAYING

    # Ghost can complete both of their tasks regardless of distance.
    assert gs.complete_task(2, "task_near") is True
    assert gs.complete_task(2, "task_far") is True
    assert gs.get_task_progress() == (2, 6)


def test_crew_wins_when_all_crew_tasks_completed() -> None:
    gs = GameState(world_map=_build_task_world())
    gs.add_player(1, "Sab")
    gs.add_player(2, "CrewA")
    gs.add_player(3, "CrewB")
    gs.start_game()
    gs.assign_tasks(tasks_per_player=2)

    logic = GameStateLogic(gs)

    # Complete all tasks for CrewA and CrewB (using check_proximity=False for task_far).
    assert gs.complete_task(2, "task_near") is True
    assert gs.complete_task(2, "task_far", check_proximity=False) is True
    assert gs.complete_task(3, "task_far", check_proximity=False) is True
    assert gs.phase == GamePhase.PLAYING

    # Final task completed via logic_interface triggers TASK_COMPLETED + GAME_OVER.
    outputs = logic.handle_action(3, p.make(p.COMPLETE_TASK, task_id="task_near"))
    assert len(outputs) == 2
    assert outputs[0][1]["name"] == "TASK_COMPLETED"
    assert outputs[0][1]["completed"] == 4
    assert outputs[0][1]["total"] == 4
    assert outputs[1] == (None, p.make(p.GAME_OVER, winner="crew"))
    assert gs.phase == GamePhase.GAME_OVER
    assert gs.winner == "crew"
