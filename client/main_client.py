import argparse
import json
import math
import os
import queue
import time
import pygame

from client.client_network import ClientNetwork
from client.renderer import GameRenderer
from client.fov_raycast import FOVRaycaster
from client.minigames import (
    AudioMixerMinigame,
    TicketPrinterMinigame,
    ProjectorMinigame,
    WiringMinigame,
    create_sabotage_minigame,
    create_task_minigame,
)
from client.ui_voting import VotingUI
from client.characters_viewer import CharactersViewer
from client.campus_map_overlay import CampusMapOverlay
from client.settings_ui import SettingsUI
from server.logic_interface import apply_movement
from server.physics import move_and_collide, player_rect_from_center
from shared import protocol as p


class SoundManager:
    """Charge SFX et musiques depuis assets/audio/ avec reglages par categorie."""

    SFX_NAMES = (
        "step", "kill", "flash", "report", "sabotage", "sabotage_fixed", "alarm_tick",
        "task_open", "task_close", "task_ok", "task_fail",
        "mixer_slide", "printer_print", "projector_click", "wire_connect",
        "ui_click", "lobby_join", "role_reveal", "portal", "phone_alert",
        "chat_msg", "vote_cast", "eject", "win", "lose", "ghost", "map_toggle",
    )

    SFX_CATEGORY = {
        "step": "steps",
        "task_open": "minigames",
        "task_close": "minigames",
        "task_ok": "minigames",
        "task_fail": "minigames",
        "mixer_slide": "minigames",
        "printer_print": "minigames",
        "projector_click": "minigames",
        "wire_connect": "minigames",
        "ui_click": "ui",
        "lobby_join": "ui",
        "chat_msg": "ui",
        "vote_cast": "ui",
        "phone_alert": "ui",
        "map_toggle": "ui",
        "portal": "ui",
        "kill": "actions",
        "flash": "actions",
        "report": "actions",
        "sabotage": "actions",
        "sabotage_fixed": "actions",
        "alarm_tick": "actions",
        "role_reveal": "actions",
        "eject": "actions",
        "win": "actions",
        "lose": "actions",
        "ghost": "actions",
    }

    DEFAULT_VOLUMES = {
        "master": 1.0,
        "music": 0.62,
        "actions": 1.0,
        "minigames": 1.0,
        "ui": 1.0,
        "steps": 0.80,
    }

    def __init__(self, folder=None):
        if folder is None:
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            folder = os.path.join(root, "assets", "audio")
        self.folder = folder
        self.sfx_dir = os.path.join(folder, "sfx")
        self.music_dir = os.path.join(folder, "music")
        self.settings_path = os.path.join(folder, "settings.json")

        self.sounds = {}
        self.last_played = {}
        self.muted = False
        self.music_enabled = True
        self.volumes = dict(self.DEFAULT_VOLUMES)
        self.cat_enabled = {"actions": True, "minigames": True, "ui": True, "steps": True}

        self.enabled = False
        self.current_music = None
        self.music_ducked = False
        self.load_settings()

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.set_num_channels(16)
            self.enabled = True
            for name in self.SFX_NAMES:
                for base in (self.sfx_dir, self.folder):
                    loaded = False
                    for ext in (".wav", ".ogg"):
                        path = os.path.join(base, name + ext)
                        if os.path.isfile(path):
                            self.sounds[name] = pygame.mixer.Sound(path)
                            loaded = True
                            break
                    if loaded:
                        break
        except Exception:
            self.enabled = False

    def load_settings(self):
        if not os.path.isfile(self.settings_path):
            return
        try:
            with open(self.settings_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data.get("muted"), bool):
                self.muted = data["muted"]
            if isinstance(data.get("music_enabled"), bool):
                self.music_enabled = data["music_enabled"]
            vols = data.get("volumes", {})
            if isinstance(vols, dict):
                for key in self.DEFAULT_VOLUMES:
                    if key in vols:
                        self.volumes[key] = max(0.0, min(1.0, float(vols[key])))
            cats = data.get("cat_enabled", {})
            if isinstance(cats, dict):
                for key in self.cat_enabled:
                    if isinstance(cats.get(key), bool):
                        self.cat_enabled[key] = cats[key]
        except Exception:
            pass

    def save_settings(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            payload = {
                "muted": self.muted,
                "music_enabled": self.music_enabled,
                "volumes": {k: round(v, 3) for k, v in self.volumes.items()},
                "cat_enabled": self.cat_enabled,
            }
            with open(self.settings_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
        except Exception:
            pass

    def get_category(self, name):
        return self.SFX_CATEGORY.get(name, "actions")

    def get_volume(self, key):
        return self.volumes.get(key, 1.0)

    def set_volume(self, key, value, save=True):
        if key not in self.volumes:
            return
        self.volumes[key] = max(0.0, min(1.0, float(value)))
        if key in ("master", "music") and self.enabled:
            try:
                pygame.mixer.music.set_volume(self._effective_music_vol())
            except Exception:
                pass
        if save:
            self.save_settings()

    def is_channel_on(self, key):
        if key == "master":
            return not self.muted
        if key == "music":
            return self.music_enabled
        return self.cat_enabled.get(key, True)

    def toggle_channel(self, key):
        if key == "master":
            self.toggle_mute()
            return not self.muted
        if key == "music":
            self.music_enabled = not self.music_enabled
            if self.enabled:
                try:
                    pygame.mixer.music.set_volume(self._effective_music_vol())
                except Exception:
                    pass
            self.save_settings()
            return self.music_enabled
        if key in self.cat_enabled:
            self.cat_enabled[key] = not self.cat_enabled[key]
            self.save_settings()
            return self.cat_enabled[key]
        return True

    def reset_defaults(self):
        self.volumes = dict(self.DEFAULT_VOLUMES)
        self.muted = False
        self.music_enabled = True
        self.cat_enabled = {"actions": True, "minigames": True, "ui": True, "steps": True}
        if self.enabled:
            try:
                pygame.mixer.music.set_volume(self._effective_music_vol())
            except Exception:
                pass
        self.save_settings()

    def play(self, name, volume=1.0, cooldown_ms=0):
        if not self.enabled or self.muted:
            return
        cat = self.get_category(name)
        if not self.cat_enabled.get(cat, True):
            return
        snd = self.sounds.get(name)
        if snd is None:
            return
        final_vol = max(0.0, min(1.0, volume * self.volumes["master"] * self.volumes.get(cat, 1.0)))
        if final_vol <= 0.001:
            return
        if cooldown_ms > 0:
            now = pygame.time.get_ticks()
            prev = self.last_played.get(name)
            if prev is not None and now - prev < cooldown_ms:
                return
            self.last_played[name] = now
        try:
            ch = snd.play()
            if ch is not None:
                ch.set_volume(final_vol)
        except Exception:
            pass

    def play_music(self, name, fade_ms=400):
        if not self.enabled or name == self.current_music:
            return
        path = None
        for ext in (".wav", ".ogg", ".mp3"):
            cand = os.path.join(self.music_dir, name + ext)
            if os.path.isfile(cand):
                path = cand
                break
        if path is None:
            return
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(self._effective_music_vol())
            pygame.mixer.music.play(-1, fade_ms=fade_ms)
            self.current_music = name
        except Exception:
            pass

    def _effective_music_vol(self):
        if self.muted or not self.music_enabled:
            return 0.0
        duck = 0.35 if self.music_ducked else 1.0
        return self.volumes["master"] * self.volumes["music"] * 0.45 * duck

    def set_music_ducking(self, ducked):
        self.music_ducked = bool(ducked)
        if not self.enabled:
            return
        try:
            pygame.mixer.music.set_volume(self._effective_music_vol())
        except Exception:
            pass

    def toggle_mute(self):
        self.muted = not self.muted
        if self.enabled:
            try:
                pygame.mixer.music.set_volume(self._effective_music_vol())
                if self.muted:
                    pygame.mixer.stop()
            except Exception:
                pass
        self.save_settings()
        return self.muted


class CampusFestClient:
    PALETTE = [
        (70, 180, 255),   # Bleu
        (235, 80, 80),    # Rouge
        (80, 220, 120),   # Vert
        (245, 210, 70),   # Jaune
        (185, 110, 255),  # Violet
        (255, 150, 65),   # Orange
    ]

    ROLE_DESCRIPTIONS = {
        "Organisateur Standard": ("Organisateurs", "Termine toutes les tâches et trouve les Saboteurs.", (90, 190, 255)),
        "Président du Club": ("Organisateurs", "Ta voix compte DOUBLE. Tu peux convoquer une urgence.", (90, 190, 255)),
        "Photographe": ("Organisateurs", "Appuie sur [F] pour flasher et révéler les joueurs proches.", (90, 190, 255)),
        "Saboteur": ("Saboteurs", "Élimine les Organisateurs et provoque des sabotages critiques.", (255, 85, 85)),
        "Colporteur de Rumeurs": ("Saboteurs", "Envoie jusqu'à 2 fausses alertes sur les téléphones.", (255, 85, 85)),
        "Inspecteur du Doyen": ("Neutre", "Fais-toi expulser par vote pour gagner en solitaire !", (255, 215, 75)),
    }

    def __init__(self, incoming_queue=None, outgoing_queue=None, default_host="127.0.0.1", default_port="8765"):
        pygame.init()
        self.width, self.height = 1024, 640
        self.screen = pygame.display.set_mode((self.width, self.height))
        pygame.display.set_caption("Campus Fest - Client")
        self.clock = pygame.time.Clock()

        self.font = pygame.font.SysFont("arial", 17)
        self.bold_font = pygame.font.SysFont("arial", 17, bold=True)
        self.title_font = pygame.font.SysFont("arial", 36, bold=True)
        self.sub_font = pygame.font.SysFont("arial", 22, bold=True)

        # Files thread-safe (liées à client_network.py d'Adem quand prêt)
        self.external_network = incoming_queue is not None and outgoing_queue is not None
        self.incoming_queue = incoming_queue or queue.Queue()
        self.outgoing_queue = outgoing_queue or queue.Queue()
        self.network: ClientNetwork | None = None
        self.offline_test = not self.external_network

        # Modules Hafdi Akram
        self.sounds = SoundManager()
        self.sounds.play_music("menu")
        self.renderer = GameRenderer(self.width, self.height)
        self.raycaster = FOVRaycaster(self.width, self.height)
        self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
        self.voting_ui = VotingUI(self.width, self.height, self.outgoing_queue, sounds=self.sounds)
        self.chars_viewer = CharactersViewer(self.width, self.height, sounds=self.sounds)
        self.settings_ui = SettingsUI(self.width, self.height, self.sounds)
        self._return_to_settings = False
        self.map_overlay = CampusMapOverlay(
            self.width, self.height, self.renderer.world_map
        )

        # Machine à états : MENU -> LOBBY -> ROLE_REVEAL -> PLAYING -> MEETING -> GAME_OVER
        self.app_state = "MENU"
        self.local_player_id = "local"
        self.seq = 0
        self.ping_ms = 24
        self.active_minigame = None

       # Champs Menu / Lobby
        self.input_pseudo = "Akram"
        self.input_ip = str(default_host)
        self.input_port = str(default_port)
        self.active_field = "pseudo"
        self.selected_color_idx = 0
        self.menu_status = ""
        self.local_ready = False
        self.host_id = None
        self.saboteur_count = 1
        self.sabotage_cooldown = 0.0
        self.sabotage_btn_rects = {}
        self.tasks_hidden = False
        self.lobby_host_id = None

        # Timers effets / test offline
        self.role_reveal_timer = 0.0
        self.meeting_timer = 30.0
        self.bot_vote_timer = None
        self.pending_expulsion = None
        self.flash_active_timer = 0.0
        self.flash_cooldown = 0.0
        self.flash_angle = 0.0
        self.coop_timer = None
        self.coop_cancel_rect = None
        self.phone_alert_timer = 0.0
        self.portal_cooldown = 0.0
        self.winner_info = ("Organisateurs", "Toutes les tâches du festival sont terminées !")

        self.game_state = {"players": {}, "bodies": [], "progress": 0.0, "blackout": False, "sabotage_timer": None, "sabotage_pos": (1240, 220), "phone_alert": None}
        self._init_demo_players()

    def _init_demo_players(self):
        color = self.PALETTE[self.selected_color_idx]
        sx, sy = 580.0, 540.0
        if self.renderer.zone is not None and self.renderer.zone.spawns:
            sp = self.renderer.zone.spawns.get("spawn_main") or next(iter(self.renderer.zone.spawns.values()))
            sx, sy = sp.x, sp.y
        self.game_state = {
            "zone_id": self.renderer.zone_id,
            "players": {
                "local": {"x": sx, "y": sy, "name": self.input_pseudo or "Akram", "color": color, "is_ghost": False, "role": "Photographe", "ready": self.local_ready},
                "p2": {"x": sx + 60.0, "y": sy, "name": "Amine", "color": self.PALETTE[1], "is_ghost": False, "role": "Saboteur", "ready": True},
                "p3": {"x": sx - 60.0, "y": sy, "name": "Adem", "color": self.PALETTE[2], "is_ghost": False, "role": "Président du Club", "ready": True},
                "p4": {"x": sx, "y": sy + 50.0, "name": "Lina", "color": self.PALETTE[3], "is_ghost": False, "role": "Organisateur Standard", "ready": True},
                "p5": {"x": sx - 80.0, "y": sy + 50.0, "name": "Youssef", "color": self.PALETTE[4], "is_ghost": False, "role": "Colporteur de Rumeurs", "ready": True},
                "p6": {"x": sx + 80.0, "y": sy + 50.0, "name": "Sara", "color": self.PALETTE[5], "is_ghost": False, "role": "Inspecteur du Doyen", "ready": True},
            },
            "bodies": [{"x": sx + 120.0, "y": sy + 10.0}],
            "progress": 0.0,
            "blackout": False,
            "sabotage_timer": None,
            "sabotage_pos": (sx + 200.0, sy - 120.0),
            "phone_alert": None,
        }

    def _close_overlays(self):
        self.chars_viewer.is_open = False
        self.settings_ui.is_open = False
        self.settings_ui.dragging_key = None
        self._return_to_settings = False
        self.map_overlay.is_open = False

    def _complete_active_minigame(self):
        """Send REPAIR_SABOTAGE for S1-S4 repairs, or COMPLETE_TASK for regular tasks."""
        mg = self.active_minigame
        if mg is None:
            return
        tid = str(getattr(mg, "task_id", ""))
        if tid in ("S1", "S2", "S3", "S4"):
            if self.network is not None and not self.offline_test:
                step = None
                if tid == "S4":
                    active_sab = self.game_state.get("active_sabotage") or {}
                    step = "extinguish" if active_sab.get("has_extinguisher") else "pickup"
                self.network.send(p.make(p.REPAIR_SABOTAGE, sabotage_id=tid, step=step))
            else:
                self.game_state["active_sabotage"] = None
                self.game_state["sabotage_timer"] = None
                self.game_state["sabotage_kind"] = None
                self.game_state["sabotage_zone"] = None
                self.game_state["blackout"] = False
            self.sounds.play("task_ok", cooldown_ms=500)
        else:
            self.outgoing_queue.put({"type": "COMPLETE_TASK", "task_id": tid})
            self.sounds.play("task_ok", cooldown_ms=500)
        self.active_minigame = None

    def _start_meeting_local(self, caller, reason):
        self.app_state = "MEETING"
        self.active_minigame = None
        self._close_overlays()
        self.meeting_timer = 30.0
        self.bot_vote_timer = None
        self.pending_expulsion = None
        self.voting_ui.start_meeting(caller, reason)
        self.sounds.play("report")
        self.sounds.set_music_ducking(True)

    def _play_game_over_sound(self, winner):
        local_role = self.game_state["players"].get(self.local_player_id, {}).get("role", "")
        w = str(winner).lower()
        if "saboteur" in w:
            won = local_role in ("Saboteur", "Colporteur de Rumeurs")
        elif "inspecteur" in w:
            won = local_role == "Inspecteur du Doyen"
        else:
            won = local_role not in ("Saboteur", "Colporteur de Rumeurs", "Inspecteur du Doyen")
        self.sounds.set_music_ducking(True)
        self.sounds.play("win" if won else "lose", volume=0.8)

    _COLOR_RGB = {
        "red": (235, 80, 80),
        "blue": (70, 180, 255),
        "green": (80, 220, 120),
        "yellow": (245, 210, 70),
        "orange": (255, 150, 65),
        "purple": (185, 110, 255),
        "cyan": (80, 225, 235),
        "pink": (245, 120, 195),
        "lime": (150, 235, 90),
        "teal": (65, 190, 170),
    }

    def _disconnect_network(self):
        if self.network is not None:
            self.network.stop()
            self.network = None

    def _connect_to_server(self):
        host = self.input_ip.strip() or "127.0.0.1"
        try:
            port = int(self.input_port.strip() or "8765")
        except ValueError:
            self.menu_status = "Port invalide (entier attendu, ex: 8765)."
            return
        name = self.input_pseudo.strip() or "Joueur"

        self._disconnect_network()
        self.offline_test = False
        self.local_ready = False
        self.lobby_host_id = None
        self.menu_status = f"Connexion à ws://{host}:{port}..."
        self.game_state["players"] = {}
        self.network = ClientNetwork(
            host,
            port,
            name,
            apply_move=apply_movement,
        )
        self.network.start()
        self.app_state = "LOBBY"

    def _handle_server_message(self, msg: dict):
        mtype = msg.get("type")
        if mtype == "CONNECTED":
            self.menu_status = "Connecté au serveur !"
        elif mtype == "NETWORK_ERROR":
            self.menu_status = msg.get("reason", "Erreur réseau")
            self._disconnect_network()
            self.offline_test = True
            self.lobby_host_id = None
            self.sounds.set_music_ducking(False)
            self.sounds.play_music("menu")
            self.app_state = "MENU"
        elif mtype == "DISCONNECTED":
            if self.network is not None and not self.offline_test:
                self.menu_status = "Déconnecté du serveur."
        elif mtype == p.WELCOME:
            self.local_player_id = msg["player_id"]
            self.sounds.play("lobby_join", volume=0.6)
        elif mtype == p.LOBBY_UPDATE:
            prev_count = len(self.game_state.get("players", {}))
            self.lobby_host_id = msg.get("host")
            self.host_id = self.lobby_host_id
            if "saboteur_count" in msg:
                self.saboteur_count = int(msg["saboteur_count"])
            players_dict = {}
            for pl in msg.get("players", []):
                pid = pl["id"]
                c_idx = pl.get("color_idx", (pid - 1) % len(self.PALETTE)) % len(self.PALETTE)
                is_ready = bool(pl.get("ready", False))
                players_dict[pid] = {
                    "id": pid,
                    "name": pl.get("name", f"Joueur {pid}"),
                    "color": self.PALETTE[c_idx],
                    "ready": is_ready,
                    "is_host": pid == self.lobby_host_id,
                    "x": 0.0,
                    "y": 0.0,
                    "is_ghost": False,
                }
                if pid == self.local_player_id:
                    self.local_ready = is_ready
                    self.selected_color_idx = c_idx
            self.game_state["players"] = players_dict
            if self.app_state == "LOBBY" and len(players_dict) > prev_count:
                self.sounds.play("lobby_join", volume=0.6, cooldown_ms=300)
        elif mtype == p.GAME_STARTED:
            self._close_overlays()
            self.role_reveal_timer = 2.0
            self.app_state = "ROLE_REVEAL"
            self.sounds.play("role_reveal", volume=0.8)
        elif mtype == p.STATE_UPDATE:
            prev_zone = self.game_state.get("zone_id")
            prev_bodies = len(self.game_state.get("bodies", []))
            prev_sab = self.game_state.get("sabotage_timer") is not None
            prev_progress = self.game_state.get("progress", 0.0)
            prev_local_ghost = bool(
                self.game_state.get("players", {}).get(self.local_player_id, {}).get("is_ghost", False)
            )

            viewer_zone = msg.get("zone_id")
            if viewer_zone:
                if viewer_zone != self.renderer.zone_id and self.renderer.world_map is not None:
                    self.renderer.set_zone(viewer_zone)
                    self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
                self.game_state["zone_id"] = viewer_zone

            if self.app_state not in ("MENU", "LOBBY"):
                raw_players = msg.get("players", [])
                if isinstance(raw_players, list):
                    players_dict = {}
                    for pl in raw_players:
                        if viewer_zone and pl.get("zone_id") and pl["zone_id"] != viewer_zone:
                            continue
                        pid = pl["id"]
                        raw_col = pl.get("color", "blue")
                        col = (
                            self._COLOR_RGB.get(raw_col, self.PALETTE[(pid - 1) % len(self.PALETTE)])
                            if isinstance(raw_col, str)
                            else tuple(raw_col)
                        )
                        players_dict[pid] = {
                            **pl,
                            "color": col,
                            "role": pl.get("role") or "",
                        }
                    self.game_state["players"] = players_dict
                else:
                    self.game_state["players"] = raw_players

            if "bodies" in msg:
                self.game_state["bodies"] = msg["bodies"]
            if "tasks" in msg:
                self.game_state["tasks"] = msg["tasks"]
            if "sabotage_cooldown" in msg:
                self.sabotage_cooldown = float(msg["sabotage_cooldown"] or 0.0)
            if "task_progress" in msg and isinstance(msg["task_progress"], dict):
                self.tasks_hidden = bool(msg["task_progress"].get("hidden", False))
                self.game_state["progress"] = msg["task_progress"].get("ratio", 0.0)
            elif "progress" in msg:
                self.game_state["progress"] = msg["progress"]

            sab = msg.get("active_sabotage") or msg.get("sabotage")
            if isinstance(sab, dict):
                self.game_state["active_sabotage"] = sab
                self.game_state["sabotage_timer"] = sab.get("timer")
                self.game_state["sabotage_zone"] = sab.get("zone_id")
                self.game_state["sabotage_kind"] = sab.get("kind")
                base_title = sab.get("title", "")
                if sab.get("kind") == "toxic_gas":
                    done_v = len(sab.get("repaired_zones", []))
                    base_title = f"{base_title} ({done_v}/2)"
                self.game_state["sabotage_title"] = base_title
                self.game_state["sabotage_location"] = sab.get("location_label", "")
                self.game_state["blackout"] = sab.get("kind") == "blackout"
            elif "active_sabotage" in msg or "sabotage" in msg:
                self.game_state["active_sabotage"] = None
                self.game_state["sabotage_timer"] = None
                self.game_state["sabotage_zone"] = None
                self.game_state["sabotage_kind"] = None
                self.game_state["sabotage_title"] = ""
                self.game_state["sabotage_location"] = ""
                self.game_state["blackout"] = False

            if self.network is not None and self.network.ping_ms is not None:
                self.ping_ms = self.network.ping_ms
            elif "ping_ms" in msg:
                self.ping_ms = msg["ping_ms"]

            if self.app_state == "PLAYING":
                if viewer_zone and prev_zone and viewer_zone != prev_zone:
                    self.sounds.play("portal", volume=0.7, cooldown_ms=250)
                if len(self.game_state.get("bodies", [])) > prev_bodies:
                    self.sounds.play("kill")
                new_local_ghost = bool(
                    self.game_state.get("players", {}).get(self.local_player_id, {}).get("is_ghost", False)
                )
                if not prev_local_ghost and new_local_ghost:
                    self.sounds.play("ghost", volume=0.7)
                has_sab = self.game_state.get("sabotage_timer") is not None
                if not prev_sab and has_sab:
                    self.sounds.play("sabotage")
                elif prev_sab and not has_sab:
                    self.sounds.play("sabotage_fixed")
                if self.game_state.get("progress", 0.0) > prev_progress + 0.001:
                    self.sounds.play("task_ok", cooldown_ms=500)
        elif mtype == p.MEETING_STARTED:
            self._start_meeting_local(msg.get("caller", "?"), msg.get("reason", "Urgence"))
        elif mtype == p.CHAT_MSG:
            self.voting_ui.add_chat_message(str(msg.get("sender", "?")), msg.get("text", ""))
            self.sounds.play("chat_msg", volume=0.55, cooldown_ms=150)
        elif mtype == "PLAYER_VOTED":
            self.voting_ui.mark_voted(msg.get("player_id"))
        elif mtype == p.VOTE_RESULT:
            ejected = msg.get("ejected")
            title = f"Joueur {ejected} expulsé !" if ejected is not None else "Personne n'est expulsé"
            self.voting_ui.trigger_expulsion(title, msg.get("subtitle", ""))
            if ejected is not None:
                self.sounds.play("eject", volume=0.75)
            self.sounds.set_music_ducking(False)
            self.app_state = "PLAYING"
        elif mtype == p.GAME_OVER:
            self._close_overlays()
            self.winner_info = (str(msg.get("winner", "?")), msg.get("reason", "Fin de partie"))
            self.app_state = "GAME_OVER"
            self._play_game_over_sound(self.winner_info[0])

    def process_network_events(self):
        if self.network is not None:
            for msg in self.network.poll():
                self._handle_server_message(msg)
            # Relaye les commandes UI (vote, chat, tâches) vers ClientNetwork
            while not self.outgoing_queue.empty():
                cmd = self.outgoing_queue.get_nowait()
                ctype = cmd.get("type")
                if ctype == "CAST_VOTE":
                    target = cmd.get("target_id", cmd.get("target"))
                    self.network.send(p.make(p.CAST_VOTE, target=None if target == "SKIP" else target))
                elif ctype == "CHAT_MSG":
                    self.network.send(p.make(p.CHAT_MSG, text=str(cmd.get("text", ""))))
                elif ctype == "COMPLETE_TASK":
                    self.network.send(p.make(p.COMPLETE_TASK, task_id=str(cmd.get("task_id", ""))))

        while not self.incoming_queue.empty():
            self._handle_server_message(self.incoming_queue.get_nowait())

    def simulate_offline_server(self, dt):
        """Simule localement les réponses du serveur pour tester sans réseau."""
        if self.app_state == "PLAYING":
            if self.game_state.get("sabotage_timer"):
                self.game_state["sabotage_timer"] = max(0.0, self.game_state["sabotage_timer"] - dt)
                if self.game_state["sabotage_timer"] <= 0:
                    self._close_overlays()
                    self.winner_info = ("Saboteurs", "Le sabotage critique n'a pas été réparé à temps !")
                    self.app_state = "GAME_OVER"
                    self._play_game_over_sound("Saboteurs")

        elif self.app_state == "MEETING":
            if not self.voting_ui.expulsion_active:
                self.meeting_timer = max(0.0, self.meeting_timer - dt)
                if self.meeting_timer <= 0:
                    self._resolve_offline_vote()

            if self.bot_vote_timer is not None:
                self.bot_vote_timer -= dt
                if self.bot_vote_timer <= 0:
                    self.bot_vote_timer = None
                    self._resolve_offline_vote()

            finished = self.voting_ui.update(dt)
            if finished:
                if self.pending_expulsion == "GAME_OVER":
                    self._close_overlays()
                    self.app_state = "GAME_OVER"
                    self._play_game_over_sound(self.winner_info[0])
                else:
                    self.sounds.set_music_ducking(False)
                    self.app_state = "PLAYING"
                self.pending_expulsion = None

        while not self.outgoing_queue.empty():
            cmd = self.outgoing_queue.get_nowait()
            ctype = cmd.get("type")
            if ctype == "CHAT_MSG":
                name = self.game_state["players"].get(self.local_player_id, {}).get("name", "Akram")
                self.voting_ui.add_chat_message(name, cmd.get("text", ""))
            elif ctype == "CAST_VOTE":
                target = cmd.get("target_id")
                local_name = self.game_state["players"].get(self.local_player_id, {}).get("name", "Akram")
                target_name = "Skip" if target == "SKIP" else self.game_state["players"].get(target, {}).get("name", target)
                self.voting_ui.mark_voted(self.local_player_id)
                self.voting_ui.add_chat_message("SYSTÈME", f"{local_name} a voté : {target_name}")
                self.last_voted_target = target
                self.bot_vote_timer = 1.2
            elif ctype == "COMPLETE_TASK":
                self.game_state["progress"] = min(1.0, self.game_state.get("progress", 0.0) + 0.25)
                self.game_state["phone_alert"] = "Tâche validée ! (+25%)"
                self.phone_alert_timer = 3.0
                self.sounds.play("task_ok", cooldown_ms=500)
                if self.game_state["progress"] >= 1.0:
                    self._close_overlays()
                    self.winner_info = ("Organisateurs", "La scène est prête ! Toutes les tâches sont terminées.")
                    self.app_state = "GAME_OVER"
                    self._play_game_over_sound("Organisateurs")

    def _resolve_offline_vote(self):
        target = getattr(self, "last_voted_target", "SKIP")
        self.last_voted_target = "SKIP"
        for pid, p_data in self.game_state["players"].items():
            if not p_data.get("is_ghost", False):
                self.voting_ui.mark_voted(pid)

        if target == "SKIP" or target not in self.game_state["players"]:
            self.voting_ui.trigger_expulsion("Personne n'est expulsé", "Égalité ou majorité Skip.", (190, 200, 220))
            self.pending_expulsion = "PLAYING"
        else:
            victim = self.game_state["players"][target]
            victim["is_ghost"] = True
            role = victim.get("role", "?")
            self.voting_ui.trigger_expulsion(f"{victim['name']} a été expulsé !", f"Rôle révélé : {role}", (255, 110, 100))
            self.sounds.play("eject", volume=0.75)
            if role == "Saboteur":
                self.winner_info = ("Organisateurs", f"{victim['name']} (Saboteur) a été démasqué !")
                self.pending_expulsion = "GAME_OVER"
            elif role == "Inspecteur du Doyen":
                self.winner_info = ("Inspecteur du Doyen", f"{victim['name']} s'est fait expulser et gagne en solitaire !")
                self.pending_expulsion = "GAME_OVER"
            else:
                self.pending_expulsion = "PLAYING"

    def _move_with_collision(self, p_data, dx, dy, speed, dt):
        length = math.hypot(dx, dy)
        if length > 0:
            dx, dy = dx / length, dy / length
        step_x = dx * speed * dt
        step_y = dy * speed * dt
        is_ghost = p_data.get("is_ghost", False)

        if self.renderer.zone is not None and self.renderer.world_map is not None:
            p_data["x"], p_data["y"] = move_and_collide(
                p_data["x"], p_data["y"], step_x, step_y, self.renderer.zone, is_ghost=is_ghost
            )
            if self.portal_cooldown <= 0.0:
                prect = player_rect_from_center(p_data["x"], p_data["y"])
                transition = self.renderer.world_map.check_portal_transition(
                    self.renderer.zone_id, prect
                )
                if transition is not None:
                    target_zone, spawn_x, spawn_y = transition
                    self.renderer.set_zone(target_zone)
                    self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
                    self.game_state["zone_id"] = target_zone
                    p_data["x"], p_data["y"] = spawn_x, spawn_y
                    self.portal_cooldown = 0.35
                    self.sounds.play("portal", volume=0.7, cooldown_ms=250)
            return

        # Axe X (fallback)
        nx = p_data["x"] + step_x
        rect_x = pygame.Rect(nx - 14, p_data["y"] - 14, 28, 28)
        if is_ghost or not any(rect_x.colliderect(w) for w in self.renderer.wall_rects):
            p_data["x"] = max(20, min(self.renderer.map_width - 20, nx))

        # Axe Y (fallback)
        ny = p_data["y"] + step_y
        rect_y = pygame.Rect(p_data["x"] - 14, ny - 14, 28, 28)
        if is_ghost or not any(rect_y.colliderect(w) for w in self.renderer.wall_rects):
            p_data["y"] = max(20, min(self.renderer.map_height - 20, ny))

    def handle_movement(self, dt):
        keys = pygame.key.get_pressed()
        dx = (keys[pygame.K_d] or keys[pygame.K_RIGHT]) - (keys[pygame.K_q] or keys[pygame.K_a] or keys[pygame.K_LEFT])
        dy = (keys[pygame.K_s] or keys[pygame.K_DOWN]) - (keys[pygame.K_z] or keys[pygame.K_w] or keys[pygame.K_UP])

        if self.network is not None and not self.offline_test:
            self.network.move(dt, dx, dy)
            if dx != 0 or dy != 0:
                p_local = self.game_state["players"].get(self.local_player_id)
                if p_local and not p_local.get("is_ghost", False):
                    self.sounds.play("step", volume=0.35, cooldown_ms=260)
            return

        if dx != 0 or dy != 0:
            self.seq += 1
            self.outgoing_queue.put({"type": "MOVE", "dx": dx, "dy": dy, "seq": self.seq, "timestamp": time.time()})
            p_local = self.game_state["players"].get(self.local_player_id)
            if p_local:
                self._move_with_collision(p_local, dx, dy, 210.0, dt)
                if not p_local.get("is_ghost", False):
                    self.sounds.play("step", volume=0.35, cooldown_ms=260)

    # ---------- ÉCRANS MENU / LOBBY / ROLE / GAME OVER ----------
    def _draw_menu(self):
        self.screen.fill((22, 26, 38))
        title = self.title_font.render("CAMPUS FEST", True, (255, 220, 95))
        sub = self.font.render("Jeu Multijoueur 2D de Déduction Sociale", True, (185, 200, 225))
        self.screen.blit(title, (self.width // 2 - title.get_width() // 2, 58))
        self.screen.blit(sub, (self.width // 2 - sub.get_width() // 2, 108))

        card = pygame.Rect(312, 152, 400, 398)
        pygame.draw.rect(self.screen, (32, 38, 54), card, border_radius=14)
        pygame.draw.rect(self.screen, (88, 120, 175), card, 2, border_radius=14)

        fields = [("pseudo", "Pseudo :", self.input_pseudo, 178), ("ip", "Adresse IP Serveur :", self.input_ip, 252), ("port", "Port :", self.input_port, 326)]
        self.menu_rects = {}
        for key, lbl, val, y in fields:
            self.screen.blit(self.bold_font.render(lbl, True, (220, 228, 240)), (342, y))
            box = pygame.Rect(342, y + 26, 340, 38)
            active = self.active_field == key
            pygame.draw.rect(self.screen, (45, 52, 70), box, border_radius=6)
            pygame.draw.rect(self.screen, (110, 195, 255) if active else (75, 86, 110), box, 2, border_radius=6)
            cursor = "|" if active and (pygame.time.get_ticks() // 500) % 2 == 0 else ""
            self.screen.blit(self.font.render(val + cursor, True, (255, 255, 255)), (box.x + 12, box.y + 9))
            self.menu_rects[key] = box

        self.btn_offline = pygame.Rect(342, 420, 340, 44)
        self.btn_connect = pygame.Rect(342, 476, 340, 44)
        pygame.draw.rect(self.screen, (48, 155, 98), self.btn_offline, border_radius=8)
        pygame.draw.rect(self.screen, (62, 108, 195), self.btn_connect, border_radius=8)

        t1 = self.bold_font.render("Mode Test Hors-Ligne (Solo)", True, (255, 255, 255))
        t2 = self.bold_font.render("Connexion Serveur (Réseau)", True, (255, 255, 255))
        self.screen.blit(t1, (self.btn_offline.centerx - t1.get_width() // 2, self.btn_offline.y + 12))
        self.screen.blit(t2, (self.btn_connect.centerx - t2.get_width() // 2, self.btn_connect.y + 12))

        if self.menu_status:
            st = self.font.render(self.menu_status, True, (255, 175, 95))
            self.screen.blit(st, (self.width // 2 - st.get_width() // 2, 572))

    def _draw_lobby(self):
        self.screen.fill((22, 26, 38))
        title = self.title_font.render("SALON D'ATTENTE (LOBBY)", True, (255, 220, 95))
        self.screen.blit(title, (self.width // 2 - title.get_width() // 2, 34))

        left = pygame.Rect(78, 104, 468, 430)
        right = pygame.Rect(580, 104, 366, 430)
        pygame.draw.rect(self.screen, (32, 38, 54), left, border_radius=12)
        pygame.draw.rect(self.screen, (32, 38, 54), right, border_radius=12)

        self.screen.blit(self.sub_font.render("Joueurs connectés :", True, (220, 230, 245)), (left.x + 22, left.y + 18))
        y = left.y + 62
        for pid, p_data in self.game_state["players"].items():
            row = pygame.Rect(left.x + 20, y, left.width - 40, 48)
            pygame.draw.rect(self.screen, (44, 52, 72), row, border_radius=8)
            pygame.draw.circle(self.screen, tuple(p_data["color"]), (row.x + 26, row.centery), 13)
            display_name = p_data["name"] + (" (HOST)" if p_data.get("is_host") else "")
            self.screen.blit(self.bold_font.render(display_name, True, (255, 255, 255)), (row.x + 52, row.y + 14))
            is_rdy = p_data.get("ready", False)
            badge_col = (70, 220, 120) if is_rdy else (200, 150, 70)
            badge_surf = self.font.render("PRÊT" if is_rdy else "EN ATTENTE", True, badge_col)
            self.screen.blit(badge_surf, (row.right - badge_surf.get_width() - 16, row.y + 14))
            y += 58

        self.screen.blit(self.sub_font.render("Choisis ta couleur :", True, (220, 230, 245)), (right.x + 22, right.y + 18))
        self.color_circles = []
        for idx, col in enumerate(self.PALETTE):
            cx = right.x + 76 + (idx % 3) * 105
            cy = right.y + 108 + (idx // 3) * 78
            pygame.draw.circle(self.screen, col, (cx, cy), 26)
            if idx == self.selected_color_idx:
                pygame.draw.circle(self.screen, (255, 255, 255), (cx, cy), 31, 3)
            self.color_circles.append((cx, cy, idx))

        # Saboteur count selector (- / +), visible to all, editable only by Host
        is_host = self.offline_test or (self.host_id is not None and self.local_player_id == self.host_id)
        sab_row = pygame.Rect(right.x + 32, right.y + 190, 302, 38)
        pygame.draw.rect(self.screen, (42, 50, 70), sab_row, border_radius=8)
        sab_lbl = self.bold_font.render(f"Saboteurs : {self.saboteur_count}", True, (245, 220, 110))
        self.screen.blit(sab_lbl, (sab_row.x + 14, sab_row.y + 9))
        self.btn_sab_minus = pygame.Rect(sab_row.right - 82, sab_row.y + 5, 34, 28) if is_host else None
        self.btn_sab_plus = pygame.Rect(sab_row.right - 40, sab_row.y + 5, 34, 28) if is_host else None
        if is_host:
            pygame.draw.rect(self.screen, (75, 88, 120), self.btn_sab_minus, border_radius=5)
            pygame.draw.rect(self.screen, (75, 88, 120), self.btn_sab_plus, border_radius=5)
            m_s = self.bold_font.render("-", True, (255, 255, 255))
            p_s = self.bold_font.render("+", True, (255, 255, 255))
            self.screen.blit(m_s, (self.btn_sab_minus.centerx - m_s.get_width() // 2, self.btn_sab_minus.centery - m_s.get_height() // 2))
            self.screen.blit(p_s, (self.btn_sab_plus.centerx - p_s.get_width() // 2, self.btn_sab_plus.centery - p_s.get_height() // 2))

        self.btn_ready = pygame.Rect(right.x + 32, right.y + 240, 302, 44)
        self.btn_launch = pygame.Rect(right.x + 32, right.y + 298, 302, 48) if is_host else None
        self.btn_back = pygame.Rect(right.x + 32, right.y + 360, 302, 40)

        pygame.draw.rect(self.screen, (60, 120, 195), self.btn_ready, border_radius=8)
        if is_host:
            pygame.draw.rect(self.screen, (48, 165, 98), self.btn_launch, border_radius=8)
        else:
            wait_box = pygame.Rect(right.x + 32, right.y + 298, 302, 48)
            pygame.draw.rect(self.screen, (42, 48, 66), wait_box, border_radius=8)
            w_txt = self.font.render("En attente de l'hôte...", True, (185, 198, 220))
            self.screen.blit(w_txt, (wait_box.centerx - w_txt.get_width() // 2, wait_box.centery - w_txt.get_height() // 2))
        pygame.draw.rect(self.screen, (95, 70, 82), self.btn_back, border_radius=8)

        btn_list = [(self.btn_ready, "Basculer Prêt / Attente"), (self.btn_back, "Retour Menu")]
        if is_host:
            btn_list.insert(1, (self.btn_launch, "Lancer la partie"))
        for rect, label in btn_list:
            surf = self.bold_font.render(label, True, (255, 255, 255))
            self.screen.blit(surf, (rect.centerx - surf.get_width() // 2, rect.centery - surf.get_height() // 2))

    def _draw_role_reveal(self):
        self.screen.fill((16, 18, 28))
        role = self.game_state["players"].get(self.local_player_id, {}).get("role", "Photographe")
        faction, desc, col = self.ROLE_DESCRIPTIONS.get(role, ("Organisateurs", "", (100, 190, 255)))
        t0 = self.sub_font.render("TON RÔLE SECRET EST :", True, (210, 215, 230))
        t1 = self.title_font.render(role.upper(), True, col)
        t2 = self.bold_font.render(f"Camp : {faction}", True, (235, 240, 250))
        t3 = self.font.render(desc, True, (200, 210, 225))
        t4 = self.font.render(f"Début dans {max(1, int(math.ceil(self.role_reveal_timer)))}s (ou clique pour passer)", True, (145, 155, 175))
        for surf, yy in ((t0, 185), (t1, 245), (t2, 315), (t3, 360), (t4, 460)):
            self.screen.blit(surf, (self.width // 2 - surf.get_width() // 2, yy))

    def _draw_game_over(self):
        self.screen.fill((20, 22, 34))
        winner, reason = self.winner_info
        col = (255, 95, 95) if "Saboteurs" in winner else ((255, 215, 75) if "Inspecteur" in winner else (90, 235, 130))
        t1 = self.title_font.render(f"VICTOIRE : {winner.upper()}", True, col)
        t2 = self.font.render(reason, True, (220, 225, 240))
        self.screen.blit(t1, (self.width // 2 - t1.get_width() // 2, 48))
        self.screen.blit(t2, (self.width // 2 - t2.get_width() // 2, 98))

        panel = pygame.Rect(162, 146, 700, 366)
        pygame.draw.rect(self.screen, (32, 38, 54), panel, border_radius=12)
        y = panel.y + 24
        for p_data in self.game_state["players"].values():
            pygame.draw.circle(self.screen, tuple(p_data["color"]), (panel.x + 42, y + 16), 12)
            txt = f"{p_data['name']}   —   {p_data.get('role', '?')}   ({'Éliminé' if p_data.get('is_ghost') else 'Vivant'})"
            self.screen.blit(self.bold_font.render(txt, True, (240, 244, 250)), (panel.x + 70, y + 6))
            y += 54

        self.btn_replay = pygame.Rect(272, 542, 220, 46)
        self.btn_menu = pygame.Rect(532, 542, 220, 46)
        pygame.draw.rect(self.screen, (48, 165, 98), self.btn_replay, border_radius=8)
        pygame.draw.rect(self.screen, (72, 102, 165), self.btn_menu, border_radius=8)
        for rect, lbl in ((self.btn_replay, "Rejouer"), (self.btn_menu, "Menu Principal")):
            s = self.bold_font.render(lbl, True, (255, 255, 255))
            self.screen.blit(s, (rect.centerx - s.get_width() // 2, rect.centery - s.get_height() // 2))

    # ---------- BOUCLE PRINCIPALE ----------
    def run(self):
        running = True
        while running:
            dt = self.clock.tick(60) / 1000.0
            self.process_network_events()
            if self.offline_test:
                self.simulate_offline_server(dt)

            if self.flash_active_timer > 0:
                self.flash_active_timer = max(0.0, self.flash_active_timer - dt)
            if self.flash_cooldown > 0:
                self.flash_cooldown = max(0.0, self.flash_cooldown - dt)
            if self.portal_cooldown > 0:
                self.portal_cooldown = max(0.0, self.portal_cooldown - dt)
            if self.phone_alert_timer > 0:
                self.phone_alert_timer = max(0.0, self.phone_alert_timer - dt)
                if self.phone_alert_timer <= 0:
                    self.game_state["phone_alert"] = None
            if self.coop_timer is not None:
                self.coop_timer = max(0.0, self.coop_timer - dt)
                if self.coop_timer <= 0:
                    self.coop_timer = None
                    self.game_state["phone_alert"] = "Coop expirée (15s)"
                    self.phone_alert_timer = 2.5
                    self.sounds.play("phone_alert", volume=0.7)

            sab_t = self.game_state.get("sabotage_timer")
            if self.app_state == "PLAYING" and sab_t is not None and 0.0 < sab_t <= 10.0:
                self.sounds.play("alarm_tick", volume=0.65, cooldown_ms=1000)

            if self.app_state == "ROLE_REVEAL":
                self.role_reveal_timer -= dt
                if self.role_reveal_timer <= 0:
                    self.app_state = "PLAYING"
                    self.sounds.play_music("game")

            settings_btn_visible = self.app_state in ("MENU", "LOBBY", "GAME_OVER") or (
                self.app_state == "PLAYING" and not self.active_minigame and not self.map_overlay.is_open
            )

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                    continue

                if event.type == pygame.KEYDOWN and event.key == pygame.K_F9:
                    muted = self.sounds.toggle_mute()
                    self.game_state["phone_alert"] = "Son coupé" if muted else "Son activé"
                    self.phone_alert_timer = 1.8
                    continue

                if event.type == pygame.KEYDOWN and event.key == pygame.K_F10:
                    if self.chars_viewer.is_open:
                        self.chars_viewer.is_open = False
                        self._return_to_settings = False
                        self.settings_ui.is_open = True
                    else:
                        self.settings_ui.is_open = not self.settings_ui.is_open
                        self.settings_ui.dragging_key = None
                        if self.settings_ui.is_open:
                            self.map_overlay.is_open = False
                    self.sounds.play("ui_click", volume=0.55)
                    continue

                # Galerie Personnages ouverte
                if self.chars_viewer.is_open:
                    self.chars_viewer.handle_event(event)
                    if not self.chars_viewer.is_open and self._return_to_settings:
                        self._return_to_settings = False
                        self.settings_ui.is_open = True
                    continue

                # Icone ou panneau Parametres
                s_res = self.settings_ui.handle_event(event, allow_button_click=settings_btn_visible)
                if s_res == "OPEN_CHARACTERS":
                    self.settings_ui.is_open = False
                    self.settings_ui.dragging_key = None
                    self._return_to_settings = True
                    self.chars_viewer.is_open = True
                    continue
                if s_res:
                    continue

                # Raccourci rapide [F1] vers les fiches personnages
                if (
                    event.type == pygame.KEYDOWN
                    and event.key == pygame.K_F1
                    and settings_btn_visible
                ):
                    self._return_to_settings = False
                    self.chars_viewer.is_open = True
                    self.sounds.play("ui_click", volume=0.6)
                    continue

                if self.app_state == "MENU":
                    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        for key, rect in getattr(self, "menu_rects", {}).items():
                            if rect.collidepoint(event.pos):
                                self.active_field = key
                        if hasattr(self, "btn_offline") and self.btn_offline.collidepoint(event.pos):
                            self.sounds.play("ui_click", volume=0.65)
                            self.offline_test = True
                            self.lobby_host_id = None
                            self.menu_status = ""
                            self._init_demo_players()
                            self.app_state = "LOBBY"
                        elif hasattr(self, "btn_connect") and self.btn_connect.collidepoint(event.pos):
                            self.sounds.play("ui_click", volume=0.65)
                            if self.external_network:
                                self.offline_test = False
                                self.outgoing_queue.put({"type": "JOIN", "name": self.input_pseudo, "ip": self.input_ip, "port": self.input_port})
                                self.app_state = "LOBBY"
                            else:
                                self._connect_to_server()
                    elif event.type == pygame.KEYDOWN:
                        cur = getattr(self, f"input_{self.active_field}")
                        if event.key == pygame.K_BACKSPACE:
                            setattr(self, f"input_{self.active_field}", cur[:-1])
                        elif event.unicode and event.unicode.isprintable() and len(cur) < 22:
                            setattr(self, f"input_{self.active_field}", cur + event.unicode)

                elif self.app_state == "LOBBY":
                    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        for cx, cy, idx in getattr(self, "color_circles", []):
                            if math.hypot(event.pos[0] - cx, event.pos[1] - cy) <= 28:
                                self.selected_color_idx = idx
                                if self.local_player_id in self.game_state["players"]:
                                    self.game_state["players"][self.local_player_id]["color"] = self.PALETTE[idx]
                                if self.network is not None and not self.offline_test:
                                    self.network.send(p.make(p.SET_COLOR, color_idx=idx))
                                self.sounds.play("ui_click", volume=0.6)
                        if getattr(self, "btn_sab_minus", None) and self.btn_sab_minus.collidepoint(event.pos):
                            new_val = max(1, self.saboteur_count - 1)
                            if self.network is not None and not self.offline_test:
                                self.network.send(p.make(p.SET_LOBBY_CONFIG, saboteur_count=new_val))
                            else:
                                self.saboteur_count = new_val
                            self.sounds.play("ui_click", volume=0.6)
                        elif getattr(self, "btn_sab_plus", None) and self.btn_sab_plus.collidepoint(event.pos):
                            new_val = min(3, self.saboteur_count + 1)
                            if self.network is not None and not self.offline_test:
                                self.network.send(p.make(p.SET_LOBBY_CONFIG, saboteur_count=new_val))
                            else:
                                self.saboteur_count = new_val
                            self.sounds.play("ui_click", volume=0.6)
                        elif hasattr(self, "btn_ready") and self.btn_ready.collidepoint(event.pos):
                            self.local_ready = not self.local_ready
                            if self.local_player_id in self.game_state["players"]:
                                self.game_state["players"][self.local_player_id]["ready"] = self.local_ready
                            if self.network is not None and not self.offline_test:
                                self.network.send(p.make(p.SET_READY, ready=self.local_ready))
                            self.sounds.play("ui_click", volume=0.7)
                        elif getattr(self, "btn_launch", None) and self.btn_launch.collidepoint(event.pos):
                            self.sounds.play("ui_click")
                            if self.network is not None and not self.offline_test:
                                self.network.send(p.make(p.START_GAME))
                            else:
                                self._close_overlays()
                                self.role_reveal_timer = 3.0
                                self.app_state = "ROLE_REVEAL"
                                self.sounds.play("role_reveal", volume=0.8)
                        elif hasattr(self, "btn_back") and self.btn_back.collidepoint(event.pos):
                            self.sounds.play("ui_click")
                            self._disconnect_network()
                            self.lobby_host_id = None
                            self.sounds.set_music_ducking(False)
                            self.sounds.play_music("menu")
                            self.app_state = "MENU"

                elif self.app_state == "ROLE_REVEAL":
                    if event.type in (pygame.MOUSEBUTTONDOWN, pygame.KEYDOWN):
                        self.sounds.play("ui_click", volume=0.6)
                        self.app_state = "PLAYING"
                        self.sounds.play_music("game")

                elif self.app_state == "PLAYING":
                    if self.active_minigame:
                        self.active_minigame.handle_event(event)
                        if self.active_minigame.completed:
                            self._complete_active_minigame()
                        elif self.active_minigame.cancelled:
                            self.sounds.play("task_close", volume=0.7)
                            self.active_minigame = None
                    else:
                        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                            if self.map_overlay.is_open:
                                local_p = self.game_state["players"].get(self.local_player_id, {})
                                clicked_zone = self.map_overlay.handle_click(
                                    event.pos, bool(local_p.get("is_ghost", False))
                                )
                                if clicked_zone is not None:
                                    if self.network is not None and not self.offline_test:
                                        self.network.send(
                                            p.make(
                                                p.USE_ABILITY,
                                                ability="ghost_teleport",
                                                zone_id=clicked_zone,
                                            )
                                        )
                                    elif self.renderer.world_map is not None:
                                        target_z = self.renderer.set_zone(clicked_zone)
                                        if target_z is not None:
                                            self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
                                            self.game_state["zone_id"] = clicked_zone
                                            if target_z.spawns:
                                                sp = next(iter(target_z.spawns.values()))
                                                local_p["x"], local_p["y"] = sp.x, sp.y
                                            else:
                                                local_p["x"], local_p["y"] = target_z.width * 0.5, target_z.height * 0.5
                                    self.sounds.play("portal", volume=0.7, cooldown_ms=250)
                                    self.map_overlay.is_open = False
                            elif self.coop_cancel_rect and self.coop_cancel_rect.collidepoint(event.pos):
                                self.coop_timer = None
                            elif self.sabotage_btn_rects:
                                for sab_kind, srect in self.sabotage_btn_rects.items():
                                    if srect.collidepoint(event.pos):
                                        if self.network is not None and not self.offline_test:
                                            self.network.send(p.make(p.TRIGGER_SABOTAGE, kind=sab_kind))
                                        break
                                self.sounds.play("ui_click", volume=0.7)
                        elif event.type == pygame.KEYDOWN:
                            if event.key == pygame.K_TAB:
                                self.map_overlay.is_open = not self.map_overlay.is_open
                                self.sounds.play("map_toggle", volume=0.6)
                            elif self.network is not None and not self.offline_test and event.key in (pygame.K_k, pygame.K_SPACE):
                                self.network.send(p.make(p.KILL_ATTEMPT))
                            elif self.network is not None and not self.offline_test and event.key == pygame.K_r:
                                self.network.send(p.make(p.REPORT_BODY))
                            elif event.key == pygame.K_m:
                                if self.network is not None and not self.offline_test:
                                    self.network.send(p.make(p.EMERGENCY_MEETING))
                                elif self.offline_test:
                                    caller = self.game_state["players"][self.local_player_id]["name"]
                                    self._start_meeting_local(caller, "Urgence / Signalement")
                            elif event.key == pygame.K_e:
                                local_p = self.game_state["players"].get(self.local_player_id, {})
                                near_task = None
                                for t in self.game_state.get("tasks") or []:
                                    if (
                                        isinstance(t, dict)
                                        and not t.get("completed", False)
                                        and t.get("zone_id") == self.renderer.zone_id
                                        and math.hypot(t["x"] - local_p.get("x", 0.0), t["y"] - local_p.get("y", 0.0)) <= 60.0
                                    ):
                                        near_task = t
                                        break
                                if near_task is not None:
                                    tid = str(near_task.get("task_id", "T1"))
                                    self.active_minigame = create_task_minigame(tid, sounds=self.sounds)
                                    self.sounds.play("task_open", volume=0.8)
                                elif self.network is not None and not self.offline_test:
                                    active_sab = self.game_state.get("active_sabotage")
                                    if isinstance(active_sab, dict):
                                        sab_id = active_sab.get("id") or active_sab.get("kind", "S1")
                                        has_ext = bool(active_sab.get("has_extinguisher", False))
                                        # S4 stage 1 guard: pressing E at Print Room without extinguisher shows hint
                                        if (
                                            sab_id == "S4"
                                            and not has_ext
                                            and self.renderer.zone_id == "room3_print"
                                            and math.hypot(489.0 - local_p.get("x", 0.0), 178.0 - local_p.get("y", 0.0)) <= 60.0
                                        ):
                                            self.game_state["phone_alert"] = "Allez chercher l'extincteur au Stockage"
                                            self.phone_alert_timer = 3.0
                                        else:
                                            for pt in active_sab.get("repair_points", []):
                                                if (
                                                    pt.get("zone") == self.renderer.zone_id
                                                    and math.hypot(pt["x"] - local_p.get("x", 0.0), pt["y"] - local_p.get("y", 0.0)) <= 60.0
                                                ):
                                                    if sab_id == "S4" and not has_ext:
                                                        # Stage 1: immediate pickup at Storage (does NOT end S4)
                                                        self.network.send(p.make(p.REPAIR_SABOTAGE, sabotage_id="S4", step="pickup"))
                                                        self.game_state["phone_alert"] = "Extincteur récupéré ! Direction Imprimerie"
                                                        self.phone_alert_timer = 3.0
                                                        self.sounds.play("ui_click", volume=0.8)
                                                    elif sab_id == "S4":
                                                        self.active_minigame = create_sabotage_minigame(
                                                            sab_id,
                                                            sounds=self.sounds,
                                                            has_extinguisher=True,
                                                        )
                                                        self.sounds.play("task_open", volume=0.8)
                                                    else:
                                                        self.active_minigame = create_sabotage_minigame(sab_id, sounds=self.sounds)
                                                        self.sounds.play("task_open", volume=0.8)
                                                    break
                            elif event.key == pygame.K_1:
                                self.active_minigame = AudioMixerMinigame(sounds=self.sounds)
                                self.sounds.play("task_open", volume=0.8)
                            elif event.key == pygame.K_2:
                                self.active_minigame = TicketPrinterMinigame(sounds=self.sounds)
                                self.sounds.play("task_open", volume=0.8)
                            elif event.key == pygame.K_3:
                                self.active_minigame = ProjectorMinigame(sounds=self.sounds)
                                self.sounds.play("task_open", volume=0.8)
                            elif event.key == pygame.K_4:
                                self.active_minigame = WiringMinigame(sounds=self.sounds)
                                self.sounds.play("task_open", volume=0.8)
                            elif event.key == pygame.K_f and self.flash_cooldown <= 0:
                                local_p = self.game_state["players"][self.local_player_id]
                                mx, my = pygame.mouse.get_pos()
                                self.flash_angle = math.atan2(my - (local_p["y"] - self.renderer.camera_y), mx - (local_p["x"] - self.renderer.camera_x))
                                self.flash_active_timer = 2.0
                                self.flash_cooldown = 30.0
                                self.sounds.play("flash")
                                self.outgoing_queue.put({"type": "PHOTO_FLASH", "angle": self.flash_angle})
                            elif event.key == pygame.K_b and self.offline_test:
                                if self.game_state.get("sabotage_timer"):
                                    self.game_state["sabotage_timer"] = None
                                    self.game_state["blackout"] = False
                                    self.sounds.play("sabotage_fixed")
                                else:
                                    self.game_state["sabotage_timer"] = 45.0
                                    self.game_state["blackout"] = True
                                    self.game_state["phone_alert"] = "Coupure électrique (Local) !"
                                    self.phone_alert_timer = 4.0
                                    self.sounds.play("sabotage")
                            elif event.key == pygame.K_c and self.offline_test:
                                if self.coop_timer:
                                    self.coop_timer = None
                                    self.sounds.play("ui_click", volume=0.6)
                                else:
                                    self.coop_timer = 15.0
                                    self.sounds.play("phone_alert", volume=0.7)
                            elif event.key == pygame.K_g and self.offline_test:
                                lp = self.game_state["players"][self.local_player_id]
                                lp["is_ghost"] = not lp["is_ghost"]
                                self.sounds.play("ghost", volume=0.6)
                            elif event.key == pygame.K_m and self.offline_test:
                                caller = self.game_state["players"][self.local_player_id]["name"]
                                self._start_meeting_local(caller, "Urgence / Signalement")
                            elif event.key == pygame.K_v and self.offline_test:
                                self._close_overlays()
                                self.winner_info = ("Organisateurs", "Démonstration de l'écran de fin de partie.")
                                self.app_state = "GAME_OVER"
                                self._play_game_over_sound(self.winner_info[0])

                elif self.app_state == "MEETING":
                    local_p = self.game_state["players"].get(self.local_player_id, {})
                    self.voting_ui.handle_event(event, local_p.get("is_ghost", False))
                    if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                        self.sounds.play("ui_click", volume=0.6)
                        self.sounds.set_music_ducking(False)
                        self.app_state = "PLAYING"

                elif self.app_state == "GAME_OVER":
                    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        if hasattr(self, "btn_replay") and self.btn_replay.collidepoint(event.pos):
                            self.sounds.play("ui_click")
                            self.sounds.set_music_ducking(False)
                            self.sounds.play_music("menu")
                            self._init_demo_players()
                            self.app_state = "LOBBY"
                        elif hasattr(self, "btn_menu") and self.btn_menu.collidepoint(event.pos):
                            self.sounds.play("ui_click")
                            self.sounds.set_music_ducking(False)
                            self.sounds.play_music("menu")
                            self.app_state = "MENU"

            # ---------- RENDU ----------
            if self.app_state == "MENU":
                self._draw_menu()
            elif self.app_state == "LOBBY":
                self._draw_lobby()
            elif self.app_state == "ROLE_REVEAL":
                self._draw_role_reveal()
            elif self.app_state == "PLAYING":
                if (
                    not self.active_minigame
                    and not self.chars_viewer.is_open
                    and not self.map_overlay.is_open
                    and not self.settings_ui.is_open
                ):
                    self.handle_movement(dt)
                elif self.active_minigame:
                    self.active_minigame.update(dt)
                    if self.active_minigame.completed:
                        self._complete_active_minigame()

                local_p = self.game_state["players"].get(self.local_player_id, {"x": 580, "y": 540, "is_ghost": False, "role": ""})
                self.renderer.update_camera(local_p["x"], local_p["y"])
                cam = self.renderer.draw_world(self.screen, self.game_state, self.local_player_id)

#                if not local_p.get("is_ghost", False):
 #                   self.raycaster.draw_fog(self.screen, (local_p["x"], local_p["y"]), cam, 270, self.game_state.get("blackout", False))

                if self.flash_active_timer > 0:
                    self.renderer.draw_photographer_flash(self.screen, (local_p["x"], local_p["y"]), cam, self.flash_angle, self.game_state["players"], self.local_player_id)

                local_role_str = str(local_p.get("role", "")).lower()
                is_saboteur_local = local_role_str in ("saboteur", "colporteur")
                sab_kind_active = self.game_state.get("sabotage_kind") or ("blackout" if self.game_state.get("blackout") else None)
                active_sab_obj = self.game_state.get("active_sabotage") or {}
                self.renderer.draw_sabotage_effects(
                    self.screen,
                    sab_kind_active,
                    self.game_state.get("sabotage_timer"),
                    (local_p["x"], local_p["y"]),
                    cam,
                    is_saboteur=is_saboteur_local,
                    has_extinguisher=bool(active_sab_obj.get("has_extinguisher", False)),
                )

                self.coop_cancel_rect = self.renderer.draw_hud(
                    self.screen,
                    self.game_state.get("progress", 0.0),
                    self.ping_ms,
                    self.game_state.get("sabotage_timer"),
                    self.game_state.get("sabotage_pos"),
                    (local_p["x"], local_p["y"]),
                    self.game_state.get("phone_alert"),
                    local_p.get("role", ""),
                    self.flash_cooldown,
                    local_p.get("role") == "Photographe",
                    self.coop_timer,
                    self.offline_test,
                    sabotage_title=self.game_state.get("sabotage_title", ""),
                    sabotage_location=self.game_state.get("sabotage_location", ""),
                    comms_down=(self.tasks_hidden and not is_saboteur_local),
                )
                self.map_overlay.draw_corner_badge(self.screen, self.renderer.zone_id)

                # Compact Task List Panel (left side; hidden during S3 comms_down for crew)
                tasks_list = self.game_state.get("tasks") or []
                if tasks_list and (not self.tasks_hidden or is_saboteur_local):
                    panel_h = 30 + len(tasks_list) * 24
                    tpanel = pygame.Surface((230, panel_h), pygame.SRCALPHA)
                    pygame.draw.rect(tpanel, (20, 24, 36, 195), tpanel.get_rect(), border_radius=8)
                    pygame.draw.rect(tpanel, (250, 204, 21, 200), tpanel.get_rect(), 1, border_radius=8)
                    title_lbl = "TÂCHES (Optionnel)" if is_saboteur_local else "MES TÂCHES"
                    tpanel.blit(self.bold_font.render(title_lbl, True, (250, 204, 21)), (10, 6))
                    for idx, task in enumerate(tasks_list):
                        done = bool(task.get("completed", False))
                        tid = str(task.get("task_id", "?"))
                        zname = str(task.get("zone_id", "")).replace("_", " ")[:16]
                        mark = "✓" if done else "•"
                        col = (100, 235, 130) if done else (235, 240, 248)
                        tpanel.blit(self.font.render(f"{mark} {tid} ({zname})", True, col), (10, 28 + idx * 24))
                    self.screen.blit(tpanel, (20, 136))

                # Saboteur-only Sabotage Panel (never shown to Crew)
                self.sabotage_btn_rects = {}
                if is_saboteur_local:
                    sab_specs = [
                        ("S1: Élec.", "blackout"),
                        ("S2: Gaz", "toxic_gas"),
                        ("S3: Comms", "comms_down"),
                        ("S4: Feu", "fire_print_room"),
                    ]
                    sab_active = self.game_state.get("sabotage_timer") is not None
                    on_cd = self.sabotage_cooldown > 0.0
                    disabled = sab_active or on_cd
                    sx0, sy0 = self.width - 150, 56
                    hdr = f"SABOTAGE ({int(math.ceil(self.sabotage_cooldown))}s)" if on_cd else ("ACTIF" if sab_active else "SABOTAGES")
                    hdr_surf = self.bold_font.render(hdr, True, (255, 120, 120))
                    self.screen.blit(hdr_surf, (sx0, sy0))
                    for idx, (label, skind) in enumerate(sab_specs):
                        btn = pygame.Rect(sx0, sy0 + 24 + idx * 34, 130, 28)
                        self.sabotage_btn_rects[skind] = btn
                        bg = (75, 45, 50) if disabled else (175, 48, 48)
                        pygame.draw.rect(self.screen, bg, btn, border_radius=6)
                        pygame.draw.rect(self.screen, (255, 130, 130) if not disabled else (120, 90, 95), btn, 1, border_radius=6)
                        lsurf = self.font.render(label, True, (215, 215, 215) if disabled else (255, 255, 255))
                        self.screen.blit(lsurf, (btn.centerx - lsurf.get_width() // 2, btn.centery - lsurf.get_height() // 2))

                if not self.offline_test:
                    bar = pygame.Rect(0, self.height - 28, self.width, 28)
                    pygame.draw.rect(self.screen, (15, 18, 28), bar)
                    hint = "[ZQSD/Flèches] Bouger  |  [E] Tâche/Réparer  |  [M] Réunion  |  [R] Signaler  |  [K] Éliminer  |  [TAB] Carte"
                    hint_surf = self.renderer.small_font.render(hint, True, (200, 215, 235))
                    self.screen.blit(hint_surf, (self.width // 2 - hint_surf.get_width() // 2, self.height - 21))
                if self.map_overlay.is_open:
                    active_sab = self.game_state.get("active_sabotage")
                    sab_zones = (
                        [pt["zone"] for pt in active_sab.get("repair_points", []) if pt.get("zone")]
                        if isinstance(active_sab, dict)
                        else []
                    )
                    self.map_overlay.draw(
                        self.screen,
                        self.renderer.zone_id,
                        tasks=self.game_state.get("tasks"),
                        is_ghost=bool(local_p.get("is_ghost", False)),
                        sabotage_zone=self.game_state.get("sabotage_zone"),
                        sabotage_zones=sab_zones,
                    )
                if self.active_minigame:
                    self.active_minigame.draw(self.screen)

            elif self.app_state == "MEETING":
                local_p = self.game_state["players"].get(self.local_player_id, {})
                self.voting_ui.draw(self.screen, self.game_state["players"], local_p.get("is_ghost", False), self.meeting_timer)

            elif self.app_state == "GAME_OVER":
                self._draw_game_over()

            if settings_btn_visible:
                self.settings_ui.draw_button(self.screen)

            self.settings_ui.draw_overlay(self.screen)
            self.chars_viewer.draw_overlay(self.screen)

            pygame.display.flip()

        self._disconnect_network()
        pygame.quit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Campus Fest Client")
    parser.add_argument("--host", default="127.0.0.1", help="Adresse du serveur")
    parser.add_argument("--port", default="8765", help="Port du serveur")
    args = parser.parse_args()

    client = CampusFestClient(default_host=args.host, default_port=args.port)
    client.run()