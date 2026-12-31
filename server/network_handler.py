"""Couche transport du serveur : connexions, handshake, salons, heartbeat.

Aucun envoi n'est attendu par la boucle de jeu : chaque client a sa propre tâche
d'écriture. Un client lent ne bloque donc personne. Les STATE_UPDATE périmés sont
écrasés par le plus récent ; les autres messages sont conservés dans l'ordre.
"""
import asyncio
import itertools
import logging
import secrets
import time
from collections import deque

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from server.coop import CoopCoordinator
from server.logic_interface import create_logic
from shared import protocol as p

log = logging.getLogger("net")

HANDSHAKE_TIMEOUT = 5.0
MAX_PENDING_MOVES = 30       # 1 s d'entrées à 30 Hz
MAX_PENDING_ACTIONS = 30
MAX_OUTBOX = 200
MAX_STRIKES = 20             # messages invalides avant expulsion
MAX_LOBBIES = 20


class Connection:
    def __init__(self, ws, pid: int, name: str, fmt: str):
        self.ws, self.pid, self.name, self.fmt = ws, pid, name, fmt
        self.moves = deque()
        self.actions = deque()
        self.last_seen = time.monotonic()
        self.last_seq = -1      # dernier seq REÇU
        self.ack_seq = -1       # dernier seq TRAITÉ (renvoyé au client)
        self.move_credit = 0.0  # anti-speedhack
        self.strikes = 0
        self._outbox = deque()
        self._state = None
        self._wake = asyncio.Event()
        self._closing = False

    def send(self, msg: dict):
        if msg["type"] == p.STATE_UPDATE:
            self._state = msg
        else:
            if len(self._outbox) >= MAX_OUTBOX:
                log.warning("joueur %s trop lent, déconnexion", self.pid)
                self.abort()
                return
            self._outbox.append(msg)
        self._wake.set()

    def abort(self):
        self._closing = True
        self._wake.set()

    async def writer(self):
        try:
            while not self._closing:
                await self._wake.wait()
                self._wake.clear()
                while not self._closing and (self._outbox or self._state):
                    if self._outbox:
                        msg = self._outbox.popleft()
                    else:
                        msg, self._state = self._state, None
                    await self.ws.send(p.encode(msg, self.fmt))
            await self.ws.close(1008, "fermé par le serveur")
        except ConnectionClosed:
            pass
        except Exception:
            log.exception("erreur d'écriture, joueur %s", self.pid)
            await self.ws.close(1011)


class Lobby:
    def __init__(self, name: str, config: dict):
        self.name = name
        self.logic = create_logic()
        self.coop = CoopCoordinator(self.logic, config["coop_timeout"])
        self.clients = {}  # pid -> Connection
        self.host = None
        self.tick = 0
        self.ready = {}    # pid -> bool
        self.colors = {}   # pid -> int

    def dispatch(self, outputs):
        for target, msg in outputs or []:
            if target is None:
                for conn in self.clients.values():
                    conn.send(msg)
            elif target in self.clients:
                self.clients[target].send(msg)

    def announce(self):
        players = [
            {
                "id": c.pid,
                "name": c.name,
                "ready": self.ready.get(c.pid, False),
                "color_idx": self.colors.get(c.pid, (c.pid - 1) % 6),
            }
            for c in self.clients.values()
        ]
        sab_count = self.logic.get_saboteur_count() if hasattr(self.logic, "get_saboteur_count") else 1
        self.dispatch([(None, p.make(p.LOBBY_UPDATE, lobby=self.name, host=self.host, saboteur_count=sab_count, players=players))])


