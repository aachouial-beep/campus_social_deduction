import math
import os
import re
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path
import pygame
try:
    import pytmx
except ImportError:
    pytmx = None

from client.occlusion import (
    OcclusionSprite,
    build_occlusion_sprites,
    draw_occlusions_for_player,
)
from server.map_loader import DEFAULT_ZONES_DIR, WorldMap, ZoneData


_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SPRITES_ROOT = os.path.join(_PROJECT_ROOT, "assets", "sprites")
_IMAGES_ROOT = Path(_PROJECT_ROOT) / "assets" / "maps" / "images"


def _remove_edge_bg(surf):
    """Supprime un fond blanc ou vert uni depuis les bords sans toucher l'intérieur."""
    surf = surf.convert_alpha()
    w, h = surf.get_size()

    max_side = 260
    if max(w, h) > max_side:
        ratio = max_side / max(w, h)
        surf = pygame.transform.smoothscale(
            surf, (max(1, int(w * ratio)), max(1, int(h * ratio)))
        )
        w, h = surf.get_size()

    r0, g0, b0, a0 = surf.get_at((0, 0))
    if a0 < 20:
        return surf  # Déjà transparent

    if r0 >= 225 and g0 >= 225 and b0 >= 225:
        is_bg = lambda r, g, b, a: a > 0 and r >= 220 and g >= 220 and b >= 220
    elif g0 >= 140 and g0 > r0 + 40 and g0 > b0 + 40:
        is_bg = lambda r, g, b, a: a > 0 and g >= 140 and g > r + 40 and g > b + 40
    else:
        return surf

    visited = bytearray(w * h)
    q = deque()

    for x in range(w):
        for y in (0, h - 1):
            idx = y * w + x
            if not visited[idx] and is_bg(*surf.get_at((x, y))):
                visited[idx] = 1
                q.append((x, y))
    for y in range(1, h - 1):
        for x in (0, w - 1):
            idx = y * w + x
            if not visited[idx] and is_bg(*surf.get_at((x, y))):
                visited[idx] = 1
                q.append((x, y))

    while q:
        x, y = q.popleft()
        surf.set_at((x, y), (0, 0, 0, 0))
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not visited[idx] and is_bg(*surf.get_at((nx, ny))):
                    visited[idx] = 1
                    q.append((nx, ny))

    return surf


def _load_character_sprites(folder, target_height=68, tag="", width_scale=1.0):
    """Charge down{tag}_*.png (ou front{tag}_*.png), up{tag}_*.png, right{tag}_*.png et crée left par miroir."""
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"Dossier introuvable : {folder}")

    sprites = {"down": [], "up": [], "right": [], "left": []}

    def _collect(prefix):
        pattern = re.compile(
            rf"^{re.escape(prefix)}{re.escape(tag)}_(\d+)\.png$",
            re.IGNORECASE,
        )
        matches = []
        for fname in os.listdir(folder):
            m = pattern.match(fname)
            if m:
                matches.append((int(m.group(1)), fname))
        matches.sort(key=lambda item: item[0])
        frames = []
        for _, fname in matches:
            img = pygame.image.load(os.path.join(folder, fname))
            img = _remove_edge_bg(img)
            bbox = img.get_bounding_rect(min_alpha=20)
            if bbox.width > 0 and bbox.height > 0:
                img = img.subsurface(bbox).copy()
            ratio = target_height / img.get_height()
            new_w = max(1, int(img.get_width() * ratio * width_scale))
            frames.append(pygame.transform.smoothscale(img, (new_w, target_height)))
        return frames

    sprites["down"] = _collect("down") or _collect("front")
    sprites["up"] = _collect("up")
    sprites["right"] = _collect("right")

    if not any((sprites["down"], sprites["up"], sprites["right"])):
        raise FileNotFoundError(
            f"Aucun sprite trouvé avec tag='{tag}' dans : {folder}"
        )

    fallback = sprites["down"] or sprites["right"] or sprites["up"]
    for d in ("down", "up", "right"):
        if not sprites[d]:
            sprites[d] = fallback

    sprites["left"] = [pygame.transform.flip(img, True, False) for img in sprites["right"]]
    return sprites


