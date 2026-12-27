"""Contrat entre le réseau (Hemici) et la logique de jeu (Chouial).

StubLogic est une logique PROVISOIRE (pas de murs, pas de rôles) qui permet de
tester le réseau. Au jalon 1, remplacer `create_logic` pour renvoyer un
adaptateur autour de game_state.py / combat_voting.py.

Une "sortie" est un couple (destinataire, message) ; destinataire=None => tous.
"""
import math

from server.game_state import GameState
from shared import protocol as p

STUB_SPEED = 180.0  # px/s : à remplacer par shared/constants.py
STUB_WIDTH, STUB_HEIGHT = 1600.0, 1200.0


def apply_movement(x, y, dx, dy, dt):
    """Déplacement déterministe, utilisé par le serveur ET la prédiction client.

    À remplacer par la fonction de collision AABB de Chouial (même signature).
    """
    norm = math.hypot(dx, dy)
    if norm > 1:
        dx, dy = dx / norm, dy / norm
    x = min(max(x + dx * STUB_SPEED * dt, 0.0), STUB_WIDTH)
    y = min(max(y + dy * STUB_SPEED * dt, 0.0), STUB_HEIGHT)
    return x, y


class GameLogic:
    """Méthodes que le serveur appelle."""

    def add_player(self, pid: int, name: str) -> bool: raise NotImplementedError
    def remove_player(self, pid: int) -> list: raise NotImplementedError
    def start_game(self, pid: int) -> list: raise NotImplementedError
    def apply_move(self, pid: int, dx: float, dy: float, dt: float) -> None: raise NotImplementedError
    def handle_action(self, pid: int, msg: dict) -> list: raise NotImplementedError
    def update(self, dt: float) -> list: raise NotImplementedError
    def get_state_for_player(self, pid: int) -> dict: raise NotImplementedError
    def can_cooperate(self, pid: int, task_id: str) -> bool: raise NotImplementedError


class StubLogic(GameLogic):
    def __init__(self):
        self.players = {}
        self.started = False

    def add_player(self, pid, name):
        if self.started:
            return False
        self.players[pid] = {"name": name, "x": 100.0 + 40 * (pid % 20), "y": 100.0, "alive": True}
        return True

    def remove_player(self, pid):
        self.players.pop(pid, None)
        if not self.players:
            self.started = False
        return []

    def start_game(self, pid):
        if self.started:
            return []
        self.started = True
        return [(None, p.make(p.GAME_STARTED))]

    def apply_move(self, pid, dx, dy, dt):
        pl = self.players.get(pid)
        if pl:
            pl["x"], pl["y"] = apply_movement(pl["x"], pl["y"], dx, dy, dt)

    def handle_action(self, pid, msg):
        if msg["type"] == p.CHAT_MSG:
            text = msg["text"].strip()[:200]
            return [(None, p.make(p.CHAT_MSG, sender=pid, text=text))] if text else []
        return [(pid, p.make(p.EVENT, name="NOT_IMPLEMENTED", action=msg["type"]))]

    def update(self, dt):
        return []

    def get_state_for_player(self, pid):
        return {"players": [{"id": i, "x": pl["x"], "y": pl["y"]} for i, pl in self.players.items()]}

    def can_cooperate(self, pid, task_id):
        return pid in self.players and self.players[pid]["alive"]


class GameStateLogic(GameLogic):
    """Adaptateur reliant le serveur réseau à :class:`server.game_state.GameState`."""

    def __init__(self, state: GameState | None = None):
        self.state = state if state is not None else GameState()

    def add_player(self, pid: int, name: str) -> bool:
        return self.state.add_player(pid, name)

    def remove_player(self, pid: int) -> list:
        self.state.remove_player(pid)
        return []

    def start_game(self, pid: int) -> list:
        if not self.state.start_game():
            return []
        return [(None, p.make(p.GAME_STARTED))]

    def apply_move(self, pid: int, dx: float, dy: float, dt: float) -> None:
        self.state.move_player(pid, dx, dy, dt)

    def handle_action(self, pid: int, msg: dict) -> list:
        kind = msg["type"]
        if kind == p.CHAT_MSG:
            text = msg["text"].strip()[:200]
            return [(None, p.make(p.CHAT_MSG, sender=pid, text=text))] if text else []
        if kind == p.KILL_ATTEMPT:
            target = self.state.find_nearest_kill_target(pid)
            if target is None:
                return []
            body = self.state.kill_player(pid, target.player_id)
            if body is None:
                return []
            return [
                (
                    None,
                    p.make(
                        p.EVENT,
                        name="PLAYER_KILLED",
                        killer=pid,
                        target=body.player_id,
                        zone_id=body.zone_id,
                        x=body.x,
                        y=body.y,
                    ),
                )
            ]
        return [(pid, p.make(p.EVENT, name="NOT_IMPLEMENTED", action=kind))]

    def update(self, dt: float) -> list:
        self.state.update(dt)
        return []

    def get_state_for_player(self, pid: int) -> dict:
        return self.state.get_snapshot_for_player(pid)

    def can_cooperate(self, pid: int, task_id: str) -> bool:
        pl = self.state.players.get(pid)
        return bool(pl and pl.is_alive)


def create_logic() -> GameLogic:
    return GameStateLogic()
