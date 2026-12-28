"""Role abilities, combat helpers, and weighted vote tallying for Campus Fest.

Zero pygame or networking dependencies. Operates directly on GameState and
PlayerState instances.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from shared.constants import (
    FOV_RADIUS_NORMAL,
    GamePhase,
    PHOTOGRAPHER_FLASH_COOLDOWN,
    PHOTOGRAPHER_FLASH_DURATION,
    Role,
)

if TYPE_CHECKING:
    from server.game_state import GameState, PlayerState


def compute_vote_tally(
    votes: dict[int, int | str],
    players: dict[int, PlayerState],
) -> tuple[dict[int | str, int], int | None]:
    """Tally living votes (``president_club`` has weight 2) and return ``(counts, ejected_id)``.

    Returns ``ejected_id = None`` on ties, when no votes are cast, or when
    ``'skip'`` ties or beats the highest-voted player.
    """
    counts: dict[int | str, int] = {}
    for voter_id, target_id in votes.items():
        voter = players.get(voter_id)
        if voter is None or not voter.is_alive:
            continue
        weight = 2 if voter.role == Role.CLUB_PRESIDENT else 1
        counts[target_id] = counts.get(target_id, 0) + weight

    skip_votes = counts.get("skip", 0)
    player_counts = {k: v for k, v in counts.items() if isinstance(k, int)}
    max_votes = max(player_counts.values(), default=0)
    top_candidates = [
        pid for pid, count in player_counts.items() if count == max_votes
    ]

    ejected_id: int | None = None
    if len(top_candidates) == 1 and max_votes > skip_votes:
        ejected_id = top_candidates[0]

    return counts, ejected_id


def use_photographer_flash(
    state: GameState,
    player_id: int,
    dir_x: float = 1.0,
    dir_y: float = 0.0,
    cone_range: float = FOV_RADIUS_NORMAL,
    half_angle_cos: float = 0.5,
) -> list[dict] | None:
    """Trigger the Photographer's directional camera flash.

    Returns a list of ``{"id": int, "name": str}`` for living players caught
    in the cone within the same zone, or ``None`` if unusable/on cooldown.
    """
    if state.phase != GamePhase.PLAYING:
        return None

    caster = state.players.get(player_id)
    if caster is None or not caster.is_alive or caster.role != Role.PHOTOGRAPHER:
        return None
    if caster.flash_cooldown > 0.0:
        return None

    norm = math.hypot(dir_x, dir_y)
    if norm <= 1e-6:
        dir_x, dir_y = 1.0, 0.0
    else:
        dir_x /= norm
        dir_y /= norm

    caster.flash_cooldown = PHOTOGRAPHER_FLASH_COOLDOWN

    revealed: list[dict] = []
    for target in state.players.values():
        if target.player_id == player_id or not target.is_alive:
            continue
        if target.zone_id != caster.zone_id:
            continue

        vx = target.x - caster.x
        vy = target.y - caster.y
        dist = math.hypot(vx, vy)
        if dist > cone_range:
            continue
        if dist > 1e-6:
            dot = (vx / dist) * dir_x + (vy / dist) * dir_y
            if dot < half_angle_cos:
                continue

        target.flashed_timer = PHOTOGRAPHER_FLASH_DURATION
        revealed.append({"id": target.player_id, "name": target.name})

    return revealed


def use_gossip_fake_alert(
    state: GameState,
    player_id: int,
    alert_kind: str = "fake_sabotage",
) -> dict | None:
    """Trigger a fake alert as the Gossip (``colporteur``), up to quota."""
    if state.phase != GamePhase.PLAYING:
        return None

    caster = state.players.get(player_id)
    if caster is None or not caster.is_alive or caster.role != Role.GOSSIP:
        return None
    if caster.fake_alerts_left <= 0:
        return None

    caster.fake_alerts_left -= 1
    return {
        "caller_id": player_id,
        "kind": alert_kind,
        "remaining": caster.fake_alerts_left,
    }