class GameRenderer:
    def __init__(self, screen_width, screen_height, map_path="assets/maps/campus.tmx"):
        self.width = screen_width
        self.height = screen_height
        self.map_surface = None
        self.map_width = 1600
        self.map_height = 1100
        self.wall_rects = []
        self.world_map: WorldMap | None = None
        self.zone_id: str = "entrance_hall"
        self.zone: ZoneData | None = None
        self.occlusions: list[OcclusionSprite] = []
        self._zone_bg_cache: dict[str, pygame.Surface | None] = {}
        self._zone_occ_cache: dict[str, list[OcclusionSprite]] = {}

        self.camera_x = 0.0
        self.camera_y = 0.0
        self.font = pygame.font.SysFont("arial", 16, bold=True)
        self.small_font = pygame.font.SysFont("arial", 13)
        self.big_font = pygame.font.SysFont("arial", 24, bold=True)

        # Configuration des 7 personnages (tailles rapprochées)
        self.anim_speed_ms = 140          # Plus petit = course plus rapide (ex: 110)
        self.default_character = "islem"  # "yacine", "skert7", "l3arbi", "hmida", "akram", "adem" ou "islem"
        self.character_configs = {
            "yacine": {
                "folder": "yacine",
                "height": 72,          # Le plus petit
                "tag": "",
                "aliases": ("yacine", "ياسين"),
            },
            "skert7": {
                "folder": "skert7",
                "height": 76,          # Taille moyenne
                "tag": "",
                "aliases": ("skert7", "skerte7", "سكرتش"),
            },
            "l3arbi": {
                "folder": "L3arbi",
                "height": 76,          # Taille moyenne
                "tag": "3",
                "aliases": (
                    "laarbi",
                    "larbi",
                    "il3arbi",
                    "l3arbi",
                    "mirvanosia",
                    "elarbi",
                    "alarbi",
                    "العربي",
                    "ميرفانوسيا",
                ),
            },
            "hmida": {
                "folder": "hmida",
                "height": 76,          # Taille moyenne
                "tag": "4",
                "aliases": ("hmida", "hamida", "حميدة"),
            },
            "akram": {
                "folder": "akram",
                "height": 81,          # Un peu plus grand
                "tag": "5",
                "aliases": ("akram", "أكرم"),
            },
            "adem": {
                "folder": "adem",
                "height": 76,          # Même taille que L3arbi / Hmida / Islem
                "width_scale": 1.15,   # Un peu plus large (15%)
                "tag": "6",
                "aliases": ("adem", "adam", "آدم", "أدم"),
            },
            "islem": {
                "folder": "islem",
                "height": 76,          # Taille moyenne
                "tag": "7",
                "aliases": ("islem", "islam", "إسلام"),
            },
        }
        self.character_sprites = {}
        self._sprites_attempted = False
        self._player_anim = {}

        self._shadow_surf = pygame.Surface((36, 12), pygame.SRCALPHA)
        pygame.draw.ellipse(self._shadow_surf, (0, 0, 0, 90), (0, 0, 36, 12))

        self._load_map(map_path)
        self._ensure_sprites()

    def _ensure_sprites(self):
        """Charge tous les personnages une seule fois dès que la fenêtre Pygame est prête."""
        if self._sprites_attempted or pygame.display.get_surface() is None:
            return
        self._sprites_attempted = True
        for char_key, cfg in self.character_configs.items():
            folder = os.path.join(_SPRITES_ROOT, cfg["folder"]) if cfg["folder"] else _SPRITES_ROOT
            try:
                loaded = _load_character_sprites(
                    folder,
                    target_height=cfg["height"],
                    tag=cfg.get("tag", ""),
                    width_scale=cfg.get("width_scale", 1.0),
                )
                self.character_sprites[char_key] = loaded
                print(f"[SPRITES] {char_key}:", {k: len(v) for k, v in loaded.items()})
            except Exception as exc:
                print(f"[WARN] Sprites {char_key} non chargés : {exc}")

    def _pick_character_sprites(self, pid, p, local_player_id):
        """Choisit le sprite selon 'character', le nom du joueur, ou le défaut local."""
        explicit = str(p.get("character", "")).lower().strip()
        if explicit:
            for char_key, cfg in self.character_configs.items():
                if explicit == char_key or explicit in cfg["aliases"]:
                    if char_key in self.character_sprites:
                        return self.character_sprites[char_key]

        name_lower = str(p.get("name", "")).lower()
        for char_key, cfg in self.character_configs.items():
            if any(alias in name_lower for alias in cfg["aliases"]):
                if char_key in self.character_sprites:
                    return self.character_sprites[char_key]

        if pid == local_player_id:
            default_key = self.default_character.lower().strip()
            if default_key in self.character_sprites:
                return self.character_sprites[default_key]
            if self.character_sprites:
                return next(iter(self.character_sprites.values()))

        return None

    def _load_zone_background(self, zone_id: str) -> pygame.Surface | None:
        """Charge l'image de fond d'une zone TMX depuis assets/maps/images/."""
        if zone_id in self._zone_bg_cache:
            return self._zone_bg_cache[zone_id]

        candidates: list[Path] = []
        tmx_path = DEFAULT_ZONES_DIR / f"{zone_id}.tmx"
        if tmx_path.is_file():
            try:
                root = ET.parse(tmx_path).getroot()
                img_elem = root.find("imagelayer/image")
                if img_elem is not None and "source" in img_elem.attrib:
                    rel = Path(img_elem.attrib["source"])
                    candidates.append((tmx_path.parent / rel).resolve())
                    candidates.append(_IMAGES_ROOT / rel.name)
            except ET.ParseError:
                pass

        candidates.append(_IMAGES_ROOT / f"{zone_id}.png")

        surf: pygame.Surface | None = None
        for path in candidates:
            if path.is_file():
                loaded = pygame.image.load(str(path))
                if pygame.display.get_surface() is not None:
                    loaded = loaded.convert_alpha()
                surf = loaded
                break

        self._zone_bg_cache[zone_id] = surf
        return surf

    def set_zone(self, zone_id: str) -> ZoneData | None:
        """Bascule le rendu sur ``zone_id`` (fond, murs et sprites d'occlusion)."""
        if self.world_map is None or zone_id not in self.world_map.zones:
            return None

        zone = self.world_map.get_zone(zone_id)
        self.zone_id = zone_id
        self.zone = zone
        self.map_width = int(zone.width)
        self.map_height = int(zone.height)
        self.wall_rects = [
            pygame.Rect(int(r.x), int(r.y), int(r.width), int(r.height))
            for r in zone.collision_rects
        ]
        self._player_anim.clear()
        self.camera_x = (self.map_width - self.width) * 0.5 if self.map_width < self.width else 0.0
        self.camera_y = (self.map_height - self.height) * 0.5 if self.map_height < self.height else 0.0

        bg = self._load_zone_background(zone_id)
        if bg is not None:
            self.map_surface = bg
            if zone_id not in self._zone_occ_cache:
                self._zone_occ_cache[zone_id] = build_occlusion_sprites(
                    bg, zone.occlusions
                )
            self.occlusions = self._zone_occ_cache[zone_id]
        else:
            self.map_surface = pygame.Surface((self.map_width, self.map_height))
            self.map_surface.fill((46, 54, 68))
            self.occlusions = []

        return zone

    def _load_map(self, map_path):
        """Charge en priorité les zones multi-salles (assets/maps/zones/), sinon fallback."""
        if DEFAULT_ZONES_DIR.is_dir() and any(DEFAULT_ZONES_DIR.glob("*.tmx")):
            try:
                self.world_map = WorldMap(DEFAULT_ZONES_DIR)
                start_zone = "entrance_hall" if "entrance_hall" in self.world_map.zones else next(iter(self.world_map.zones))
                self.set_zone(start_zone)
                return
            except Exception as exc:
                print(f"[WARN] Chargement assets/maps/zones échoué : {exc}")

        if pytmx is None:
            self._create_fallback_map()
            return
        try:
            tmx_data = pytmx.load_pygame(map_path)
            self.map_width = tmx_data.width * tmx_data.tilewidth
            self.map_height = tmx_data.height * tmx_data.tileheight
            self.map_surface = pygame.Surface((self.map_width, self.map_height))

            for layer in tmx_data.visible_layers:
                if isinstance(layer, pytmx.TiledTileLayer):
                    for x, y, gid in layer:
                        tile = tmx_data.get_tile_image_by_gid(gid)
                        if tile:
                            self.map_surface.blit(tile, (x * tmx_data.tilewidth, y * tmx_data.tileheight))
                elif isinstance(layer, pytmx.TiledObjectGroup) and layer.name.lower() == "walls":
                    for obj in layer:
                        self.wall_rects.append(pygame.Rect(obj.x, obj.y, obj.width, obj.height))
        except Exception:
            self._create_fallback_map()

    def _create_fallback_map(self):
        """Carte campus de secours tant que campus.tmx n'est pas encore intégré."""
        self.map_surface = pygame.Surface((self.map_width, self.map_height))
        self.map_surface.fill((46, 54, 68))

        for gx in range(0, self.map_width, 64):
            pygame.draw.line(self.map_surface, (55, 64, 80), (gx, 0), (gx, self.map_height))
        for gy in range(0, self.map_height, 64):
            pygame.draw.line(self.map_surface, (55, 64, 80), (0, gy), (self.map_width, gy))

        zones = [
            (pygame.Rect(100, 90, 320, 260), (58, 72, 92), "SALLE CLUB AUDIO"),
            (pygame.Rect(1080, 90, 380, 260), (62, 76, 86), "LOCAL ÉLECTRIQUE"),
            (pygame.Rect(100, 680, 360, 280), (70, 68, 92), "BUREAU BILLETTERIE"),
            (pygame.Rect(1060, 680, 380, 280), (62, 82, 78), "COULISSES"),
        ]
        for rect, color, label in zones:
            pygame.draw.rect(self.map_surface, color, rect, border_radius=8)
            txt = self.font.render(label, True, (180, 195, 215))
            self.map_surface.blit(txt, (rect.x + 16, rect.y + 12))

        self.wall_rects = [
            pygame.Rect(0, 0, self.map_width, 28),
            pygame.Rect(0, self.map_height - 28, self.map_width, 28),
            pygame.Rect(0, 0, 28, self.map_height),
            pygame.Rect(self.map_width - 28, 0, 28, self.map_height),
            pygame.Rect(420, 90, 24, 180),
            pygame.Rect(100, 350, 210, 24),
            pygame.Rect(1060, 90, 24, 180),
            pygame.Rect(1180, 350, 280, 24),
            pygame.Rect(460, 740, 24, 220),
            pygame.Rect(1040, 740, 24, 220),
            pygame.Rect(680, 240, 220, 24),
        ]
        for r in self.wall_rects:
            pygame.draw.rect(self.map_surface, (110, 120, 142), r, border_radius=3)
            pygame.draw.rect(self.map_surface, (75, 84, 102), r, 2, border_radius=3)

    def update_camera(self, target_x, target_y, smooth=0.15):
        """Caméra fluide centrée sur le joueur local, ou centrée sur la salle si plus petite que la fenêtre."""
        if self.map_width < self.width:
            self.camera_x = (self.map_width - self.width) * 0.5
        else:
            desired_x = target_x - self.width / 2
            self.camera_x += (desired_x - self.camera_x) * smooth
            self.camera_x = max(0.0, min(self.camera_x, self.map_width - self.width))

        if self.map_height < self.height:
            self.camera_y = (self.map_height - self.height) * 0.5
        else:
            desired_y = target_y - self.height / 2
            self.camera_y += (desired_y - self.camera_y) * smooth
            self.camera_y = max(0.0, min(self.camera_y, self.map_height - self.height))

    def draw_world(self, screen, state, local_player_id):
        """Dessine la carte, la scène évolutive, les corps, les joueurs et l'occlusion 2.5D."""
        self._ensure_sprites()
        now_ms = pygame.time.get_ticks()

        desired_zone = state.get("zone_id")
        if desired_zone and desired_zone != self.zone_id and self.world_map is not None:
            self.set_zone(desired_zone)

        screen.fill((15, 18, 25))
        cam = (int(self.camera_x), int(self.camera_y))
        screen.blit(self.map_surface, (-cam[0], -cam[1]))

        if self.world_map is None:
            self._draw_festival_stage(screen, cam, state.get("progress", 0.0))

        active_sab = state.get("active_sabotage") or state.get("sabotage")
        repair_points = (
            active_sab.get("repair_points", [])
            if isinstance(active_sab, dict)
            else []
        )

        # Glowing yellow task markers for incomplete assigned tasks in current zone
        raw_players_tmp = state.get("players", {})
        if isinstance(raw_players_tmp, list):
            lp_pos = next(((pl["x"], pl["y"]) for pl in raw_players_tmp if pl.get("id") == local_player_id), None)
        else:
            lp_dict = raw_players_tmp.get(local_player_id)
            lp_pos = (lp_dict["x"], lp_dict["y"]) if lp_dict else None

        # Fixed sabotage repair point markers from server snapshot (never randomized)
        for pt in repair_points:
            if pt.get("zone") != self.zone_id:
                continue
            sx = int(pt["x"] - cam[0])
            sy = int(pt["y"] - cam[1])
            pulse = 18 + int(6 * math.sin(now_ms * 0.012))
            pygame.draw.circle(screen, (255, 55, 55), (sx, sy), pulse, 3)
            pygame.draw.circle(screen, (255, 210, 210), (sx, sy), 6)
            excl = self.font.render("!", True, (255, 70, 70))
            screen.blit(excl, (sx - excl.get_width() // 2, sy - pulse - 18))
            if lp_pos is not None and math.hypot(pt["x"] - lp_pos[0], pt["y"] - lp_pos[1]) <= 60.0:
                lbl_text = str(pt.get("label", ""))
                prompt_text = f"[E] {lbl_text}" if lbl_text in ("Extincteur", "Éteindre le feu") else f"[E] Réparer ({lbl_text})"
                if lbl_text == "Extincteur":
                    prompt_text = "[E] Prendre l'extincteur"
                prompt = self.small_font.render(prompt_text, True, (255, 255, 255))
                pbg = pygame.Rect(sx - prompt.get_width() // 2 - 6, sy + pulse + 4, prompt.get_width() + 12, 20)
                pygame.draw.rect(screen, (195, 40, 40), pbg, border_radius=4)
                screen.blit(prompt, (pbg.x + 6, pbg.y + 2))

        for task in state.get("tasks", []) or []:
            if not isinstance(task, dict) or task.get("completed", False):
                continue
            if task.get("zone_id") and task.get("zone_id") != self.zone_id:
                continue
            tx = int(task["x"] - cam[0])
            ty = int(task["y"] - cam[1])
            pulse_r = 16 + int(5 * math.sin(now_ms * 0.008))
            pygame.draw.circle(screen, (250, 204, 21), (tx, ty), pulse_r, 3)
            pygame.draw.circle(screen, (255, 240, 120), (tx, ty), 6)
            if lp_pos is not None and math.hypot(task["x"] - lp_pos[0], task["y"] - lp_pos[1]) <= 60.0:
                prompt = self.small_font.render(f"[E] Tâche ({task.get('task_id', '?')})", True, (20, 20, 20))
                pbg = pygame.Rect(tx - prompt.get_width() // 2 - 6, ty - pulse_r - 24, prompt.get_width() + 12, 20)
                pygame.draw.rect(screen, (250, 204, 21), pbg, border_radius=4)
                screen.blit(prompt, (pbg.x + 6, pbg.y + 2))

        for body in state.get("bodies", []):
            bx, by = int(body["x"] - cam[0]), int(body["y"] - cam[1])
            pygame.draw.ellipse(screen, (185, 45, 45), (bx - 18, by - 11, 36, 22))
            pygame.draw.ellipse(screen, (255, 220, 220), (bx - 18, by - 11, 36, 22), 2)

        raw_players = state.get("players", {})
        if isinstance(raw_players, list):
            players_map = {pl["id"]: pl for pl in raw_players if "id" in pl}
        else:
            players_map = raw_players

        local_is_ghost = players_map.get(local_player_id, {}).get("is_ghost", False)
        players = sorted(players_map.items(), key=lambda item: item[1]["y"])
        occ_idx = 0
        occlusions = self.occlusions

        for pid, p in players:
            is_ghost = p.get("is_ghost", False)
            if is_ghost and not local_is_ghost:
                continue

            # Dessine les morceaux d'occlusion situés derrière ce joueur (base_y <= p["y"])
            while occ_idx < len(occlusions) and occlusions[occ_idx].base_y <= p["y"]:
                occ = occlusions[occ_idx]
                screen.blit(occ.surface, (occ.x - cam[0], occ.y - cam[1]))
                occ_idx += 1

            anim = self._player_anim.get(pid)
            if anim is None:
                anim = {"x": p["x"], "y": p["y"], "dir": "down", "last_move": -1000}
            dx = p["x"] - anim["x"]
            dy = p["y"] - anim["y"]
            if math.hypot(dx, dy) > 0.35:
                if abs(dx) >= abs(dy):
                    anim["dir"] = "right" if dx > 0 else "left"
                else:
                    anim["dir"] = "down" if dy > 0 else "up"
                anim["last_move"] = now_ms
            anim["x"] = p["x"]
            anim["y"] = p["y"]
            self._player_anim[pid] = anim
            is_moving = (now_ms - anim["last_move"]) < 140

            px, py = int(p["x"] - cam[0]), int(p["y"] - cam[1])
            color = tuple(p.get("color", (70, 180, 255)))
            label = p.get("name", "Joueur")
            if is_ghost:
                label += " (Fantôme)"
            name_surf = self.font.render(label, True, (255, 255, 255))

            char_sprites = self._pick_character_sprites(pid, p, local_player_id)
            if char_sprites is not None:
                frames = char_sprites.get(anim["dir"], char_sprites["down"])
                idx = (now_ms // self.anim_speed_ms) % len(frames) if is_moving else 0
                img = frames[idx]
                rect = img.get_rect(midbottom=(px, py + 18))

                if is_ghost:
                    ghost_img = img.copy()
                    ghost_img.fill((255, 255, 255, 120), special_flags=pygame.BLEND_RGBA_MULT)
                    screen.blit(ghost_img, rect)
                else:
                    screen.blit(self._shadow_surf, (px - 18, py + 12))
                    screen.blit(img, rect)

                name_y = rect.top - name_surf.get_height() - 4
            else:
                if is_ghost:
                    ghost_surf = pygame.Surface((40, 40), pygame.SRCALPHA)
                    pygame.draw.circle(ghost_surf, (*color, 115), (20, 20), 16)
                    pygame.draw.circle(ghost_surf, (255, 255, 255, 130), (20, 20), 16, 2)
                    screen.blit(ghost_surf, (px - 20, py - 20))
                else:
                    screen.blit(self._shadow_surf, (px - 18, py + 10))
                    pygame.draw.circle(screen, color, (px, py), 16)
                    pygame.draw.circle(screen, (255, 255, 255), (px, py), 16, 2)

                name_y = py - 36

            screen.blit(name_surf, (px - name_surf.get_width() // 2, name_y))

        # Dessine les morceaux d'occlusion restants (devant tous les joueurs)
        if occ_idx < len(occlusions):
            draw_occlusions_for_player(
                screen,
                occlusions[occ_idx:],
                player_y=float("-inf"),
                camera_offset=cam,
            )

        return cam

    def _draw_festival_stage(self, screen, cam, progress):
        """Scène centrale qui s'illumine selon la jauge globale (0.0 à 1.0)."""
        stage_rect = pygame.Rect(670 - cam[0], 480 - cam[1], 260, 130)
        pygame.draw.rect(screen, (72, 52, 95), stage_rect, border_radius=10)
        pygame.draw.rect(screen, (195, 175, 255), stage_rect, 2, border_radius=10)

        lbl = self.small_font.render("SCÈNE CENTRALE", True, (220, 205, 245))
        screen.blit(lbl, (stage_rect.centerx - lbl.get_width() // 2, stage_rect.bottom - 24))

        if progress >= 0.25:
            pygame.draw.line(screen, (255, 210, 50), stage_rect.topleft, stage_rect.topright, 5)
            for bx in range(stage_rect.left + 20, stage_rect.right - 10, 35):
                pygame.draw.polygon(screen, (255, 95, 145), [(bx, stage_rect.top + 3), (bx + 18, stage_rect.top + 3), (bx + 9, stage_rect.top + 18)])

        if progress >= 0.50:
            pygame.draw.rect(screen, (35, 35, 45), (stage_rect.left + 12, stage_rect.centery - 15, 24, 40), border_radius=4)
            pygame.draw.rect(screen, (35, 35, 45), (stage_rect.right - 36, stage_rect.centery - 15, 24, 40), border_radius=4)

        if progress >= 0.75:
            for lx in (stage_rect.left + 35, stage_rect.centerx, stage_rect.right - 35):
                pygame.draw.circle(screen, (255, 250, 145), (lx, stage_rect.top + 28), 11)

        if progress >= 1.0:
            txt = self.font.render("FESTIVAL PRÊT !", True, (110, 255, 130))
            screen.blit(txt, (stage_rect.centerx - txt.get_width() // 2, stage_rect.centery - 10))

    def draw_photographer_flash(self, screen, origin_world, cam, angle_rad, players, local_player_id):
        """Dessine le cône de flash au-dessus du brouillard et révèle les joueurs détectés."""
        ox, oy = origin_world[0] - cam[0], origin_world[1] - cam[1]
        length = 270
        spread = math.radians(30)

        flash_surf = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        p1 = (ox + math.cos(angle_rad - spread) * length, oy + math.sin(angle_rad - spread) * length)
        p2 = (ox + math.cos(angle_rad + spread) * length, oy + math.sin(angle_rad + spread) * length)
        pygame.draw.polygon(flash_surf, (255, 255, 195, 120), [(ox, oy), p1, p2])
        screen.blit(flash_surf, (0, 0))

        for pid, p in players.items():
            if pid == local_player_id or p.get("is_ghost", False):
                continue
            dx = p["x"] - origin_world[0]
            dy = p["y"] - origin_world[1]
            dist = math.hypot(dx, dy)
            if dist <= length:
                ang = math.atan2(dy, dx)
                diff = abs((ang - angle_rad + math.pi) % (2 * math.pi) - math.pi)
                if diff <= spread:
                    sx, sy = int(p["x"] - cam[0]), int(p["y"] - cam[1])
                    tag = self.font.render(f"FLASH: {p.get('name', '?')}", True, (20, 20, 20))
                    bg = pygame.Rect(sx - tag.get_width() // 2 - 6, sy - 42, tag.get_width() + 12, 24)
                    pygame.draw.rect(screen, (255, 235, 95), bg, border_radius=5)
                    screen.blit(tag, (bg.x + 6, bg.y + 3))

    def draw_sabotage_effects(
        self,
        screen,
        sabotage_kind,
        sabotage_timer,
        player_world_pos,
        cam,
        is_saboteur=False,
        has_extinguisher=False,
    ):
        """Render live Pygame visual effects for active sabotages S1-S4."""
        if not sabotage_kind:
            return
        now_s = pygame.time.get_ticks() / 1000.0
        w, h = screen.get_size()

        if sabotage_kind == "blackout" and not is_saboteur:
            # S1: Fullscreen darkness with soft circular cutout around local organizer
            dark = pygame.Surface((w, h), pygame.SRCALPHA)
            dark.fill((0, 0, 0, 230))
            px = int(player_world_pos[0] - cam[0])
            py = int(player_world_pos[1] - cam[1])
            for radius, alpha in ((150, 140), (120, 75), (92, 0)):
                pygame.draw.circle(dark, (0, 0, 0, alpha), (px, py), radius)
            screen.blit(dark, (0, 0))

        elif sabotage_kind == "toxic_gas":
            # S2: Pulsing translucent green fog + drifting mist blobs + red vignette < 15s
            fog_alpha = int(80 + 30 * math.sin(now_s * 2.2))  # 50..110
            fog = pygame.Surface((w, h), pygame.SRCALPHA)
            fog.fill((45, 175, 75, fog_alpha))
            for i in range(6):
                bx = int((i * 197 + now_s * (28 + i * 5)) % (w + 160)) - 80
                by = int((i * 131 + math.sin(now_s + i) * 35) % h)
                pygame.draw.circle(fog, (85, 220, 105, 42), (bx, by), 75 + (i % 3) * 20)
            screen.blit(fog, (0, 0))
            if sabotage_timer is not None and sabotage_timer < 15.0:
                vig = pygame.Surface((w, h), pygame.SRCALPHA)
                v_alpha = int(75 + 45 * math.sin(now_s * 8.0))
                pygame.draw.rect(vig, (220, 30, 30, v_alpha), (0, 0, w, h), width=18)
                screen.blit(vig, (0, 0))

        elif sabotage_kind == "comms_down":
            # S3: Subtle animated TV static/horizontal scanline glitches along screen edges
            glitch = pygame.Surface((w, h), pygame.SRCALPHA)
            for i in range(10):
                gy = int((i * 67 + now_s * 140) % h)
                gh = 2 if (i % 2 == 0) else 4
                pygame.draw.rect(glitch, (220, 235, 255, 32), (0, gy, w, gh))
            screen.blit(glitch, (0, 0))

        elif sabotage_kind == "fire_print_room":
            # S4: Animated fire flames + rising smoke in room3_print; pointer to Storage if no extinguisher
            if self.zone_id == "room3_print":
                fx, fy = int(489 - cam[0]), int(178 - cam[1])
                for i in range(5):
                    ox = int(math.sin(now_s * 7.0 + i * 1.4) * 14)
                    oy = int(-abs(math.cos(now_s * 9.0 + i)) * 22)
                    rad = 18 - i * 2
                    col = (255, 90 + i * 28, 25)
                    pygame.draw.circle(screen, col, (fx + ox, fy + oy), max(6, rad))
                progress = 1.0 - max(0.0, min(1.0, (sabotage_timer or 60.0) / 60.0))
                smoke_alpha = int(45 + 115 * progress)
                smoke = pygame.Surface((w, h), pygame.SRCALPHA)
                smoke.fill((35, 35, 42, smoke_alpha))
                screen.blit(smoke, (0, 0))
            if not has_extinguisher and not is_saboteur:
                badge = pygame.Rect(w // 2 - 140, 62, 280, 26)
                pygame.draw.rect(screen, (175, 42, 42), badge, border_radius=6)
                txt = self.small_font.render("Extincteur : Storage (195, 790)", True, (255, 240, 200))
                screen.blit(txt, (badge.centerx - txt.get_width() // 2, badge.centery - txt.get_height() // 2))

    def draw_hud(
        self,
        screen,
        progress,
        ping_ms,
        sabotage_timer=None,
        sabotage_pos=None,
        local_world_pos=None,
        phone_alert=None,
        role_name="",
        flash_cooldown=0.0,
        is_photographer=False,
        coop_timer=None,
        offline_test=False,
        sabotage_title="",
        sabotage_location="",
        comms_down=False,
    ):
        """Affiche le HUD complet et retourne le rect du bouton Annuler (tâche coop)."""
        if comms_down:
            flicker = (pygame.time.get_ticks() // 260) % 2 == 0
            bar_col = (195, 38, 38) if flicker else (120, 28, 28)
            pygame.draw.rect(screen, bar_col, (20, 18, 250, 26), border_radius=6)
            txt = self.small_font.render("SIGNAL PERDU / COMMS HS", True, (255, 240, 240))
            screen.blit(txt, (20 + (250 - txt.get_width()) // 2, 23))
        else:
            pygame.draw.rect(screen, (24, 28, 38), (20, 18, 250, 26), border_radius=6)
            pygame.draw.rect(screen, (60, 220, 120), (22, 20, int(246 * max(0.0, min(1.0, progress))), 22), border_radius=5)
            txt = self.font.render(f"Tâches : {int(progress * 100)}%", True, (255, 255, 255))
            screen.blit(txt, (95, 22))

        if role_name:
            role_txt = self.font.render(f"Rôle : {role_name}", True, (255, 225, 110))
            screen.blit(role_txt, (20, 50))

        if is_photographer:
            f_txt = "Flash [F] : PRÊT" if flash_cooldown <= 0 else f"Flash [F] : {int(math.ceil(flash_cooldown))}s"
            f_col = (100, 245, 140) if flash_cooldown <= 0 else (255, 180, 90)
            screen.blit(self.font.render(f_txt, True, f_col), (20, 74))

        ping_color = (80, 240, 100) if ping_ms < 80 else ((255, 175, 50) if ping_ms < 160 else (255, 70, 70))
        ping_txt = self.font.render(f"Ping: {int(ping_ms)} ms", True, ping_color)
        screen.blit(ping_txt, (self.width - 135, 18))

        if sabotage_timer is not None and sabotage_timer > 0:
            banner = pygame.Rect(self.width // 2 - 250, 14, 500, 44)
            pygame.draw.rect(screen, (195, 35, 35), banner, border_radius=8)
            pygame.draw.rect(screen, (255, 190, 190), banner, 2, border_radius=8)
            rem = max(0, int(math.ceil(sabotage_timer)))
            mm, ss = divmod(rem, 60)
            label_name = sabotage_title or "SABOTAGE ACTIF"
            loc_suffix = f" ({sabotage_location})" if sabotage_location else ""
            stxt = self.font.render(f"{label_name}{loc_suffix} — {mm:02d}:{ss:02d}", True, (255, 255, 255))
            screen.blit(stxt, (banner.centerx - stxt.get_width() // 2, banner.centery - stxt.get_height() // 2))

        if phone_alert:
            phone_rect = pygame.Rect(self.width - 280, self.height - 132, 260, 88)
            pygame.draw.rect(screen, (24, 30, 46), phone_rect, border_radius=10)
            pygame.draw.rect(screen, (100, 185, 255), phone_rect, 2, border_radius=10)
            screen.blit(self.font.render("Alerte Téléphone :", True, (110, 200, 255)), (phone_rect.x + 12, phone_rect.y + 10))
            screen.blit(self.small_font.render(phone_alert[:34], True, (255, 255, 255)), (phone_rect.x + 12, phone_rect.y + 42))

        coop_cancel_rect = None
        if coop_timer is not None and coop_timer > 0:
            box = pygame.Rect(self.width // 2 - 190, self.height - 108, 380, 62)
            pygame.draw.rect(screen, (30, 36, 52), box, border_radius=10)
            pygame.draw.rect(screen, (105, 205, 255), box, 2, border_radius=10)
            label = self.font.render(f"Attente partenaire coop : {int(math.ceil(coop_timer))}s", True, (255, 255, 255))
            screen.blit(label, (box.x + 14, box.y + 8))
            pygame.draw.rect(screen, (55, 65, 85), (box.x + 14, box.y + 36, 250, 14), border_radius=4)
            pygame.draw.rect(screen, (90, 200, 255), (box.x + 14, box.y + 36, int(250 * (coop_timer / 15.0)), 14), border_radius=4)
            coop_cancel_rect = pygame.Rect(box.right - 104, box.y + 20, 90, 30)
            pygame.draw.rect(screen, (190, 60, 60), coop_cancel_rect, border_radius=6)
            c_txt = self.small_font.render("Annuler", True, (255, 255, 255))
            screen.blit(c_txt, (coop_cancel_rect.centerx - c_txt.get_width() // 2, coop_cancel_rect.centery - c_txt.get_height() // 2))

        if offline_test:
            bar = pygame.Rect(0, self.height - 28, self.width, 28)
            pygame.draw.rect(screen, (15, 18, 28), bar)
            help_txt = "[ZQSD/Flèches] Bouger  |  [1-4] Mini-jeux  |  [F] Flash  |  [B] Panne  |  [C] Coop  |  [G] Fantôme  |  [M] Réunion  |  [V] Fin"
            surf = self.small_font.render(help_txt, True, (200, 215, 235))
            screen.blit(surf, (self.width // 2 - surf.get_width() // 2, self.height - 21))

        return coop_cancel_rect