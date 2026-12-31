"""Authoritative server game state for Campus Fest.

Maintains all player positions, zones, roles, bodies, and match phases without
any pygame or networking dependencies. Collision resolution and portal
transitions are delegated to :mod:`server.physics` and :mod:`server.map_loader`.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from server.combat_voting import (
    compute_vote_tally,
    use_gossip_fake_alert,
    use_photographer_flash,
)
from server.map_loader import DEFAULT_ZONES_DIR, WorldMap, ZoneData
from server.physics import move_and_collide, player_rect_from_center
from shared.constants import (
    CRITICAL_SABOTAGE_DURATION,
    Faction,
    GOSSIP_FAKE_ALERT_QUOTA,
    GamePhase,
    KILL_COOLDOWN,
    KILL_RANGE,
    MIN_PLAYERS_FOR_INSPECTOR,
    PLAYER_SPEED,
    REPORT_RANGE,
    ROLE_FACTION_MAP,
    Role,
)

from shared.task_catalog import SABOTAGE_CATALOG, get_sabotage_repair_points

TASK_INTERACT_RADIUS: float = 60.0
SABOTAGE_COOLDOWN: float = 30.0
SABOTAGE_TIMERS: dict[str, float | None] = {
    kind: defn.timer_sec for kind, defn in SABOTAGE_CATALOG.items()
}
SABOTAGE_TIMERS.update({
    # Legacy aliases kept for backwards compatibility
    "fire_alarm": CRITICAL_SABOTAGE_DURATION,
    "stolen_permit": CRITICAL_SABOTAGE_DURATION,
})
VALID_SABOTAGE_KINDS: frozenset[str] = frozenset(SABOTAGE_TIMERS.keys())

PLAYER_COLORS: tuple[str, ...] = (
    "red",
    "blue",
    "green",
    "yellow",
    "orange",
    "purple",
    "cyan",
    "pink",
    "lime",
    "teal",
)


@dataclass(slots=True)
class TaskState:
    """Per-player task instance with world location and completion state."""

    task_id: str
    zone_id: str
    x: float
    y: float
    completed: bool = False


@dataclass(slots=True)
class PlayerState:
    """Server-authoritative state for a single connected player."""

    player_id: int
    name: str
    zone_id: str
    x: float
    y: float
    role: Role = Role.STANDARD_ORGANIZER
    is_alive: bool = True
    is_ghost: bool = False
    color: str = "red"
    tasks: list[TaskState] = field(default_factory=list)
    kill_cooldown: float = 0.0
    flash_cooldown: float = 0.0
    flashed_timer: float = 0.0
    emergency_meetings_left: int = 1
    fake_alerts_left: int = GOSSIP_FAKE_ALERT_QUOTA
    has_extinguisher: bool = False

    @property
    def faction(self) -> Faction:
        """Return the faction corresponding to this player's role."""
        return ROLE_FACTION_MAP[self.role]


@dataclass(frozen=True, slots=True)
class BodyState:
    """Persistent dead body left in a zone when a player is killed."""

    player_id: int
    zone_id: str
    x: float
    y: float
    color: str = ""


@dataclass(slots=True)
class SabotageState:
    """Active sabotage crisis (timer is None for untimed crises like S1/S3)."""

    kind: str
    timer: float | None = CRITICAL_SABOTAGE_DURATION
    triggered_by: int = 0
    zone_id: str | None = None
    x: float | None = None
    y: float | None = None
    repaired_zones: set[str] = field(default_factory=set)


