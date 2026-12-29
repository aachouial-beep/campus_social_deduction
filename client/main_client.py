import math
import os
import queue
import random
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
)
from client.ui_voting import VotingUI
from client.characters_viewer import CharactersViewer
from client.campus_map_overlay import CampusMapOverlay
from server.logic_interface import apply_movement
from server.physics import move_and_collide, player_rect_from_center
from shared import protocol as p


class SoundManager:
    """Charge les bruitages depuis assets/audio/ sans jamais planter s'ils manquent."""

    def __init__(self, folder="assets/audio"):
        self.sounds = {}
        try:
            pygame.mixer.init()
            for name in ("step", "task_ok", "sabotage", "report", "flash", "kill"):
                for ext in (".wav", ".ogg"):
                    path = os.path.join(folder, name + ext)
                    if os.path.exists(path):
                        self.sounds[name] = pygame.mixer.Sound(path)
                        break
        except Exception:
            pass

    def play(self, name):
        snd = self.sounds.get(name)
        if snd:
            try:
                snd.play()
            except Exception:
                pass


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

    def __init__(self, incoming_queue=None, outgoing_queue=None):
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
        self.renderer = GameRenderer(self.width, self.height)
        self.raycaster = FOVRaycaster(self.width, self.height)
        self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
        self.voting_ui = VotingUI(self.width, self.height, self.outgoing_queue)
        self.chars_viewer = CharactersViewer(self.width, self.height)
        self.map_overlay = CampusMapOverlay(
            self.width, self.height, self.renderer.world_map
        )

        # Machine à états : MENU -> LOBBY -> ROLE_REVEAL -> PLAYING -> MEETING -> GAME_OVER
        self.app_state = "MENU"
        self.local_player_id = "local"
        self.seq = 0
        self.ping_ms = 24
        self.active_minigame = None

        # Champs Menu
        self.input_pseudo = "Akram"
        self.input_ip = "127.0.0.1"
        self.input_port = "8765"
        self.active_field = "pseudo"
        self.selected_color_idx = 0
        self.menu_status = ""
        self.local_ready = False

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

    def _start_meeting_local(self, caller, reason):
        self.app_state = "MEETING"
        self.active_minigame = None
        self.chars_viewer.is_open = False
        self.meeting_timer = 30.0
        self.bot_vote_timer = None
        self.pending_expulsion = None
        self.voting_ui.start_meeting(caller, reason)
        self.sounds.play("report")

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
            self.app_state = "MENU"
        elif mtype == "DISCONNECTED":
            if self.network is not None and not self.offline_test:
                self.menu_status = "Déconnecté du serveur."
        elif mtype == p.WELCOME:
            self.local_player_id = msg["player_id"]
        elif mtype == p.LOBBY_UPDATE:
            players_dict = {}
            for pl in msg.get("players", []):
                pid = pl["id"]
                players_dict[pid] = {
                    "id": pid,
                    "name": pl.get("name", f"Joueur {pid}"),
                    "color": self.PALETTE[(pid - 1) % len(self.PALETTE)],
                    "ready": True,
                    "x": 0.0,
                    "y": 0.0,
                    "is_ghost": False,
                }
            self.game_state["players"] = players_dict
        elif mtype == p.GAME_STARTED:
            self.chars_viewer.is_open = False
            self.role_reveal_timer = 2.0
            self.app_state = "ROLE_REVEAL"
        elif mtype == p.STATE_UPDATE:
            viewer_zone = msg.get("zone_id")
            if viewer_zone:
                if viewer_zone != self.renderer.zone_id and self.renderer.world_map is not None:
                    self.renderer.set_zone(viewer_zone)
                    self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
                self.game_state["zone_id"] = viewer_zone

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
            if "task_progress" in msg and isinstance(msg["task_progress"], dict):
                self.game_state["progress"] = msg["task_progress"].get("ratio", 0.0)
            elif "progress" in msg:
                self.game_state["progress"] = msg["progress"]

            sab = msg.get("sabotage")
            if isinstance(sab, dict):
                self.game_state["sabotage_timer"] = sab.get("timer")
                self.game_state["blackout"] = sab.get("kind") == "blackout"
            elif "sabotage" in msg:
                self.game_state["sabotage_timer"] = None
                self.game_state["blackout"] = False

            if self.network is not None and self.network.ping_ms is not None:
                self.ping_ms = self.network.ping_ms
            elif "ping_ms" in msg:
                self.ping_ms = msg["ping_ms"]
        elif mtype == p.MEETING_STARTED:
            self._start_meeting_local(msg.get("caller", "?"), msg.get("reason", "Urgence"))
        elif mtype == p.CHAT_MSG:
            self.voting_ui.add_chat_message(str(msg.get("sender", "?")), msg.get("text", ""))
        elif mtype == "PLAYER_VOTED":
            self.voting_ui.mark_voted(msg.get("player_id"))
        elif mtype == p.VOTE_RESULT:
            ejected = msg.get("ejected")
            title = f"Joueur {ejected} expulsé !" if ejected is not None else "Personne n'est expulsé"
            self.voting_ui.trigger_expulsion(title, msg.get("subtitle", ""))
            self.app_state = "PLAYING"
        elif mtype == p.GAME_OVER:
            self.chars_viewer.is_open = False
            self.winner_info = (str(msg.get("winner", "?")), msg.get("reason", "Fin de partie"))
            self.app_state = "GAME_OVER"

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
                    self.chars_viewer.is_open = False
                    self.winner_info = ("Saboteurs", "Le sabotage critique n'a pas été réparé à temps !")
                    self.app_state = "GAME_OVER"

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
                    self.chars_viewer.is_open = False
                    self.app_state = "GAME_OVER"
                else:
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
                self.sounds.play("task_ok")
                if self.game_state["progress"] >= 1.0:
                    self.chars_viewer.is_open = False
                    self.winner_info = ("Organisateurs", "La scène est prête ! Toutes les tâches sont terminées.")
                    self.app_state = "GAME_OVER"

    def _resolve_offline_vote(self):
        target = getattr(self, "last_voted_target", "SKIP")
        self.last_voted_target = "SKIP"
        for pid, p in self.game_state["players"].items():
            if not p.get("is_ghost", False):
                self.voting_ui.mark_voted(pid)

        if target == "SKIP" or target not in self.game_state["players"]:
            self.voting_ui.trigger_expulsion("Personne n'est expulsé", "Égalité ou majorité Skip.", (190, 200, 220))
            self.pending_expulsion = "PLAYING"
        else:
            victim = self.game_state["players"][target]
            victim["is_ghost"] = True
            role = victim.get("role", "?")
            self.voting_ui.trigger_expulsion(f"{victim['name']} a été expulsé !", f"Rôle révélé : {role}", (255, 110, 100))
            if role == "Saboteur":
                self.winner_info = ("Organisateurs", f"{victim['name']} (Saboteur) a été démasqué !")
                self.pending_expulsion = "GAME_OVER"
            elif role == "Inspecteur du Doyen":
                self.winner_info = ("Inspecteur du Doyen", f"{victim['name']} s'est fait expulser et gagne en solitaire !")
                self.pending_expulsion = "GAME_OVER"
            else:
                self.pending_expulsion = "PLAYING"

    def _move_with_collision(self, p, dx, dy, speed, dt):
        length = math.hypot(dx, dy)
        if length > 0:
            dx, dy = dx / length, dy / length
        step_x = dx * speed * dt
        step_y = dy * speed * dt
        is_ghost = p.get("is_ghost", False)

        if self.renderer.zone is not None and self.renderer.world_map is not None:
            p["x"], p["y"] = move_and_collide(
                p["x"], p["y"], step_x, step_y, self.renderer.zone, is_ghost=is_ghost
            )
            if self.portal_cooldown <= 0.0:
                prect = player_rect_from_center(p["x"], p["y"])
                transition = self.renderer.world_map.check_portal_transition(
                    self.renderer.zone_id, prect
                )
                if transition is not None:
                    target_zone, spawn_x, spawn_y = transition
                    self.renderer.set_zone(target_zone)
                    self.raycaster.load_walls_from_rects(self.renderer.wall_rects)
                    self.game_state["zone_id"] = target_zone
                    p["x"], p["y"] = spawn_x, spawn_y
                    self.portal_cooldown = 0.35
            return

        # Axe X (fallback)
        nx = p["x"] + step_x
        rect_x = pygame.Rect(nx - 14, p["y"] - 14, 28, 28)
        if is_ghost or not any(rect_x.colliderect(w) for w in self.renderer.wall_rects):
            p["x"] = max(20, min(self.renderer.map_width - 20, nx))

        # Axe Y (fallback)
        ny = p["y"] + step_y
        rect_y = pygame.Rect(p["x"] - 14, ny - 14, 28, 28)
        if is_ghost or not any(rect_y.colliderect(w) for w in self.renderer.wall_rects):
            p["y"] = max(20, min(self.renderer.map_height - 20, ny))

    def handle_movement(self, dt):
        keys = pygame.key.get_pressed()
        dx = (keys[pygame.K_d] or keys[pygame.K_RIGHT]) - (keys[pygame.K_q] or keys[pygame.K_a] or keys[pygame.K_LEFT])
        dy = (keys[pygame.K_s] or keys[pygame.K_DOWN]) - (keys[pygame.K_z] or keys[pygame.K_w] or keys[pygame.K_UP])

        if self.network is not None and not self.offline_test:
            self.network.move(dt, dx, dy)
            return

        if dx != 0 or dy != 0:
            self.seq += 1
            self.outgoing_queue.put({"type": "MOVE", "dx": dx, "dy": dy, "seq": self.seq, "timestamp": time.time()})
            p_local = self.game_state["players"].get(self.local_player_id)
            if p_local:
                self._move_with_collision(p_local, dx, dy, 210.0, dt)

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
        for pid, p in self.game_state["players"].items():
            row = pygame.Rect(left.x + 20, y, left.width - 40, 48)
            pygame.draw.rect(self.screen, (44, 52, 72), row, border_radius=8)
            pygame.draw.circle(self.screen, tuple(p["color"]), (row.x + 26, row.centery), 13)
            self.screen.blit(self.bold_font.render(p["name"], True, (255, 255, 255)), (row.x + 52, row.y + 14))
            badge_col = (70, 220, 120) if p.get("ready", True) else (200, 150, 70)
            self.screen.blit(self.font.render("PRÊT" if p.get("ready", True) else "EN ATTENTE", True, badge_col), (row.right - 108, row.y + 14))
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

        self.btn_ready = pygame.Rect(right.x + 32, right.y + 240, 302, 44)
        self.btn_launch = pygame.Rect(right.x + 32, right.y + 298, 302, 48)
        self.btn_back = pygame.Rect(right.x + 32, right.y + 360, 302, 40)

        pygame.draw.rect(self.screen, (60, 120, 195), self.btn_ready, border_radius=8)
        pygame.draw.rect(self.screen, (48, 165, 98), self.btn_launch, border_radius=8)
        pygame.draw.rect(self.screen, (95, 70, 82), self.btn_back, border_radius=8)

        for rect, label in ((self.btn_ready, "Basculer Prêt / Attente"), (self.btn_launch, "Lancer la partie"), (self.btn_back, "Retour Menu")):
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
        for p in self.game_state["players"].values():
            pygame.draw.circle(self.screen, tuple(p["color"]), (panel.x + 42, y + 16), 12)
            txt = f"{p['name']}   —   {p.get('role', '?')}   ({'Éliminé' if p.get('is_ghost') else 'Vivant'})"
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

            if self.app_state == "ROLE_REVEAL":
                self.role_reveal_timer -= dt
                if self.role_reveal_timer <= 0:
                    self.app_state = "PLAYING"

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                    continue

                if self.app_state in ("MENU", "LOBBY", "PLAYING") and (
                    self.chars_viewer.is_open or not self.active_minigame
                ):
                    if self.chars_viewer.handle_event(event):
                        continue

                if self.app_state == "MENU":
                    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        for key, rect in getattr(self, "menu_rects", {}).items():
                            if rect.collidepoint(event.pos):
                                self.active_field = key
                        if hasattr(self, "btn_offline") and self.btn_offline.collidepoint(event.pos):
                            self.offline_test = True
                            self.menu_status = ""
                            self._init_demo_players()
                            self.app_state = "LOBBY"
                        elif hasattr(self, "btn_connect") and self.btn_connect.collidepoint(event.pos):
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
                        if hasattr(self, "btn_ready") and self.btn_ready.collidepoint(event.pos):
                            self.local_ready = not self.local_ready
                            if self.local_player_id in self.game_state["players"]:
                                self.game_state["players"][self.local_player_id]["ready"] = self.local_ready
                        elif hasattr(self, "btn_launch") and self.btn_launch.collidepoint(event.pos):
                            if self.network is not None and not self.offline_test:
                                self.network.send(p.make(p.START_GAME))
                            else:
                                self.chars_viewer.is_open = False
                                self.role_reveal_timer = 3.0
                                self.app_state = "ROLE_REVEAL"
                        elif hasattr(self, "btn_back") and self.btn_back.collidepoint(event.pos):
                            self._disconnect_network()
                            self.app_state = "MENU"

                elif self.app_state == "ROLE_REVEAL":
                    if event.type in (pygame.MOUSEBUTTONDOWN, pygame.KEYDOWN):
                        self.app_state = "PLAYING"

                elif self.app_state == "PLAYING":
                    if self.active_minigame:
                        self.active_minigame.handle_event(event)
                        if self.active_minigame.completed:
                            self.outgoing_queue.put({"type": "COMPLETE_TASK", "task_id": self.active_minigame.task_id})
                            self.active_minigame = None
                        elif self.active_minigame.cancelled:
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
                                    self.map_overlay.is_open = False
                            elif self.coop_cancel_rect and self.coop_cancel_rect.collidepoint(event.pos):
                                self.coop_timer = None
                        elif event.type == pygame.KEYDOWN:
                            if event.key == pygame.K_TAB:
                                self.map_overlay.is_open = not self.map_overlay.is_open
                            elif self.network is not None and not self.offline_test and event.key in (pygame.K_k, pygame.K_SPACE):
                                self.network.send(p.make(p.KILL_ATTEMPT))
                            elif self.network is not None and not self.offline_test and event.key == pygame.K_r:
                                self.network.send(p.make(p.REPORT_BODY))
                            elif self.network is not None and not self.offline_test and event.key == pygame.K_e:
                                if self.game_state.get("sabotage_timer"):
                                    self.network.send(p.make(p.REPAIR_SABOTAGE))
                                else:
                                    self.network.send(p.make(p.EMERGENCY_MEETING))
                            elif event.key == pygame.K_1:
                                self.active_minigame = AudioMixerMinigame()
                            elif event.key == pygame.K_2:
                                self.active_minigame = TicketPrinterMinigame()
                            elif event.key == pygame.K_3:
                                self.active_minigame = ProjectorMinigame()
                            elif event.key == pygame.K_4:
                                self.active_minigame = WiringMinigame()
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
                                else:
                                    self.game_state["sabotage_timer"] = 45.0
                                    self.game_state["blackout"] = True
                                    self.game_state["phone_alert"] = "Coupure électrique (Local) !"
                                    self.phone_alert_timer = 4.0
                                    self.sounds.play("sabotage")
                            elif event.key == pygame.K_c and self.offline_test:
                                self.coop_timer = None if self.coop_timer else 15.0
                            elif event.key == pygame.K_g and self.offline_test:
                                lp = self.game_state["players"][self.local_player_id]
                                lp["is_ghost"] = not lp["is_ghost"]
                            elif event.key == pygame.K_m and self.offline_test:
                                caller = self.game_state["players"][self.local_player_id]["name"]
                                self._start_meeting_local(caller, "Urgence / Signalement")
                            elif event.key == pygame.K_v and self.offline_test:
                                self.chars_viewer.is_open = False
                                self.winner_info = ("Organisateurs", "Démonstration de l'écran de fin de partie.")
                                self.app_state = "GAME_OVER"

                elif self.app_state == "MEETING":
                    local_p = self.game_state["players"].get(self.local_player_id, {})
                    self.voting_ui.handle_event(event, local_p.get("is_ghost", False))
                    if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                        self.app_state = "PLAYING"

                elif self.app_state == "GAME_OVER":
                    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        if hasattr(self, "btn_replay") and self.btn_replay.collidepoint(event.pos):
                            self._init_demo_players()
                            self.app_state = "LOBBY"
                        elif hasattr(self, "btn_menu") and self.btn_menu.collidepoint(event.pos):
                            self.app_state = "MENU"

            # ---------- RENDU ----------
            if self.app_state == "MENU":
                self._draw_menu()
            elif self.app_state == "LOBBY":
                self._draw_lobby()
            elif self.app_state == "ROLE_REVEAL":
                self._draw_role_reveal()
            elif self.app_state == "PLAYING":
                if not self.active_minigame and not self.chars_viewer.is_open and not self.map_overlay.is_open:
                    self.handle_movement(dt)
                elif self.active_minigame:
                    self.active_minigame.update(dt)

                local_p = self.game_state["players"].get(self.local_player_id, {"x": 580, "y": 540, "is_ghost": False, "role": ""})
                self.renderer.update_camera(local_p["x"], local_p["y"])
                cam = self.renderer.draw_world(self.screen, self.game_state, self.local_player_id)

