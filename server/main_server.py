"""Point d'entrée : boucle de simulation autoritaire à fréquence fixe (30 Hz).

Lancement :  python -m server.main_server
"""
import asyncio
import logging
import time

from common.config import load_config
from common.logger import setup_logging
from server.network_handler import Lobby, NetworkServer
from shared import protocol as p

log = logging.getLogger("tick")

MOVE_CREDIT_CAP = 8  # absorbe la gigue sans permettre d'accélérer durablement


def step_lobby(lobby: Lobby, dt: float, now: float):
    """Un tick complet pour un salon."""
    lobby.tick += 1
    logic = lobby.logic
    for conn in list(lobby.clients.values()):
        try:
            # 1. actions discrètes
            while conn.actions:
                msg = conn.actions.popleft()
                kind = msg["type"]
                if kind == p.START_GAME:
                    if conn.pid == lobby.host:
                        lobby.dispatch(logic.start_game(conn.pid))
                elif kind == p.SET_LOBBY_CONFIG:
                    if conn.pid == lobby.host:
                        logic.set_saboteur_count(msg["saboteur_count"])
                        lobby.announce()
                elif kind == p.SET_READY:
                    lobby.ready[conn.pid] = bool(msg["ready"])
                    lobby.announce()
                elif kind == p.SET_COLOR:
                    idx = msg["color_idx"]
                    if 0 <= idx < 6:
                        lobby.colors[conn.pid] = idx
                        lobby.announce()
                elif kind == p.COOP_TASK_JOIN:
                    lobby.dispatch(lobby.coop.join(conn.pid, msg["task_id"], now))
                elif kind == p.COOP_TASK_CANCEL:
                    lobby.dispatch(lobby.coop.cancel(conn.pid))
                else:
                    msg.pop("coop", None)  # champ réservé au serveur
                    lobby.dispatch(logic.handle_action(conn.pid, msg))
            # 2. déplacements : 1 entrée par tick en moyenne (anti-speedhack)
            conn.move_credit = min(conn.move_credit + 1, MOVE_CREDIT_CAP)
            while conn.moves and conn.move_credit >= 1:
                move = conn.moves.popleft()
                conn.move_credit -= 1
                logic.apply_move(conn.pid, move["dx"], move["dy"], dt)
                conn.ack_seq = move["seq"]
        except Exception:
            log.exception("erreur en traitant le joueur %s", conn.pid)
    # 3. timers de jeu
    lobby.dispatch(logic.update(dt))
    lobby.dispatch(lobby.coop.update(now))
    # 4. diffusion filtrée
    for conn in list(lobby.clients.values()):
        state = logic.get_state_for_player(conn.pid)
        conn.send(p.make(p.STATE_UPDATE, **state, tick=lobby.tick,
                         server_time=now, ack_seq=conn.ack_seq))


async def tick_loop(server: NetworkServer, tick_rate: int):
    dt = 1.0 / tick_rate
    next_tick = time.monotonic()
    worst, total, count = 0.0, 0.0, 0
    while True:
        start = time.monotonic()
        server.check_timeouts()
        for lobby in list(server.lobbies.values()):
            try:
                step_lobby(lobby, dt, start)
            except Exception:
                log.exception("erreur dans le salon %r", lobby.name)
        elapsed = time.monotonic() - start
        worst, total, count = max(worst, elapsed), total + elapsed, count + 1
        if elapsed > dt:
            log.warning("tick trop long : %.1f ms", elapsed * 1000)
        if count >= tick_rate * 10:  # bilan toutes les ~10 s
            log.info("tick moyen %.2f ms, max %.2f ms (budget %.1f ms)",
                     total / count * 1000, worst * 1000, dt * 1000)
            worst, total, count = 0.0, 0.0, 0
        next_tick += dt  # échéance absolue : pas de dérive
        delay = next_tick - time.monotonic()
        if delay < -0.25:  # gros retard : on repart de maintenant
            next_tick, delay = time.monotonic(), 0
        await asyncio.sleep(max(0.0, delay))


async def run(config: dict):
    server = NetworkServer(config)
    await server.start()
    try:
        await tick_loop(server, config["tick_rate"])
    finally:
        await server.stop()


def main():
    config = load_config()
    setup_logging("server", config["log_level"])
    try:
        asyncio.run(run(config))
    except KeyboardInterrupt:
        logging.getLogger("tick").info("arrêt du serveur")


if __name__ == "__main__":
    main()