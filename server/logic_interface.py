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
    def set_saboteur_count(self, count: int) -> int: return 1
    def get_saboteur_count(self) -> int: return 1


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
            if not text:
                return []
            chat_packet = p.make(p.CHAT_MSG, sender=pid, text=text)
            sender = self.state.players.get(pid)
            if sender is not None and sender.is_ghost:
                return [
                    (target_id, chat_packet)
                    for target_id, pl in self.state.players.items()
                    if pl.is_ghost
                ]
            return [(None, chat_packet)]
        if kind == p.KILL_ATTEMPT:
            target = self.state.find_nearest_kill_target(pid)
            if target is None:
                return []
            body = self.state.kill_player(pid, target.player_id)
            if body is None:
                return []
            outputs = [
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
            if self.state.winner is not None:
                outputs.append((None, p.make(p.GAME_OVER, winner=self.state.winner)))
            return outputs
        if kind == p.REPORT_BODY:
            if self.state.report_body(pid):
                return [(None, p.make(p.MEETING_STARTED, caller=pid, reason="body"))]
            return []
        if kind == p.EMERGENCY_MEETING:
            if self.state.call_emergency_meeting(pid):
                return [(None, p.make(p.MEETING_STARTED, caller=pid, reason="emergency"))]
            return []
        if kind == p.CAST_VOTE:
            target = "skip" if msg["target"] is None else msg["target"]
            if not self.state.cast_vote(pid, target):
                return []
            if not self.state.all_alive_voted():
                return []
            result = self.state.resolve_votes()
            outputs = [(None, p.make(p.VOTE_RESULT, ejected=result["ejected_id"]))]
            if result["winner"] is not None:
                outputs.append((None, p.make(p.GAME_OVER, winner=result["winner"])))
            return outputs
        if kind == p.COMPLETE_TASK:
            task_id = msg["task_id"]
            if not self.state.complete_task(pid, task_id):
                return []
            completed, total = self.state.get_task_progress()
            outputs = [
                (
                    None,
                    p.make(
                        p.EVENT,
                        name="TASK_COMPLETED",
                        player_id=pid,
                        task_id=task_id,
                        completed=completed,
                        total=total,
                    ),
                )
            ]
            if self.state.winner is not None:
                outputs.append((None, p.make(p.GAME_OVER, winner=self.state.winner)))
            return outputs
        if kind == p.USE_ABILITY:
            ability = msg.get("ability")
            if not isinstance(ability, str):
                return []
            if ability == "flash":
                raw_dx = msg.get("dx", 1.0)
                raw_dy = msg.get("dy", 0.0)
                if (
                    isinstance(raw_dx, bool)
                    or isinstance(raw_dy, bool)
                    or not isinstance(raw_dx, (int, float))
                    or not isinstance(raw_dy, (int, float))
                    or not math.isfinite(raw_dx)
                    or not math.isfinite(raw_dy)
                ):
                    return []
                revealed = self.state.use_flash(
                    pid,
                    dir_x=float(raw_dx),
                    dir_y=float(raw_dy),
                )
                if revealed is None:
                    return []
                return [(pid, p.make(p.EVENT, name="FLASH_REVEAL", players=revealed))]
            if ability == "fake_alert":
                raw_kind = msg.get("kind", "fake_sabotage")
                if not isinstance(raw_kind, str):
                    return []
                alert_kind = raw_kind.strip()[:64]
                if not alert_kind:
                    return []
                alert = self.state.use_fake_alert(pid, alert_kind=alert_kind)
                if alert is None:
                    return []
                return [(None, p.make(p.EVENT, name="FAKE_ALERT", **alert))]
            if ability == "ghost_teleport":
                raw_zone = msg.get("zone_id")
                if not isinstance(raw_zone, str) or not raw_zone.strip():
                    return []
                target_zone = raw_zone.strip()
                if self.state.teleport_ghost(pid, target_zone):
                    return [(pid, p.make(p.EVENT, name="GHOST_TELEPORTED", zone_id=target_zone))]
                return []
            return []
        if kind == p.TRIGGER_SABOTAGE:
            sab_kind = msg["kind"]
            if self.state.trigger_sabotage(pid, sab_kind):
                return [(None, p.make(p.EVENT, name="SABOTAGE_STARTED", kind=sab_kind))]
            return []
        if kind == p.REPAIR_SABOTAGE:
            step = msg.get("step")
            if step is not None and not isinstance(step, str):
                step = None
            if not self.state.repair_sabotage(pid, step=step):
                return []
            if self.state.active_sabotage is None:
                return [(None, p.make(p.EVENT, name="SABOTAGE_REPAIRED", by=pid))]
            pl = self.state.players.get(pid)
            return [
                (
                    pid,
                    p.make(
                        p.EVENT,
                        name="SABOTAGE_STEP",
                        by=pid,
                        has_extinguisher=bool(pl.has_extinguisher if pl else False),
                    ),
                )
            ]
        return [(pid, p.make(p.EVENT, name="NOT_IMPLEMENTED", action=kind))]

    def update(self, dt: float) -> list:
        was_winner = self.state.winner
        self.state.update(dt)
        if was_winner is None and self.state.winner is not None:
            return [(None, p.make(p.GAME_OVER, winner=self.state.winner))]
        return []

    def get_state_for_player(self, pid: int) -> dict:
        return self.state.get_snapshot_for_player(pid)

    def can_cooperate(self, pid: int, task_id: str) -> bool:
        pl = self.state.players.get(pid)
        return bool(pl and pl.is_alive)

    def set_saboteur_count(self, count: int) -> int:
        return self.state.set_saboteur_count(count)

    def get_saboteur_count(self) -> int:
        return self.state.saboteur_count


def create_logic() -> GameLogic:
    return GameStateLogic()
