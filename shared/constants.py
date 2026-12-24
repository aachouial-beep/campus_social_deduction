"""Shared game constants, simulation parameters, and enums for Campus Fest.

This module is shared between the authoritative server and the Pygame client.
It has zero dependencies on pygame, networking, or I/O libraries.

NOTE (Team Contract):
    Modifying constants or enum values here affects both client and server.
    Always notify the team and update project documentation before changing
    any values in this file.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final


# =============================================================================
# Simulation & Physics Constants
# =============================================================================

TICK_RATE: Final[int] = 30
"""Authoritative server simulation tick rate in Hz."""

DT: Final[float] = 1.0 / TICK_RATE
"""Fixed simulation timestep in seconds (1/30 s)."""

PLAYER_SPEED: Final[float] = 200.0
"""Base player movement speed in pixels per second."""

PLAYER_HITBOX_WIDTH: Final[int] = 28
"""Player AABB collision hitbox width in pixels."""

PLAYER_HITBOX_HEIGHT: Final[int] = 28
"""Player AABB collision hitbox height in pixels."""

PLAYER_HITBOX_SIZE: Final[tuple[int, int]] = (
    PLAYER_HITBOX_WIDTH,
    PLAYER_HITBOX_HEIGHT,
)
"""Player AABB collision hitbox dimensions (width, height) in pixels."""


# =============================================================================
# Vision & Range Constants (pixels)
# =============================================================================

FOV_RADIUS_NORMAL: Final[float] = 280.0
"""Player field-of-view radius in pixels under normal lighting."""

FOV_RADIUS_BLACKOUT: Final[float] = 110.0
"""Reduced player field-of-view radius in pixels during a blackout sabotage."""

KILL_RANGE: Final[float] = 65.0
"""Maximum center-to-center distance in pixels for a Saboteur kill."""

REPORT_RANGE: Final[float] = 80.0
"""Maximum distance in pixels to report a body or interact with a task."""


# =============================================================================
# Timers, Cooldowns & Quotas
# =============================================================================

KILL_COOLDOWN: Final[float] = 25.0
"""Cooldown in seconds between Saboteur kills (GDD range: 25-30s)."""

CRITICAL_SABOTAGE_DURATION: Final[float] = 45.0
"""Countdown in seconds before an unresolved critical sabotage causes Saboteur victory."""

PHOTOGRAPHER_FLASH_DURATION: Final[float] = 2.0
"""Duration in seconds of the Photographer's camera flash stun/reveal."""

PHOTOGRAPHER_FLASH_COOLDOWN: Final[float] = 30.0
"""Cooldown in seconds between uses of the Photographer's flash ability."""

GOSSIP_FAKE_ALERT_QUOTA: Final[int] = 2
"""Maximum number of fake alerts the Gossip can trigger per match."""

COOP_TASK_TIMEOUT: Final[float] = 15.0
"""Maximum time in seconds allowed for players to synchronize on a co-op task."""

MIN_PLAYERS_FOR_INSPECTOR: Final[int] = 6
"""Minimum player count required to activate the Dean's Inspector (Spy) role."""


# =============================================================================
# Enums
# =============================================================================


class Faction(StrEnum):
    """The three factions in Campus Fest."""

    ORGANIZERS = "organizers"
    SABOTEURS = "saboteurs"
    NEUTRAL = "neutral"


class Role(StrEnum):
    """The six asymmetric player roles in Campus Fest."""

    STANDARD_ORGANIZER = "standard_organizer"
    CLUB_PRESIDENT = "club_president"
    PHOTOGRAPHER = "photographer"
    SABOTEUR = "saboteur"
    GOSSIP = "gossip"
    DEANS_INSPECTOR = "deans_inspector"


class GamePhase(StrEnum):
    """High-level states of a Campus Fest match."""

    LOBBY = "lobby"
    PLAYING = "playing"
    MEETING = "meeting"
    GAME_OVER = "game_over"


ROLE_FACTION_MAP: Final[dict[Role, Faction]] = {
    Role.STANDARD_ORGANIZER: Faction.ORGANIZERS,
    Role.CLUB_PRESIDENT: Faction.ORGANIZERS,
    Role.PHOTOGRAPHER: Faction.ORGANIZERS,
    Role.SABOTEUR: Faction.SABOTEURS,
    Role.GOSSIP: Faction.SABOTEURS,
    Role.DEANS_INSPECTOR: Faction.NEUTRAL,
}
"""Canonical mapping from each Role to its Faction."""