#                if not local_p.get("is_ghost", False):
 #                   self.raycaster.draw_fog(self.screen, (local_p["x"], local_p["y"]), cam, 270, self.game_state.get("blackout", False))

                if self.flash_active_timer > 0:
                    self.renderer.draw_photographer_flash(self.screen, (local_p["x"], local_p["y"]), cam, self.flash_angle, self.game_state["players"], self.local_player_id)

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
                )
                self.map_overlay.draw_corner_badge(self.screen, self.renderer.zone_id)
                if not self.offline_test:
                    bar = pygame.Rect(0, self.height - 28, self.width, 28)
                    pygame.draw.rect(self.screen, (15, 18, 28), bar)
                    hint = "[ZQSD/Flèches] Bouger  |  [K/Espace] Éliminer  |  [R] Signaler  |  [E] Urgence/Réparer  |  [TAB] Carte"
                    hint_surf = self.renderer.small_font.render(hint, True, (200, 215, 235))
                    self.screen.blit(hint_surf, (self.width // 2 - hint_surf.get_width() // 2, self.height - 21))
                if self.map_overlay.is_open:
                    self.map_overlay.draw(
                        self.screen,
                        self.renderer.zone_id,
                        tasks=self.game_state.get("tasks"),
                        is_ghost=bool(local_p.get("is_ghost", False)),
                    )
                if self.active_minigame:
                    self.active_minigame.draw(self.screen)

            elif self.app_state == "MEETING":
                local_p = self.game_state["players"].get(self.local_player_id, {})
                self.voting_ui.draw(self.screen, self.game_state["players"], local_p.get("is_ghost", False), self.meeting_timer)

            elif self.app_state == "GAME_OVER":
                self._draw_game_over()

            if self.app_state in ("MENU", "LOBBY") or (
                self.app_state == "PLAYING" and not self.active_minigame
            ):
                self.chars_viewer.draw_button(self.screen)
                self.chars_viewer.draw_overlay(self.screen)

            pygame.display.flip()

        self._disconnect_network()
        pygame.quit()


if __name__ == "__main__":
    CampusFestClient().run()