class NetworkServer:
    def __init__(self, config: dict):
        self.config = config
        self.lobbies = {}
        self._ids = itertools.count(1)
        self._server = None

    @property
    def port(self) -> int:
        return self._server.sockets[0].getsockname()[1]

    async def start(self):
        self._server = await serve(
            self._handle, self.config["host"], self.config["port"],
            max_size=p.MAX_MESSAGE_SIZE, compression=None,
            ping_interval=None,  # heartbeat applicatif ci-dessous
            close_timeout=1,
        )
        log.info("serveur à l'écoute sur %s:%s", self.config["host"], self.port)

    async def stop(self):
        self._server.close()
        await self._server.wait_closed()

    # -- handshake ---------------------------------------------------------
    async def _handshake(self, ws):
        raw = await asyncio.wait_for(ws.recv(), HANDSHAKE_TIMEOUT)
        msg = p.validate_client_message(p.decode(raw))
        if msg["type"] != p.HELLO:
            raise p.ProtocolError("HELLO attendu")
        if msg["version"] != p.PROTOCOL_VERSION:
            raise p.ProtocolError("version de protocole incompatible")
        fmt = "json" if isinstance(raw, str) else "msgpack"
        name = "".join(c for c in msg["name"] if c.isprintable()).strip()[:16] or "Joueur"
        lobby_name = msg["lobby"].strip()[:24] or "default"
        lobby = self.lobbies.get(lobby_name)
        if lobby is None:
            if len(self.lobbies) >= MAX_LOBBIES:
                raise p.ProtocolError("trop de salons ouverts")
            lobby = Lobby(lobby_name, self.config)
        if len(lobby.clients) >= self.config["max_players"]:
            raise p.ProtocolError("salon complet")
        conn = Connection(ws, next(self._ids), name, fmt)
        if not lobby.logic.add_player(conn.pid, name):
            raise p.ProtocolError("partie déjà en cours")
        self.lobbies[lobby_name] = lobby
        lobby.clients[conn.pid] = conn
        if lobby.host is None:
            lobby.host = conn.pid
        return lobby, conn

    async def _handle(self, ws):
        peer = ws.remote_address
        try:
            lobby, conn = await self._handshake(ws)
        except (asyncio.TimeoutError, ConnectionClosed):
            return
        except p.ProtocolError as exc:
            log.warning("handshake refusé %s : %s", peer, exc)
            try:
                await ws.send(p.encode(p.make(p.ERROR, reason=str(exc)), "json"))
                await ws.close(1008)
            except ConnectionClosed:
                pass
            return

        log.info("connexion : joueur %s (%s) depuis %s, salon %r", conn.pid, conn.name, peer, lobby.name)
        writer = asyncio.create_task(conn.writer())
        conn.send(p.make(p.WELCOME, player_id=conn.pid, tick_rate=self.config["tick_rate"],
                         token=secrets.token_hex(8)))
        lobby.announce()
        try:
            async for raw in ws:
                self._receive(conn, raw)
        except ConnectionClosed:
            pass
        finally:
            writer.cancel()
            self._remove(lobby, conn)

    def _receive(self, conn: Connection, raw):
        try:
            msg = p.validate_client_message(p.decode(raw))
        except p.ProtocolError as exc:
            conn.strikes += 1
            log.warning("erreur protocole joueur %s : %s", conn.pid, exc)
            conn.send(p.make(p.ERROR, reason=str(exc)))
            if conn.strikes >= MAX_STRIKES:
                conn.abort()
            return
        conn.last_seen = time.monotonic()
        kind = msg["type"]
        if kind == p.PING:
            conn.send(p.make(p.PONG, t=msg["t"]))
        elif kind == p.MOVE:
            if msg["seq"] > conn.last_seq:  # rejette doublons et rejeux
                conn.last_seq = msg["seq"]
                if len(conn.moves) >= MAX_PENDING_MOVES:
                    conn.moves.popleft()
                conn.moves.append(msg)
        elif kind not in (p.PONG, p.HELLO) and len(conn.actions) < MAX_PENDING_ACTIONS:
            conn.actions.append(msg)

    def _remove(self, lobby: Lobby, conn: Connection):
        if lobby.clients.pop(conn.pid, None) is None:
            return
        log.info("déconnexion : joueur %s (%s)", conn.pid, conn.name)
        lobby.dispatch(lobby.coop.cancel(conn.pid))
        lobby.dispatch(lobby.logic.remove_player(conn.pid))
        if not lobby.clients:
            self.lobbies.pop(lobby.name, None)
            return
        if lobby.host == conn.pid:
            lobby.host = next(iter(lobby.clients))
        lobby.ready.pop(conn.pid, None)
        lobby.colors.pop(conn.pid, None)
        lobby.announce()

    # -- heartbeat ---------------------------------------------------------
    def check_timeouts(self):
        """Détecte les déconnexions silencieuses (< 5 s)."""
        now = time.monotonic()
        for lobby in list(self.lobbies.values()):
            for conn in list(lobby.clients.values()):
                if now - conn.last_seen > self.config["heartbeat_timeout"]:
                    log.warning("timeout heartbeat : joueur %s", conn.pid)
                    conn.abort()
                    conn.ws.transport.abort()  # le pair ne répond plus : on coupe net
                    self._remove(lobby, conn)