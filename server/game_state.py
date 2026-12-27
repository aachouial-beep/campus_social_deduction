"""Authoritative server game state for Campus Fest.

Maintains all player positions, zones, roles, bodies, and match phases without
any pygame or networking dependencies. Collision resolution and portal
transitions are delegated to :mod:`server.physics` and :mod:`server.map_loader`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from server.map_loader import DEFAULT_ZONES_DIR, WorldMap, ZoneData
from server.physics import move_and_collide, player_rect_from_center
from shared.constants import (
    Faction,
    GamePhase,
    KILL_COOLDOWN,
    KILL_RANGE,
    PLAYER_SPEED,
    ROLE_FACTION_MAP,
    Role,
)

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
    tasks: list[str] = field(default_factory=list)
    completed_tasks: set[str] = field(default_factory=set)
    kill_cooldown: float = 0.0
    flash_cooldown: float = 0.0
    flashed_timer: float = 0.0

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


class GameState:
    """Authoritative container for a Campus Fest match."""

    def __init__(
        self,
        world_map: WorldMap | None = None,
        default_zone: str = "exterior",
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
        return removed

    def start_game(self) -> bool:
        """Transition from LOBBY to PLAYING and assign initial roles."""
        if self.phase != GamePhase.LOBBY or not self.players:
            return False

        self.phase = GamePhase.PLAYING
        self.bodies.clear()

        zone_id, spawn_x, spawn_y = self._get_default_spawn_coords()
        pids = sorted(self.players.keys())
        saboteur_id = pids[0] if len(pids) >= 2 else None

        for pid in pids:
            pl = self.players[pid]
            pl.zone_id = zone_id
            pl.x = spawn_x
            pl.y = spawn_y
            pl.is_alive = True
            pl.is_ghost = False
            pl.kill_cooldown = 0.0
            pl.flash_cooldown = 0.0
            pl.flashed_timer = 0.0
            pl.completed_tasks.clear()
            pl.role = (
                Role.SABOTEUR if pid == saboteur_id else Role.STANDARD_ORGANIZER
            )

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
        return body

    def update(self, dt: float) -> None:
        """Advance per-tick timers and cooldowns."""
        if dt <= 0.0:
            return
        for pl in self.players.values():
            if pl.kill_cooldown > 0.0:
                pl.kill_cooldown = max(0.0, pl.kill_cooldown - dt)
            if pl.flash_cooldown > 0.0:
                pl.flash_cooldown = max(0.0, pl.flash_cooldown - dt)
            if pl.flashed_timer > 0.0:
                pl.flashed_timer = max(0.0, pl.flashed_timer - dt)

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

            if pl.player_id == player_id:
                visible_role: str | None = str(pl.role)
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

        return {
            "phase": str(self.phase),
            "you": player_id,
            "zone_id": viewer_zone,
            "players": visible_players,
            "bodies": visible_bodies,
        }
