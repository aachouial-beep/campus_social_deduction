"""Contrat réseau Campus Fest.

Un message = un dictionnaire {"type": <str>, ...champs}.
Encodage : JSON UTF-8 (trame websocket texte) ou msgpack (trame binaire).
Le cadrage (framing) est assuré par les trames websocket : un envoi = un message.

RÈGLE D'OR : toute modification ici => mettre à jour docs/protocole_reseau.md
et prévenir les deux autres membres.
"""
import json
import math
import time

import msgpack

PROTOCOL_VERSION = 1
MAX_MESSAGE_SIZE = 64 * 1024  # octets (client -> serveur et serveur -> client)

# Client -> Serveur
HELLO = "HELLO"
START_GAME = "START_GAME"
SET_LOBBY_CONFIG = "SET_LOBBY_CONFIG"
SET_READY = "SET_READY"
SET_COLOR = "SET_COLOR"
MOVE = "MOVE"
KILL_ATTEMPT = "KILL_ATTEMPT"
REPORT_BODY = "REPORT_BODY"
EMERGENCY_MEETING = "EMERGENCY_MEETING"
COMPLETE_TASK = "COMPLETE_TASK"
COOP_TASK_JOIN = "COOP_TASK_JOIN"
COOP_TASK_CANCEL = "COOP_TASK_CANCEL"
CAST_VOTE = "CAST_VOTE"
USE_ABILITY = "USE_ABILITY"          # capacités spéciales (flash, rumeur...)
TRIGGER_SABOTAGE = "TRIGGER_SABOTAGE"
REPAIR_SABOTAGE = "REPAIR_SABOTAGE"
# Dans les deux sens
CHAT_MSG = "CHAT_MSG"
PING = "PING"
PONG = "PONG"
# Serveur -> Client
WELCOME = "WELCOME"
LOBBY_UPDATE = "LOBBY_UPDATE"
GAME_STARTED = "GAME_STARTED"
STATE_UPDATE = "STATE_UPDATE"
MEETING_STARTED = "MEETING_STARTED"
VOTE_RESULT = "VOTE_RESULT"
GAME_OVER = "GAME_OVER"
COOP_TASK_STATUS = "COOP_TASK_STATUS"
EVENT = "EVENT"
ERROR = "ERROR"

_NUM = (int, float)
_OPT_STR = (str, type(None))

# type -> {champ obligatoire: type(s) accepté(s)}
CLIENT_SCHEMAS = {
    HELLO: {"name": str, "version": int, "lobby": str},
    START_GAME: {},
    SET_LOBBY_CONFIG: {"saboteur_count": int},
    SET_READY: {"ready": bool},
    SET_COLOR: {"color_idx": int},
    MOVE: {"seq": int, "timestamp": _NUM, "dx": _NUM, "dy": _NUM},
    KILL_ATTEMPT: {},
    REPORT_BODY: {},
    EMERGENCY_MEETING: {},
    COMPLETE_TASK: {"task_id": str},
    COOP_TASK_JOIN: {"task_id": str},
    COOP_TASK_CANCEL: {},
    CAST_VOTE: {"target": (int, type(None))},   # None = Skip
    USE_ABILITY: {"ability": str},
    TRIGGER_SABOTAGE: {"kind": str},
    REPAIR_SABOTAGE: {},
    CHAT_MSG: {"text": str},
    PING: {"t": _NUM},
    PONG: {"t": _NUM},
}


class ProtocolError(ValueError):
    """Message illisible ou non conforme."""


def make(msg_type: str, **fields) -> dict:
    return {"type": msg_type, **fields}


def make_move(seq: int, dx: float, dy: float) -> dict:
    return make(MOVE, seq=seq, timestamp=time.time(), dx=dx, dy=dy)


def encode(msg: dict, fmt: str = "msgpack"):
    """Retourne des bytes (msgpack) ou une str (json)."""
    if fmt == "msgpack":
        return msgpack.packb(msg, use_bin_type=True)
    if fmt == "json":
        return json.dumps(msg, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    raise ValueError(f"format inconnu : {fmt}")


def decode(data) -> dict:
    """Décode une trame : str => JSON, bytes => msgpack."""
    if len(data) > MAX_MESSAGE_SIZE:
        raise ProtocolError("message trop volumineux")
    try:
        if isinstance(data, str):
            msg = json.loads(data)
        else:
            # strict_map_key=False : les états peuvent utiliser des clés entières
            msg = msgpack.unpackb(data, raw=False, strict_map_key=False)
    except Exception as exc:  # données hostiles : tout échec = message invalide
        raise ProtocolError(f"décodage impossible : {type(exc).__name__}") from exc
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ProtocolError("un message doit être un objet avec un champ 'type'")
    return msg


def validate_client_message(msg: dict) -> dict:
    """Validation stricte côté serveur. Lève ProtocolError."""
    schema = CLIENT_SCHEMAS.get(msg["type"])
    if schema is None:
        raise ProtocolError(f"type inconnu : {msg['type'][:32]!r}")
    for field, expected in schema.items():
        if field not in msg:
            raise ProtocolError(f"{msg['type']} : champ manquant '{field}'")
        value = msg[field]
        # bool est une sous-classe de int : on le refuse sauf si le schéma attend bool
        if (isinstance(value, bool) and expected is not bool) or not isinstance(value, expected):
            raise ProtocolError(f"{msg['type']} : type invalide pour '{field}'")
        if isinstance(value, float) and not math.isfinite(value):
            raise ProtocolError(f"{msg['type']} : '{field}' non fini")
    if msg["type"] == MOVE and not (-1 <= msg["dx"] <= 1 and -1 <= msg["dy"] <= 1):
        raise ProtocolError("MOVE : direction hors limites")
    return msg