class GameState:
    """Authoritative container for a Campus Fest match."""

    def __init__(
        self,
        world_map: WorldMap | None = None,
        default_zone: str = "entrance_hall",
        default_spawn: str = "spawn_main",
    ) -> None:
        self.world_map: WorldMap = (
            world_map if world_map is not None else WorldMap(DEFAULT_ZONES_DIR)
        )
        self.zones: dict[str, ZoneData] = self.world_map.zones
        self.default_zone: str = default_zone
        self.default_spawn: str = default_spawn

        self.phase: GamePhase = GamePhase.LOBBY
        self.players: dict[int, PlayerState] = {}
        self.bodies: list[BodyState] = []
        self.votes: dict[int, int | str] = {}
        self.meeting_info: dict | None = None
        self.meeting_count: int = 0
        self.is_first_free_emergency: bool = False
        self.active_sabotage: SabotageState | None = None
        self.sabotage_cooldown: float = 0.0
        self.saboteur_count: int = 1
        self.winner: str | None = None
        self.end_reason: str = ""

    def _get_default_spawn_coords(self) -> tuple[str, float, float]:
        """Resolve the starting zone and (x, y) spawn coordinates."""
        zone_id = self.default_zone
        if zone_id not in self.zones:
            zone_id = next(iter(self.zones))
        zone = self.zones[zone_id]

        if self.default_spawn in zone.spawns:
            sp = zone.spawns[self.default_spawn]
            return zone_id, sp.x, sp.y
        if zone.spawns:
            sp = next(iter(zone.spawns.values()))
            return zone_id, sp.x, sp.y
        return zone_id, zone.width * 0.5, zone.height * 0.5

    def add_player(self, player_id: int, name: str) -> bool:
        """Add a player in the lobby at the default spawn point.

        Returns ``False`` if the match has already started or ``player_id``
        already exists.
        """
        if self.phase != GamePhase.LOBBY or player_id in self.players:
            return False

        zone_id, spawn_x, spawn_y = self._get_default_spawn_coords()
        color = PLAYER_COLORS[(player_id - 1) % len(PLAYER_COLORS)]
        self.players[player_id] = PlayerState(
            player_id=player_id,
            name=name,
            zone_id=zone_id,
            x=spawn_x,
            y=spawn_y,
            color=color,
        )
        return True

    def remove_player(self, player_id: int) -> PlayerState | None:
        """Remove a player and reset to lobby if no players remain."""
        removed = self.players.pop(player_id, None)
        if not self.players:
            self.phase = GamePhase.LOBBY
            self.bodies.clear()
            self.votes.clear()
            self.meeting_info = None
            self.meeting_count = 0
            self.is_first_free_emergency = False
            self.active_sabotage = None
            self.sabotage_cooldown = 0.0
            self.winner = None
        return removed

    def max_saboteurs(self) -> int:
        """Maximum allowed saboteurs given current player count (keeps crew > saboteurs)."""
        n = len(self.players)
        if n < 3:
            return 1
        return max(1, min(3, (n - 1) // 2))

    def set_saboteur_count(self, count: int) -> int:
        """Set configured saboteur count in ``[1, 3]`` (clamped to player count at start)."""
        if isinstance(count, bool) or not isinstance(count, int):
            return self.saboteur_count
        self.saboteur_count = max(1, min(3, count))
        return self.saboteur_count

    def assign_roles(self, rng: random.Random | None = None) -> None:
        """Randomly assign balanced roles across all connected players.

        - Uses ``rng.shuffle`` (or module ``random.shuffle``) so the first
          player/host is never deterministically picked as Saboteur.
        - Honors ``self.saboteur_count`` clamped so crew outnumber saboteurs
          whenever ``len(players) >= 3``.
        - ``inspecteur`` is only included when ``len(players) >= 6``.
        """
        pids = list(self.players.keys())
        n = len(pids)
        if n == 0:
            return
        if n == 1:
            self.players[pids[0]].role = Role.STANDARD_ORGANIZER
            return

        chooser = rng if rng is not None else random
        chooser.shuffle(pids)

        target_sabs = max(1, min(self.saboteur_count, self.max_saboteurs()))
        roles_to_assign: list[Role] = [Role.SABOTEUR]
        if n >= 7:
            roles_to_assign.append(Role.GOSSIP)
        while len(roles_to_assign) < target_sabs:
            roles_to_assign.append(Role.SABOTEUR)

        # Ensure colporteur still appears naturally at 7+ even with 1 saboteur? No, keep balanced with saboteur_count.
        if n >= MIN_PLAYERS_FOR_INSPECTOR and len(roles_to_assign) < n:
            roles_to_assign.append(Role.DEANS_INSPECTOR)
        if n >= 5 and len(roles_to_assign) < n:
            roles_to_assign.append(Role.CLUB_PRESIDENT)
        if n >= 5 and len(roles_to_assign) < n:
            roles_to_assign.append(Role.PHOTOGRAPHER)

        while len(roles_to_assign) < n:
            roles_to_assign.append(Role.STANDARD_ORGANIZER)

        for pid, role in zip(pids, roles_to_assign):
            self.players[pid].role = role

    def start_game(self) -> bool:
        """Transition from LOBBY to PLAYING and assign initial roles & tasks."""
        if self.phase != GamePhase.LOBBY or not self.players:
            return False

        self.phase = GamePhase.PLAYING
        self.bodies.clear()
        self.votes.clear()
        self.meeting_info = None
        self.meeting_count = 0
        self.is_first_free_emergency = False
        self.active_sabotage = None
        self.sabotage_cooldown = 0.0
        self.winner = None

        zone_id, spawn_x, spawn_y = self._get_default_spawn_coords()
        for pl in self.players.values():
            pl.zone_id = zone_id
            pl.x = spawn_x
            pl.y = spawn_y
            pl.is_alive = True
            pl.is_ghost = False
            pl.kill_cooldown = 0.0
            pl.flash_cooldown = 0.0
            pl.flashed_timer = 0.0
            pl.emergency_meetings_left = 1
            pl.fake_alerts_left = GOSSIP_FAKE_ALERT_QUOTA
            pl.tasks.clear()

        self.assign_roles()
        self.assign_tasks()
        return True

    def move_player(
        self, player_id: int, dx: float, dy: float, dt: float
    ) -> bool:
        """Move a player with authoritative collision and portal transitions."""
        player = self.players.get(player_id)
        if player is None or dt <= 0.0:
            return False

        norm = math.hypot(dx, dy)
        if norm > 1.0:
            dx /= norm
            dy /= norm

        step_x = dx * PLAYER_SPEED * dt
        step_y = dy * PLAYER_SPEED * dt

        zone = self.world_map.get_zone(player.zone_id)
        new_x, new_y = move_and_collide(
            player.x,
            player.y,
            step_x,
            step_y,
            zone,
            is_ghost=player.is_ghost,
        )
        player.x = new_x
        player.y = new_y

        player_rect = player_rect_from_center(player.x, player.y)
        transition = self.world_map.check_portal_transition(
            player.zone_id, player_rect
        )
        if transition is not None:
            target_zone, spawn_x, spawn_y = transition
            player.zone_id = target_zone
            player.x = spawn_x
            player.y = spawn_y

        return True

    def find_nearest_kill_target(self, killer_id: int) -> PlayerState | None:
        """Return the closest living non-Saboteur within ``KILL_RANGE`` in the same zone."""
        killer = self.players.get(killer_id)
        if killer is None or not killer.is_alive:
            return None

        best_target: PlayerState | None = None
        best_dist = KILL_RANGE
        for candidate in self.players.values():
            if candidate.player_id == killer_id:
                continue
            if not candidate.is_alive or candidate.zone_id != killer.zone_id:
                continue
            if candidate.faction == Faction.SABOTEURS:
                continue
            dist = math.hypot(candidate.x - killer.x, candidate.y - killer.y)
            if dist <= best_dist:
                best_dist = dist
                best_target = candidate

        return best_target

    def kill_player(
        self,
        killer_id: int,
        target_id: int,
        *,
        enforce_rules: bool = True,
    ) -> BodyState | None:
        """Eliminate ``target_id``, turn them into a ghost, and leave a body.

        When ``enforce_rules`` is ``True`` (default), validates Saboteur role,
        living status, shared zone, ``KILL_RANGE``, and ``kill_cooldown``.
        """
        if killer_id == target_id:
            return None

        killer = self.players.get(killer_id)
        target = self.players.get(target_id)
        if killer is None or target is None:
            return None
        if not killer.is_alive or not target.is_alive:
            return None

        if enforce_rules:
            if killer.faction != Faction.SABOTEURS:
                return None
            if killer.kill_cooldown > 0.0:
                return None
            if killer.zone_id != target.zone_id:
                return None
            dist = math.hypot(target.x - killer.x, target.y - killer.y)
            if dist > KILL_RANGE:
                return None

        target.is_alive = False
        target.is_ghost = True
        killer.kill_cooldown = KILL_COOLDOWN

        body = BodyState(
            player_id=target.player_id,
            zone_id=target.zone_id,
            x=target.x,
            y=target.y,
            color=target.color,
        )
        self.bodies.append(body)

        winner = self.check_win_condition()
        if winner is not None:
            self.phase = GamePhase.GAME_OVER
            self.winner = winner

        return body

    # ------------------------------------------------------------------
    # Social Deduction: Report, Emergency Meeting, Voting & Win Checks
    # ------------------------------------------------------------------

    def report_body(
        self, reporter_id: int, body_player_id: int | None = None
    ) -> bool:
        """Report a dead body in the reporter's current zone to start a meeting."""
        if self.phase != GamePhase.PLAYING:
            return False

        reporter = self.players.get(reporter_id)
        if reporter is None or not reporter.is_alive:
            return False

        target_body: BodyState | None = None
        if body_player_id is not None:
            for body in self.bodies:
                if (
                    body.player_id == body_player_id
                    and body.zone_id == reporter.zone_id
                ):
                    target_body = body
                    break
        else:
            best_dist = REPORT_RANGE
            for body in self.bodies:
                if body.zone_id != reporter.zone_id:
                    continue
                dist = math.hypot(body.x - reporter.x, body.y - reporter.y)
                if dist <= best_dist:
                    best_dist = dist
                    target_body = body

        if target_body is None:
            return False

        self.bodies.clear()
        self.votes.clear()
        self.meeting_count += 1
        self.is_first_free_emergency = False
        self.phase = GamePhase.MEETING
        self.meeting_info = {
            "caller_id": reporter_id,
            "reason": "body",
            "body_player_id": target_body.player_id,
        }
        return True

    def call_emergency_meeting(self, caller_id: int) -> bool:
        """Call an emergency meeting if the caller is alive and has quota left."""
        if self.phase != GamePhase.PLAYING:
            return False
        if (
            self.active_sabotage is not None
            and self.active_sabotage.kind == "comms_down"
        ):
            return False

        caller = self.players.get(caller_id)
        if caller is None or not caller.is_alive:
            return False
        if caller.emergency_meetings_left <= 0:
            return False

        caller.emergency_meetings_left -= 1
        self.bodies.clear()
        self.votes.clear()
        self.is_first_free_emergency = self.meeting_count == 0
        self.meeting_count += 1
        self.phase = GamePhase.MEETING
        self.meeting_info = {
            "caller_id": caller_id,
            "reason": "emergency",
            "body_player_id": None,
        }
        return True

    def cast_vote(self, voter_id: int, target_id: int | str) -> bool:
        """Record a single vote during a meeting for an alive player or ``'skip'``."""
        if self.phase != GamePhase.MEETING:
            return False

        voter = self.players.get(voter_id)
        if voter is None or not voter.is_alive:
            return False
        if voter_id in self.votes:
            return False

        if target_id != "skip":
            if isinstance(target_id, bool) or not isinstance(target_id, int):
                return False
            target = self.players.get(target_id)
            if target is None or not target.is_alive:
                return False

        self.votes[voter_id] = target_id
        return True

    def all_alive_voted(self) -> bool:
        """Return True if every living player has cast a vote in the current meeting."""
        return all(
            pid in self.votes
            for pid, pl in self.players.items()
            if pl.is_alive
        )

    def resolve_votes(self) -> dict:
        """Tally meeting votes, eject plurality winner if not tied/skipped, and resume."""
        if self.phase != GamePhase.MEETING:
            return {"ejected_id": None, "votes": {}, "winner": self.winner}

        counts, ejected_id = compute_vote_tally(self.votes, self.players)
        first_free_emergency = self.is_first_free_emergency

        if ejected_id is not None:
            ejected = self.players[ejected_id]
            ejected.is_alive = False
            ejected.is_ghost = True

        self.votes.clear()
        self.meeting_info = None
        self.is_first_free_emergency = False

        zone_id, spawn_x, spawn_y = self._get_default_spawn_coords()
        for pl in self.players.values():
            if pl.is_alive:
                pl.zone_id = zone_id
                pl.x = spawn_x
                pl.y = spawn_y

        if (
            ejected_id is not None
            and self.players[ejected_id].role == Role.DEANS_INSPECTOR
            and not first_free_emergency
        ):
            self.phase = GamePhase.GAME_OVER
            self.winner = str(Role.DEANS_INSPECTOR)
            return {
                "ejected_id": ejected_id,
                "votes": dict(counts),
                "winner": self.winner,
            }

        winner = self.check_win_condition()
        if winner is not None:
            self.phase = GamePhase.GAME_OVER
            self.winner = winner
        else:
            self.phase = GamePhase.PLAYING

        return {
            "ejected_id": ejected_id,
            "votes": dict(counts),
            "winner": self.winner,
        }

    # ------------------------------------------------------------------
    # Tasks System
    # ------------------------------------------------------------------

    def _gather_task_pool(self) -> list[tuple[str, str, float, float]]:
        """Collect unique in-bounds tasks from loaded zones, with a fallback."""
        seen: set[str] = set()
        pool: list[tuple[str, str, float, float]] = []

        for zone in self.zones.values():
            for tz in zone.tasks:
                cx, cy = tz.rect.center
                if not (0.0 <= cx <= zone.width and 0.0 <= cy <= zone.height):
                    continue
                if tz.task_id in seen:
                    continue
                seen.add(tz.task_id)
                pool.append((tz.task_id, zone.zone_id, cx, cy))

        if not pool:
            zone_id, sx, sy = self._get_default_spawn_coords()
            pool = [
                (f"sample_task_{i}", zone_id, sx, sy)
                for i in range(1, 5)
            ]

        return pool

    def assign_tasks(
        self,
        tasks_per_player: int = 4,
        available_tasks: list[TaskState | tuple[str, str, float, float]] | None = None,
    ) -> None:
        """Assign unique random tasks to all players (Saboteur tasks are fake/optional).

        Samples globally without replacement across all players whenever
        ``len(players) * tasks_per_player <= len(pool)``. Never assigns the
        same task twice to a single player.
        """
        if available_tasks is not None:
            pool: list[tuple[str, str, float, float]] = [
                (t.task_id, t.zone_id, t.x, t.y) if isinstance(t, TaskState) else t
                for t in available_tasks
            ]
        else:
            pool = self._gather_task_pool()

        if not pool or tasks_per_player <= 0:
            for pl in self.players.values():
                pl.tasks = []
            return

        pids = list(self.players.keys())
        count = min(tasks_per_player, len(pool))
        total_needed = len(pids) * count

        if total_needed <= len(pool):
            shuffled = random.sample(pool, total_needed)
            idx = 0
            for pid in pids:
                chosen = shuffled[idx : idx + count]
                idx += count
                self.players[pid].tasks = [
                    TaskState(task_id=tid, zone_id=zid, x=tx, y=ty, completed=False)
                    for tid, zid, tx, ty in chosen
                ]
        else:
            for pid in pids:
                chosen = random.sample(pool, count)
                self.players[pid].tasks = [
                    TaskState(task_id=tid, zone_id=zid, x=tx, y=ty, completed=False)
                    for tid, zid, tx, ty in chosen
                ]

    def complete_task(
        self,
        player_id: int,
        task_id: str,
        *,
        check_proximity: bool = True,
    ) -> bool:
        """Mark ``task_id`` completed for a crew player (living or ghost)."""
        if self.phase != GamePhase.PLAYING:
            return False

        player = self.players.get(player_id)
        if player is None or player.faction == Faction.SABOTEURS:
            return False

        target_task: TaskState | None = None
        for task in player.tasks:
            if task.task_id == task_id:
                target_task = task
                break

        if target_task is None or target_task.completed:
            return False

        if check_proximity and player.is_alive:
            if player.zone_id != target_task.zone_id:
                return False
            dist = math.hypot(target_task.x - player.x, target_task.y - player.y)
            if dist > TASK_INTERACT_RADIUS:
                return False

        target_task.completed = True

        winner = self.check_win_condition()
        if winner is not None:
            self.phase = GamePhase.GAME_OVER
            self.winner = winner

        return True

    def get_task_progress(self) -> tuple[int, int]:
        """Return ``(completed_count, total_crew_tasks)`` across non-Saboteurs."""
        completed = 0
        total = 0
        for pl in self.players.values():
            if pl.faction == Faction.SABOTEURS:
                continue
            total += len(pl.tasks)
            completed += sum(1 for t in pl.tasks if t.completed)
        return completed, total

    def get_task_progress_ratio(self) -> float:
        """Return overall crew task completion ratio in ``[0.0, 1.0]``."""
        completed, total = self.get_task_progress()
        return completed / total if total > 0 else 0.0

    def check_win_condition(self) -> str | None:
        """Return ``'crew'``, ``'impostor'``, or ``None`` based on tasks and living players."""
        if self.phase == GamePhase.LOBBY or not self.players:
            return None

        completed_tasks, total_tasks = self.get_task_progress()
        if total_tasks > 0 and completed_tasks == total_tasks:
            return "crew"

        alive_impostors = sum(
            1
            for pl in self.players.values()
            if pl.is_alive and pl.faction == Faction.SABOTEURS
        )
        alive_crew = sum(
            1
            for pl in self.players.values()
            if pl.is_alive and pl.faction != Faction.SABOTEURS
        )

        if alive_impostors == 0:
            return "crew"
        if alive_impostors >= alive_crew:
            return "impostor"
        return None

    # ------------------------------------------------------------------
    # Sabotage & Abilities
    # ------------------------------------------------------------------

    def trigger_sabotage(
        self,
        player_id: int,
        kind: str,
        *,
        zone_id: str | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> bool:
        """Start a sabotage crisis triggered by an alive Saboteur (30s cooldown after repair)."""
        if self.phase != GamePhase.PLAYING or self.active_sabotage is not None:
            return False
        if self.sabotage_cooldown > 0.0:
            return False
        if not isinstance(kind, str) or kind not in VALID_SABOTAGE_KINDS:
            return False
        player = self.players.get(player_id)
        if player is None or not player.is_alive or player.faction != Faction.SABOTEURS:
            return False

        sab_defn = SABOTAGE_CATALOG.get(kind)
        default_zone = sab_defn.repair_locations[0][0] if sab_defn else player.zone_id
        default_x = sab_defn.repair_locations[0][1] if sab_defn else player.x
        default_y = sab_defn.repair_locations[0][2] if sab_defn else player.y

        self.active_sabotage = SabotageState(
            kind=kind,
            timer=SABOTAGE_TIMERS[kind],
            triggered_by=player_id,
            zone_id=zone_id if zone_id is not None else default_zone,
            x=x if x is not None else default_x,
            y=y if y is not None else default_y,
        )
        return True

    def tick_sabotage(self, dt: float) -> bool:
        """Decrement sabotage timer (or cooldown); trigger impostor victory at 0s."""
        if self.phase != GamePhase.PLAYING or dt <= 0.0:
            return False

        if self.active_sabotage is None:
            if self.sabotage_cooldown > 0.0:
                self.sabotage_cooldown = max(0.0, self.sabotage_cooldown - dt)
            return False

        if self.active_sabotage.timer is None:
            return False

        self.active_sabotage.timer = max(0.0, self.active_sabotage.timer - dt)
        if self.active_sabotage.timer <= 0.0:
            self.phase = GamePhase.GAME_OVER
            self.winner = "saboteurs"
            self.end_reason = "Sabotage timer expired"
            return True
        return False

    def repair_sabotage(
        self,
        player_id: int,
        *,
        check_proximity: bool = True,
        step: str | None = None,
    ) -> bool:
        """Advance or complete the active sabotage crisis for ``player_id``.

        - ``S1`` (``blackout``) and ``S3`` (``comms_down``): clear immediately and
          start the 30s cooldown.
        - ``S2`` (``toxic_gas``): requires both ``cafeteria`` and ``room1_gym``
          valves before clearing.
        - ``S4`` (``fire_print_room``): strict 2-stage flow — Stage 1 picks up
          the extinguisher in ``room6_storage`` (195, 790) without ending ``S4``;
          Stage 2 extinguishes the fire in ``room3_print`` (420, 470) and clears
          ``S4`` completely.
        """
        if self.phase != GamePhase.PLAYING or self.active_sabotage is None:
            return False
        player = self.players.get(player_id)
        if player is None or not player.is_alive:
            return False

        sab = self.active_sabotage
        valid_points = get_sabotage_repair_points(
            sab.kind,
            has_extinguisher=player.has_extinguisher,
        )

        # Match against the player's current valid repair point(s)
        matched_point: dict[str, float | str] | None = None
        if check_proximity:
            for pt in valid_points:
                if player.zone_id == pt["zone"]:
                    if (
                        math.hypot(float(pt["x"]) - player.x, float(pt["y"]) - player.y)
                        <= REPORT_RANGE
                    ):
                        matched_point = pt
                        break
            if matched_point is None:
                return False
        elif valid_points:
            matched_point = valid_points[0]

        # S4: strict 2-stage extinguisher pickup -> extinguish fire
        if sab.kind == "fire_print_room":
            if not player.has_extinguisher:
                if check_proximity and player.zone_id != "room6_storage":
                    return False
                player.has_extinguisher = True
                return True
            if step == "pickup":
                return False
            if check_proximity and player.zone_id != "room3_print":
                return False
            self.active_sabotage = None
            self.sabotage_cooldown = SABOTAGE_COOLDOWN
            for pl in self.players.values():
                pl.has_extinguisher = False
            return True

        # S2: requires both Cafeteria and Gym valves
        if sab.kind == "toxic_gas" and check_proximity:
            if matched_point is not None:
                sab.repaired_zones.add(str(matched_point["zone"]))
            if not {"cafeteria", "room1_gym"}.issubset(sab.repaired_zones):
                return True
            self.active_sabotage = None
            self.sabotage_cooldown = SABOTAGE_COOLDOWN
            return True

        # Single-step sabotages (S1 blackout, S3 comms_down, legacy aliases)
        self.active_sabotage = None
        self.sabotage_cooldown = SABOTAGE_COOLDOWN
        for pl in self.players.values():
            pl.has_extinguisher = False
        return True

    def find_repair_point_for_player(
        self, player_id: int, radius: float = TASK_INTERACT_RADIUS
    ) -> dict[str, float | str] | None:
        """Return the fixed repair point dict if ``player_id`` is within ``radius``."""
        if self.phase != GamePhase.PLAYING or self.active_sabotage is None:
            return None
        player = self.players.get(player_id)
        if player is None or not player.is_alive:
            return None
        pts = get_sabotage_repair_points(
            self.active_sabotage.kind,
            has_extinguisher=player.has_extinguisher,
        )
        for pt in pts:
            if player.zone_id == pt["zone"]:
                if math.hypot(float(pt["x"]) - player.x, float(pt["y"]) - player.y) <= radius:
                    return pt
        return None

    def use_flash(
        self,
        player_id: int,
        dir_x: float = 1.0,
        dir_y: float = 0.0,
    ) -> list[dict] | None:
        """Invoke the Photographer's flash ability."""
        return use_photographer_flash(self, player_id, dir_x=dir_x, dir_y=dir_y)

    def use_fake_alert(
        self, player_id: int, alert_kind: str = "fake_sabotage"
    ) -> dict | None:
        """Invoke the Gossip's fake alert ability."""
        return use_gossip_fake_alert(self, player_id, alert_kind=alert_kind)

    def teleport_ghost(self, player_id: int, target_zone: str) -> bool:
        """Teleport a ghost player to the first spawn point of ``target_zone``."""
        player = self.players.get(player_id)
        if player is None or not player.is_ghost:
            return False
        if target_zone not in self.zones:
            return False

        zone = self.zones[target_zone]
        if zone.spawns:
            sp = next(iter(zone.spawns.values()))
            spawn_x, spawn_y = sp.x, sp.y
        else:
            spawn_x, spawn_y = zone.width * 0.5, zone.height * 0.5

        player.zone_id = target_zone
        player.x = spawn_x
        player.y = spawn_y
        return True

    def update(self, dt: float) -> None:
        """Advance per-tick timers, cooldowns, and active sabotage countdown."""
        if dt <= 0.0:
            return
        for pl in self.players.values():
            if pl.kill_cooldown > 0.0:
                pl.kill_cooldown = max(0.0, pl.kill_cooldown - dt)
            if pl.flash_cooldown > 0.0:
                pl.flash_cooldown = max(0.0, pl.flash_cooldown - dt)
            if pl.flashed_timer > 0.0:
                pl.flashed_timer = max(0.0, pl.flashed_timer - dt)
        self.tick_sabotage(dt)

    def get_snapshot_for_player(self, player_id: int) -> dict:
        """Build a filtered state snapshot safe to send to ``player_id``.

        - Ghosts are hidden from living players.
        - Saboteur roles are hidden from non-Saboteurs.
        - Bodies are filtered to the viewer's current zone.
        """
        viewer = self.players.get(player_id)
        viewer_is_ghost = viewer.is_ghost if viewer is not None else False
        viewer_is_saboteur = (
            viewer.faction == Faction.SABOTEURS if viewer is not None else False
        )
        viewer_zone = (
            viewer.zone_id if viewer is not None else self.default_zone
        )

        visible_players: list[dict] = []
        for pl in self.players.values():
            if pl.is_ghost and not viewer_is_ghost:
                continue

            if self.phase == GamePhase.GAME_OVER or not pl.is_alive:
                visible_role: str | None = str(pl.role)
            elif pl.player_id == player_id:
                visible_role = str(pl.role)
            elif viewer_is_saboteur and pl.faction == Faction.SABOTEURS:
                visible_role = str(pl.role)
            else:
                visible_role = None

            visible_players.append(
                {
                    "id": pl.player_id,
                    "name": pl.name,
                    "zone_id": pl.zone_id,
                    "x": pl.x,
                    "y": pl.y,
                    "is_alive": pl.is_alive,
                    "is_ghost": pl.is_ghost,
                    "color": pl.color,
                    "role": visible_role,
                }
            )

        visible_bodies = [
            {
                "player_id": b.player_id,
                "zone_id": b.zone_id,
                "x": b.x,
                "y": b.y,
                "color": b.color,
            }
            for b in self.bodies
            if b.zone_id == viewer_zone
        ]

        comms_down = (
            self.active_sabotage is not None
            and self.active_sabotage.kind == "comms_down"
            and not viewer_is_saboteur
        )
        completed_count, total_count = self.get_task_progress()
        own_tasks = (
            []
            if comms_down or viewer is None
            else [
                {
                    "task_id": t.task_id,
                    "zone_id": t.zone_id,
                    "x": t.x,
                    "y": t.y,
                    "completed": t.completed,
                }
                for t in viewer.tasks
            ]
        )

        viewer_has_ext = viewer.has_extinguisher if viewer is not None else False
        active_sab_payload: dict | None = None
        if self.active_sabotage is not None:
            sab_kind = self.active_sabotage.kind
            sab_defn = SABOTAGE_CATALOG.get(sab_kind)
            repair_points = get_sabotage_repair_points(
                sab_kind,
                has_extinguisher=viewer_has_ext,
            )
            active_sab_payload = {
                "id": sab_defn.sabotage_id if sab_defn else sab_kind,
                "sabotage_id": sab_defn.sabotage_id if sab_defn else None,
                "kind": sab_kind,
                "title": sab_defn.title if sab_defn else sab_kind,
                "location_label": sab_defn.location_label if sab_defn else "",
                "timer": self.active_sabotage.timer,
                "zone_id": self.active_sabotage.zone_id,
                "x": self.active_sabotage.x,
                "y": self.active_sabotage.y,
                "has_extinguisher": viewer_has_ext,
                "repair_points": repair_points,
                "repaired_zones": sorted(self.active_sabotage.repaired_zones),
            }

        return {
            "phase": str(self.phase),
            "you": player_id,
            "zone_id": viewer_zone,
            "players": visible_players,
            "bodies": visible_bodies,
            "tasks": own_tasks,
            "task_progress": (
                {"completed": 0, "total": 0, "ratio": 0.0, "hidden": True}
                if comms_down
                else {
                    "completed": completed_count,
                    "total": total_count,
                    "ratio": (completed_count / total_count if total_count > 0 else 0.0),
                }
            ),
            "sabotage": active_sab_payload,
            "active_sabotage": active_sab_payload,
            "sabotage_cooldown": self.sabotage_cooldown,
            "winner": self.winner,
        }

    def get_delta_for_player(
        self, player_id: int, last_snapshot: dict | None
    ) -> dict:
        """Return only fields/entities changed since ``last_snapshot`` (anti-wallhack safe)."""
        current = self.get_snapshot_for_player(player_id)
        if last_snapshot is None:
            return {"full": True, **current}

        delta: dict = {"full": False, "you": player_id}

        prev_players = {
            pl["id"]: pl for pl in last_snapshot.get("players", [])
        }
        curr_players = {pl["id"]: pl for pl in current["players"]}

        changed_players = [
            pl
            for pid, pl in curr_players.items()
            if prev_players.get(pid) != pl
        ]
        removed_ids = sorted(set(prev_players.keys()) - set(curr_players.keys()))

        if changed_players:
            delta["players"] = changed_players
        if removed_ids:
            delta["removed_player_ids"] = removed_ids

        for key in ("phase", "zone_id", "bodies", "tasks", "task_progress", "sabotage", "winner"):
            if current.get(key) != last_snapshot.get(key):
                delta[key] = current.get(key)

        return delta

    def get_state_for_player(self, player_id: int) -> dict:
        """Alias for :meth:`get_snapshot_for_player`."""
        return self.get_snapshot_for_player(player_id)
