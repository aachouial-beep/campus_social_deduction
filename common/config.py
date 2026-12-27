"""Lecture de config.json (valeurs par défaut si le fichier ou une clé manque)."""
import json
import sys
from pathlib import Path

DEFAULTS = {
    "host": "0.0.0.0",
    "port": 8765,
    "tick_rate": 30,
    "max_players": 10,
    "log_level": "INFO",
    "wire_format": "msgpack",
    "heartbeat_interval": 1.0,
    "heartbeat_timeout": 4.0,
    "interpolation_delay": 0.06,
    "coop_timeout": 15.0,
}


def app_dir() -> Path:
    """Dossier de l'exécutable (PyInstaller) ou racine du projet."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def load_config(path=None) -> dict:
    path = Path(path) if path else app_dir() / "config.json"
    config = dict(DEFAULTS)
    if path.exists():
        config.update(json.loads(path.read_text(encoding="utf-8")))
    return config
