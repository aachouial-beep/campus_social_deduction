"""Client réseau non bloquant : asyncio dans un thread, deux files thread-safe.

Utilisation depuis Pygame (thread principal) :

    net = ClientNetwork("127.0.0.1", 8765, "Adem", apply_move=apply_movement)
    net.start()
    # à chaque frame :
    net.move(frame_dt, dx, dy)      # prédiction locale + envoi à 30 Hz
    for msg in net.poll():          # événements du serveur
        ...
    net.local_position              # position prédite du joueur local
    net.remote_positions()          # autres joueurs, interpolés
    net.ping_ms
    # à la fermeture :
    net.stop()

Événements locaux ajoutés dans incoming_queue : CONNECTED, NETWORK_ERROR, DISCONNECTED.
"""
import asyncio
import logging
import math
import queue
import threading
import time
from collections import deque

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from shared import protocol as p

log = logging.getLogger("client")

CONNECT_TIMEOUT = 5.0


class Predictor:
    """Prédiction côté client et réconciliation."""

    def __init__(self, apply_move, dt: float):
        self.apply_move, self.dt = apply_move, dt
        self.pending = deque(maxlen=256)  # (seq, dx, dy) non confirmés
        self.pos = None
        self.offset = (0.0, 0.0)          # correction résiduelle à lisser

    def predict(self, seq, dx, dy):
        self.pending.append((seq, dx, dy))
        if self.pos:
            self.pos = self.apply_move(*self.pos, dx, dy, self.dt)

    def reconcile(self, server_pos, ack_seq):
        while self.pending and self.pending[0][0] <= ack_seq:
            self.pending.popleft()
        pos = server_pos
        for _, dx, dy in self.pending:
            pos = self.apply_move(*pos, dx, dy, self.dt)
        if self.pos:
            ox = self.offset[0] + self.pos[0] - pos[0]
            oy = self.offset[1] + self.pos[1] - pos[1]
            # grand écart = téléportation voulue (réunion) : pas de lissage
            self.offset = (0.0, 0.0) if math.hypot(ox, oy) > 100 else (ox, oy)
        self.pos = pos

    def display(self, frame_dt):
        if not self.pos:
            return None
        k = math.exp(-15 * frame_dt)
        self.offset = (self.offset[0] * k, self.offset[1] * k)
        return (self.pos[0] + self.offset[0], self.pos[1] + self.offset[1])


class Interpolator:
    """Tampon d'instantanés : affiche les joueurs distants avec un léger retard."""

    def __init__(self, delay: float):
        self.delay = delay
        self.buffer = deque(maxlen=60)  # (heure serveur, {pid: (x, y)})
        self.offset = None              # horloge locale - horloge serveur

    def add(self, server_time, positions, now):
        sample = now - server_time
        # plus petit écart observé = paquet le moins retardé ; lente remontée ensuite
        self.offset = sample if self.offset is None else min(sample, self.offset + 0.0005)
        self.buffer.append((server_time, positions))

    def sample(self, now) -> dict:
        if not self.buffer:
            return {}
        t = now - self.offset - self.delay
        items = list(self.buffer)
        for (t0, a), (t1, b) in zip(items, items[1:]):
            if t0 <= t <= t1:
                f = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
                return {pid: ((a[pid][0] + (x - a[pid][0]) * f, a[pid][1] + (y - a[pid][1]) * f)
                              if pid in a else (x, y))
                        for pid, (x, y) in b.items()}
        return dict(items[0][1] if t < items[0][0] else items[-1][1])


class ClientNetwork:
    def __init__(self, host, port, name, lobby="default", *, apply_move, wire_format="msgpack",
                 tick_rate=30, heartbeat_interval=1.0, heartbeat_timeout=4.0,
                 interpolation_delay=0.06):
        self.uri = f"ws://{host}:{port}"
        self.name, self.lobby, self.fmt = name, lobby, wire_format
        self.hb_interval, self.hb_timeout = heartbeat_interval, heartbeat_timeout
        self.outgoing_queue = queue.Queue(maxsize=512)
        self.incoming_queue = queue.Queue()
        self.dt = 1.0 / tick_rate
        self.player_id = None
        self.ping_ms = None
        self.predictor = Predictor(apply_move, self.dt)
        self.interpolator = Interpolator(interpolation_delay)
        self._seq = 0
        self._accumulator = 0.0
        self._display_pos = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._thread_main, name="network", daemon=True)

    # ---------------- API thread principal ----------------
    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=3)

    def send(self, msg: dict):
        """Envoie une commande (CAST_VOTE, CHAT_MSG, COMPLETE_TASK...). Non bloquant."""
        try:
            self.outgoing_queue.put_nowait(msg)
        except queue.Full:
            log.warning("file d'envoi pleine, commande perdue : %s", msg["type"])

    def move(self, frame_dt: float, dx: float, dy: float):
        """À appeler à chaque frame : découpe en pas fixes identiques au serveur."""
        self._accumulator = min(self._accumulator + frame_dt, 0.25)
        while self._accumulator >= self.dt:
            self._accumulator -= self.dt
            if self.player_id is None or self.predictor.pos is None:
                continue
            if dx or dy:
                self._seq += 1
                self.predictor.predict(self._seq, dx, dy)
                self.send(p.make_move(self._seq, dx, dy))
        self._display_pos = self.predictor.display(frame_dt)

    def poll(self) -> list:
        """Vide incoming_queue ; applique les STATE_UPDATE au passage."""
        messages = []
        while True:
            try:
                received_at, msg = self.incoming_queue.get_nowait()
            except queue.Empty:
                return messages
            if msg["type"] == p.WELCOME:
                self.player_id = msg["player_id"]
                self.dt = self.predictor.dt = 1.0 / msg["tick_rate"]
            elif msg["type"] == p.STATE_UPDATE:
                self._apply_state(msg, received_at)
            messages.append(msg)

    @property
    def local_position(self):
        return self._display_pos or self.predictor.pos

    def remote_positions(self) -> dict:
        positions = self.interpolator.sample(time.monotonic())
        positions.pop(self.player_id, None)
        return positions

    def _apply_state(self, msg, received_at):
        positions = {pl["id"]: (pl["x"], pl["y"]) for pl in msg.get("players", [])}
        if self.player_id in positions:
            self.predictor.reconcile(positions[self.player_id], msg["ack_seq"])
        self.interpolator.add(msg["server_time"], positions, received_at)

    # ---------------- thread réseau ----------------
    def _emit(self, msg):
        self.incoming_queue.put((time.monotonic(), msg))

    def _thread_main(self):
        try:
            asyncio.run(self._run())
        except Exception as exc:
            log.exception("erreur réseau inattendue")
            self._emit(p.make("NETWORK_ERROR", reason=f"Erreur réseau : {exc}"))
        finally:
            self._emit(p.make("DISCONNECTED"))

    async def _run(self):
        try:
            async with connect(self.uri, open_timeout=CONNECT_TIMEOUT, close_timeout=1,
                               max_size=p.MAX_MESSAGE_SIZE, compression=None,
                               ping_interval=None, proxy=None) as ws:
                await ws.send(p.encode(p.make(p.HELLO, name=self.name, lobby=self.lobby,
                                              version=p.PROTOCOL_VERSION), self.fmt))
                self._emit(p.make("CONNECTED"))
                await self._session(ws)
        except (TimeoutError, asyncio.TimeoutError):
            self._emit(p.make("NETWORK_ERROR", reason="Délai de connexion dépassé"))
        except ConnectionRefusedError:
            self._emit(p.make("NETWORK_ERROR", reason="Connexion refusée : serveur éteint ?"))
        except ConnectionClosed:
            self._emit(p.make("NETWORK_ERROR", reason="Connexion coupée"))
        except OSError as exc:
            self._emit(p.make("NETWORK_ERROR", reason=f"Serveur injoignable : {exc}"))

    async def _session(self, ws):
        last_seen = time.monotonic()

        async def receiver():
            nonlocal last_seen
            async for raw in ws:
                last_seen = time.monotonic()
                try:
                    msg = p.decode(raw)
                    if msg["type"] == p.PONG:
                        self.ping_ms = (time.monotonic() - msg["t"]) * 1000
                        continue
                except (p.ProtocolError, KeyError, TypeError) as exc:
                    log.warning("message serveur ignoré : %s", exc)
                    continue
                self._emit(msg)
            self._emit(p.make("NETWORK_ERROR", reason="Le serveur a fermé la connexion"))

        async def sender():
            next_ping = 0.0
            while not self._stop.is_set():
                now = time.monotonic()
                if now - last_seen > self.hb_timeout:
                    self._emit(p.make("NETWORK_ERROR", reason="Le serveur ne répond plus"))
                    ws.transport.abort()
                    return
                if now >= next_ping:
                    await ws.send(p.encode(p.make(p.PING, t=now), self.fmt))
                    next_ping = now + self.hb_interval
                while True:
                    try:
                        msg = self.outgoing_queue.get_nowait()
                    except queue.Empty:
                        break
                    await ws.send(p.encode(msg, self.fmt))
                await asyncio.sleep(0.005)

        tasks = [asyncio.create_task(receiver()), asyncio.create_task(sender())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
