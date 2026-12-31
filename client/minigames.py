import math
import random
import pygame


class MiniGame:
    """Unified base class for Campus Fest minigame overlays."""

    def __init__(self) -> None:
        self.done = False

    def handle_event(self, event) -> None:  # mouse / keyboard
        pass

    def update(self, dt: float) -> None:  # timers, movement (speed * dt)
        pass

    def draw(self, surface: pygame.Surface) -> None:
        raise NotImplementedError

    @property
    def completed(self) -> bool:
        return self.done

    @completed.setter
    def completed(self, value: bool) -> None:
        self.done = bool(value)


def _play_sfx(sounds, name, volume=1.0, cooldown_ms=0):
    if sounds is None:
        return
    try:
        sounds.play(name, volume=volume, cooldown_ms=cooldown_ms)
    except TypeError:
        sounds.play(name)


def _draw_panel(screen, panel, title, border_color, font, close_rect):
    overlay = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
    overlay.fill((0, 0, 0, 150))
    screen.blit(overlay, (0, 0))

    pygame.draw.rect(screen, (28, 33, 48), panel, border_radius=12)
    pygame.draw.rect(screen, border_color, panel, 2, border_radius=12)

    title_surf = font.render(title, True, (255, 255, 255))
    screen.blit(title_surf, (panel.x + 20, panel.y + 16))

    # Bouton Fermer [X]
    pygame.draw.rect(screen, (180, 55, 60), close_rect, border_radius=6)
    x_surf = font.render("X", True, (255, 255, 255))
    screen.blit(x_surf, (close_rect.centerx - x_surf.get_width() // 2, close_rect.centery - x_surf.get_height() // 2))


def _check_close(event, close_rect):
    if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
        return True
    if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and close_rect.collidepoint(event.pos):
        return True
    return False


class AudioMixerMinigame(MiniGame):
    """Mini-jeu 1 : Aligner 3 curseurs sur les fréquences vertes."""

    def __init__(self, task_id="task_audio_1", sounds=None):
        self.task_id = task_id
        self.sounds = sounds
        self.panel = pygame.Rect(292, 140, 440, 360)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.targets = [random.randint(15, 85) for _ in range(3)]
        self.values = [10.0, 50.0, 90.0]
        self.dragging = None
        self.completed = False
        self.cancelled = False
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)

    def update(self, dt):
        pass

    def _set_slider_from_y(self, idx, my):
        prev_val = self.values[idx]
        was_aligned = abs(prev_val - self.targets[idx]) <= 6

        clamped_y = max(220, min(420, my))
        self.values[idx] = (420 - clamped_y) / 2.0
        is_aligned = abs(self.values[idx] - self.targets[idx]) <= 6

        if all(abs(self.values[i] - self.targets[i]) <= 6 for i in range(3)):
            self.completed = True
        elif is_aligned and not was_aligned:
            _play_sfx(self.sounds, "ui_click", volume=0.55)
        elif abs(self.values[idx] - prev_val) >= 2.0:
            _play_sfx(self.sounds, "mixer_slide", volume=0.35, cooldown_ms=90)

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            for i in range(3):
                sx = 392 + i * 120
                if abs(mx - sx) < 30 and 205 <= my <= 435:
                    self.dragging = i
                    self._set_slider_from_y(i, my)
        elif event.type == pygame.MOUSEBUTTONUP:
            self.dragging = None
        elif event.type == pygame.MOUSEMOTION and self.dragging is not None:
            self._set_slider_from_y(self.dragging, event.pos[1])

    def draw(self, screen):
        _draw_panel(screen, self.panel, "1. Table de Mixage Audio", (110, 200, 255), self.font, self.close_rect)
        tip = self.small_font.render("Glisse chaque curseur sur le trait vert", True, (190, 200, 220))
        screen.blit(tip, (self.panel.x + 20, self.panel.y + 48))

        for i in range(3):
            sx = 392 + i * 120
            pygame.draw.line(screen, (95, 100, 120), (sx, 220), (sx, 420), 6)
            ty = int(420 - self.targets[i] * 2)
            pygame.draw.line(screen, (60, 235, 115), (sx - 24, ty), (sx + 24, ty), 4)
            cy = int(420 - self.values[i] * 2)
            aligned = abs(self.values[i] - self.targets[i]) <= 6
            knob_color = (70, 230, 120) if aligned else (255, 205, 65)
            pygame.draw.rect(screen, knob_color, (sx - 18, cy - 9, 36, 18), border_radius=5)


class TicketPrinterMinigame(MiniGame):
    """Mini-jeu 2 : Appuyer sur ESPACE (ou cliquer) dans la zone verte."""

    def __init__(self, task_id="task_tickets_1", sounds=None):
        self.task_id = task_id
        self.sounds = sounds
        self.panel = pygame.Rect(262, 190, 500, 260)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.cursor_x = 0.0
        self.direction = 1
        self.printed = 0
        self.goal = 5
        self.feedback = ""
        self.feedback_timer = 0.0
        self.completed = False
        self.cancelled = False
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 16)

    def update(self, dt):
        self.cursor_x += self.direction * 310 * dt
        if self.cursor_x >= 400:
            self.cursor_x = 400
            self.direction = -1
        elif self.cursor_x <= 0:
            self.cursor_x = 0
            self.direction = 1

        if self.feedback_timer > 0:
            self.feedback_timer = max(0.0, self.feedback_timer - dt)

    def _try_print(self):
        if 155 <= self.cursor_x <= 245:
            self.printed += 1
            self.feedback = "Billet imprimé !"
            self.feedback_timer = 0.6
            if self.printed >= self.goal:
                self.completed = True
            else:
                _play_sfx(self.sounds, "printer_print", volume=0.65)
        else:
            self.printed = max(0, self.printed - 1)
            self.feedback = "Bourrage papier ! -1"
            self.feedback_timer = 0.8
            _play_sfx(self.sounds, "task_fail", volume=0.6)

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            self._try_print()
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.panel.collidepoint(event.pos):
            self._try_print()

    def draw(self, screen):
        _draw_panel(
            screen,
            self.panel,
            f"2. Impression Billets ({self.printed}/{self.goal})",
            (255, 185, 80),
            self.font,
            self.close_rect,
        )
        tip = self.small_font.render("Appuie sur [ESPACE] ou clique quand le trait est dans le vert", True, (200, 205, 220))
        screen.blit(tip, (self.panel.x + 25, self.panel.y + 58))

        bar = pygame.Rect(312, 305, 400, 34)
        pygame.draw.rect(screen, (75, 80, 95), bar, border_radius=6)
        pygame.draw.rect(screen, (60, 225, 115), (312 + 155, 305, 90, 34))
        pygame.draw.rect(screen, (255, 255, 255), (312 + int(self.cursor_x) - 3, 297, 6, 50), border_radius=2)

        if self.feedback_timer > 0:
            col = (90, 240, 130) if "imprimé" in self.feedback else (255, 100, 100)
            fb = self.font.render(self.feedback, True, col)
            screen.blit(fb, (self.panel.centerx - fb.get_width() // 2, self.panel.y + 185))


class ProjectorMinigame(MiniGame):
    """Mini-jeu 3 (Phase 3) : Aligner les 3 projecteurs vers le haut (0°)."""

    def __init__(self, task_id="task_projectors_1", sounds=None):
        self.task_id = task_id
        self.sounds = sounds
        self.panel = pygame.Rect(262, 160, 500, 320)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.angles = [random.choice([-45, -30, -15, 15, 30, 45]) for _ in range(3)]
        self.boxes = [pygame.Rect(317 + i * 150, 280, 90, 110) for i in range(3)]
        self.completed = False
        self.cancelled = False
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)

    def update(self, dt):
        pass

    def _rotate(self, idx):
        self.angles[idx] += 15
        if self.angles[idx] > 45:
            self.angles[idx] = -45
        if all(a == 0 for a in self.angles):
            self.completed = True
        else:
            _play_sfx(self.sounds, "projector_click", volume=0.65)
            if self.angles[idx] == 0:
                _play_sfx(self.sounds, "ui_click", volume=0.45)

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, box in enumerate(self.boxes):
                if box.collidepoint(event.pos):
                    self._rotate(i)
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_1:
                self._rotate(0)
            elif event.key == pygame.K_2:
                self._rotate(1)
            elif event.key == pygame.K_3:
                self._rotate(2)

    def draw(self, screen):
        _draw_panel(screen, self.panel, "3. Installation des Projecteurs", (190, 145, 255), self.font, self.close_rect)
        tip = self.small_font.render("Clique sur chaque projecteur (ou 1/2/3) pour le mettre droit (0°)", True, (200, 205, 220))
        screen.blit(tip, (self.panel.x + 25, self.panel.y + 52))

        for i, box in enumerate(self.boxes):
            aligned = self.angles[i] == 0
            pygame.draw.rect(screen, (45, 52, 72), box, border_radius=8)
            pygame.draw.rect(screen, (70, 235, 120) if aligned else (140, 145, 175), box, 2, border_radius=8)

            # Faisceau du projecteur
            cx, cy = box.centerx, box.centery + 18
            rad = math.radians(-90 + self.angles[i])
            ex, ey = cx + math.cos(rad) * 58, cy + math.sin(rad) * 58
            beam_color = (120, 255, 145) if aligned else (255, 220, 110)
            pygame.draw.line(screen, beam_color, (cx, cy), (ex, ey), 6)
            pygame.draw.circle(screen, (230, 230, 240), (cx, cy), 12)

            lbl = self.small_font.render(f"{self.angles[i]}°", True, beam_color)
            screen.blit(lbl, (box.centerx - lbl.get_width() // 2, box.bottom + 8))


class WiringMinigame(MiniGame):
    """Mini-jeu 4 (Phase 3) : Relier les 4 câbles de la même couleur."""

    COLORS = [
        ("Rouge", (235, 75, 75)),
        ("Bleu", (75, 160, 255)),
        ("Jaune", (245, 215, 70)),
        ("Vert", (70, 225, 125)),
    ]

    def __init__(self, task_id="task_wiring_1", sounds=None):
        self.task_id = task_id
        self.sounds = sounds
        self.panel = pygame.Rect(262, 140, 500, 360)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.right_order = [0, 1, 2, 3]
        random.shuffle(self.right_order)
        self.selected_left = None
        self.connections = {}  # left_idx -> right_slot
        self.completed = False
        self.cancelled = False
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)

        self.left_pos = [(340, 240 + i * 65) for i in range(4)]
        self.right_pos = [(684, 240 + i * 65) for i in range(4)]

    def update(self, dt):
        pass

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            for i, (lx, ly) in enumerate(self.left_pos):
                if math.hypot(mx - lx, my - ly) <= 24:
                    self.selected_left = i
                    _play_sfx(self.sounds, "ui_click", volume=0.5)
                    return
            if self.selected_left is not None:
                for j, (rx, ry) in enumerate(self.right_pos):
                    if math.hypot(mx - rx, my - ry) <= 24:
                        if self.right_order[j] == self.selected_left:
                            self.connections[self.selected_left] = j
                            self.selected_left = None
                            if len(self.connections) == 4:
                                self.completed = True
                            else:
                                _play_sfx(self.sounds, "wire_connect", volume=0.7)
                        else:
                            self.selected_left = None
                            _play_sfx(self.sounds, "task_fail", volume=0.55)
                        return

    def draw(self, screen):
        _draw_panel(screen, self.panel, "4. Câblage de la Scène", (90, 235, 190), self.font, self.close_rect)
        tip = self.small_font.render("Clique une prise à gauche puis la même couleur à droite", True, (200, 205, 220))
        screen.blit(tip, (self.panel.x + 25, self.panel.y + 48))

        # Câbles déjà reliés
        for li, rj in self.connections.items():
            color = self.COLORS[li][1]
            pygame.draw.line(screen, color, self.left_pos[li], self.right_pos[rj], 8)

        # Câble en cours de sélection
        if self.selected_left is not None:
            color = self.COLORS[self.selected_left][1]
            pygame.draw.line(screen, color, self.left_pos[self.selected_left], pygame.mouse.get_pos(), 4)

        # Prises gauche et droite
        for i, pos in enumerate(self.left_pos):
            color = self.COLORS[i][1]
            pygame.draw.circle(screen, color, pos, 18)
            border = (255, 255, 255) if self.selected_left == i else (30, 30, 40)
            pygame.draw.circle(screen, border, pos, 18, 3)

        for j, pos in enumerate(self.right_pos):
            color = self.COLORS[self.right_order[j]][1]
            pygame.draw.circle(screen, color, pos, 18)
            pygame.draw.circle(screen, (30, 30, 40), pos, 18, 3)


# =============================================================================
# Reusable Mechanic Families for All 28 Tasks (T1-T28)
# =============================================================================

_ITEM_COLORS = [
    (235, 85, 85),
    (75, 165, 255),
    (250, 205, 65),
    (80, 225, 130),
]


class DragDropSortMinigame(MiniGame):
    """Drag & drop / ordering family: T1, T2, T5, T11, T14, T17, T22, T23, T28."""

    def __init__(self, task_id="T1", title="Tri & Placement", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.title = title
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(232, 130, 560, 380)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 14)

        order = [0, 1, 2, 3]
        random.shuffle(order)
        self.targets = [pygame.Rect(272 + i * 124, 215, 96, 86) for i in range(4)]
        self.items = [
            {
                "color_idx": c_idx,
                "rect": pygame.Rect(272 + slot * 124, 370, 88, 64),
                "placed": False,
            }
            for slot, c_idx in enumerate(order)
        ]
        self.dragging_idx: int | None = None
        self.drag_offset = (0, 0)

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, item in enumerate(self.items):
                if not item["placed"] and item["rect"].collidepoint(event.pos):
                    self.dragging_idx = i
                    self.drag_offset = (
                        item["rect"].x - event.pos[0],
                        item["rect"].y - event.pos[1],
                    )
                    break
        elif event.type == pygame.MOUSEMOTION and self.dragging_idx is not None:
            item = self.items[self.dragging_idx]
            item["rect"].x = event.pos[0] + self.drag_offset[0]
            item["rect"].y = event.pos[1] + self.drag_offset[1]
        elif event.type == pygame.MOUSEBUTTONUP and self.dragging_idx is not None:
            item = self.items[self.dragging_idx]
            target = self.targets[item["color_idx"]]
            if target.collidepoint(item["rect"].center):
                item["rect"].center = target.center
                item["placed"] = True
                _play_sfx(self.sounds, "ui_click", volume=0.6)
                if all(it["placed"] for it in self.items):
                    self.done = True
            self.dragging_idx = None

    def draw(self, surface):
        _draw_panel(surface, self.panel, f"{self.task_id} — {self.title}", (250, 204, 21), self.font, self.close_rect)
        tip = self.small_font.render("Glisse chaque élément dans le cadre de la même couleur", True, (200, 210, 225))
        surface.blit(tip, (self.panel.x + 20, self.panel.y + 48))

        for i, tr in enumerate(self.targets):
            pygame.draw.rect(surface, (40, 46, 64), tr, border_radius=8)
            pygame.draw.rect(surface, _ITEM_COLORS[i], tr, 3, border_radius=8)
            lbl = self.small_font.render(f"#{i + 1}", True, _ITEM_COLORS[i])
            surface.blit(lbl, (tr.centerx - lbl.get_width() // 2, tr.bottom + 6))

        for item in self.items:
            col = _ITEM_COLORS[item["color_idx"]]
            pygame.draw.rect(surface, col, item["rect"], border_radius=8)
            pygame.draw.rect(surface, (255, 255, 255), item["rect"], 2, border_radius=8)


class TimingIndicatorMinigame(MiniGame):
    """Timing / moving needle family: T4, T6, T9, T21, T27."""

    def __init__(self, task_id="T4", title="Précision & Timing", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.title = title
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(252, 180, 520, 280)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.cursor = 0.0
        self.direction = 1
        self.hits = 0
        self.goal = 3

    def update(self, dt):
        self.cursor += self.direction * 320.0 * dt
        if self.cursor >= 420.0:
            self.cursor = 420.0
            self.direction = -1
        elif self.cursor <= 0.0:
            self.cursor = 0.0
            self.direction = 1

    def _trigger(self):
        if 165.0 <= self.cursor <= 255.0:
            self.hits += 1
            _play_sfx(self.sounds, "ui_click", volume=0.7)
            if self.hits >= self.goal:
                self.done = True
        else:
            self.hits = max(0, self.hits - 1)

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            self._trigger()
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.panel.collidepoint(event.pos):
            self._trigger()

    def draw(self, surface):
        _draw_panel(surface, self.panel, f"{self.task_id} — {self.title} ({self.hits}/{self.goal})", (255, 190, 75), self.font, self.close_rect)
        tip = self.small_font.render("Appuie sur [ESPACE] ou clique quand le curseur est dans le vert", True, (200, 210, 225))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 56))
        bar = pygame.Rect(302, 300, 420, 38)
        pygame.draw.rect(surface, (65, 72, 92), bar, border_radius=8)
        pygame.draw.rect(surface, (60, 225, 120), (bar.x + 165, bar.y, 90, 38))
        pygame.draw.rect(surface, (255, 255, 255), (bar.x + int(self.cursor) - 4, bar.y - 8, 8, 54), border_radius=3)


class DialSlidersMinigame(MiniGame):
    """Dials & RGB sliders family: T15, T16."""

    def __init__(self, task_id="T16", title="Réglage Précis", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.title = title
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(282, 140, 460, 360)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.targets = [random.randint(20, 80) for _ in range(3)]
        self.values = [10.0, 50.0, 90.0]
        self.dragging: int | None = None

    def _set_val(self, idx, my):
        clamped = max(220, min(420, my))
        self.values[idx] = (420 - clamped) / 2.0
        if all(abs(self.values[i] - self.targets[i]) <= 7 for i in range(3)):
            self.done = True

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i in range(3):
                sx = 392 + i * 120
                if abs(event.pos[0] - sx) < 30 and 205 <= event.pos[1] <= 435:
                    self.dragging = i
                    self._set_val(i, event.pos[1])
        elif event.type == pygame.MOUSEBUTTONUP:
            self.dragging = None
        elif event.type == pygame.MOUSEMOTION and self.dragging is not None:
            self._set_val(self.dragging, event.pos[1])

    def draw(self, surface):
        _draw_panel(surface, self.panel, f"{self.task_id} — {self.title}", (110, 210, 255), self.font, self.close_rect)
        tip = self.small_font.render("Aligne les 3 curseurs sur les repères verts", True, (200, 210, 225))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 48))
        bar_cols = [(240, 85, 85), (80, 225, 130), (85, 165, 255)]
        for i in range(3):
            sx = 392 + i * 120
            pygame.draw.line(surface, (90, 96, 118), (sx, 220), (sx, 420), 6)
            ty = int(420 - self.targets[i] * 2)
            pygame.draw.line(surface, (60, 235, 115), (sx - 24, ty), (sx + 24, ty), 4)
            cy = int(420 - self.values[i] * 2)
            pygame.draw.rect(surface, bar_cols[i], (sx - 18, cy - 9, 36, 18), border_radius=5)


class TraceAimMinigame(MiniGame):
    """Tracing / aiming / drone hold family: T12, T18, T19."""

    def __init__(self, task_id="T19", title="Visée & Traçage", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.title = title
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(262, 140, 500, 360)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.target = [float(self.panel.centerx), float(self.panel.centery + 15)]
        self.cursor = [float(self.panel.centerx - 90), float(self.panel.centery + 15)]
        self.hold_timer = 0.0
        self.goal_sec = 2.5

    def update(self, dt):
        keys = pygame.key.get_pressed()
        spd = 210.0 * dt
        if keys[pygame.K_LEFT] or keys[pygame.K_a] or keys[pygame.K_q]:
            self.cursor[0] -= spd
        if keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            self.cursor[0] += spd
        if keys[pygame.K_UP] or keys[pygame.K_w] or keys[pygame.K_z]:
            self.cursor[1] -= spd
        if keys[pygame.K_DOWN] or keys[pygame.K_s]:
            self.cursor[1] += spd

        if math.dist(self.cursor, self.target) <= 44.0:
            self.hold_timer += dt
            if self.hold_timer >= self.goal_sec:
                self.done = True
        else:
            self.hold_timer = max(0.0, self.hold_timer - dt * 0.5)

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEMOTION and event.buttons[0]:
            if self.panel.collidepoint(event.pos):
                self.cursor = [float(event.pos[0]), float(event.pos[1])]

    def draw(self, surface):
        _draw_panel(surface, self.panel, f"{self.task_id} — {self.title}", (140, 235, 195), self.font, self.close_rect)
        tip = self.small_font.render("Maintiens le curseur dans le cercle vert (Flèches ou souris)", True, (200, 210, 225))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 48))

        pygame.draw.circle(surface, (50, 180, 100), (int(self.target[0]), int(self.target[1])), 44, 3)
        inside = math.dist(self.cursor, self.target) <= 44.0
        pygame.draw.circle(surface, (110, 255, 140) if inside else (255, 200, 80), (int(self.cursor[0]), int(self.cursor[1])), 12)

        pct = min(1.0, self.hold_timer / self.goal_sec)
        bar = pygame.Rect(self.panel.x + 80, self.panel.bottom - 48, 340, 18)
        pygame.draw.rect(surface, (55, 62, 82), bar, border_radius=5)
        pygame.draw.rect(surface, (70, 230, 125), (bar.x, bar.y, int(bar.width * pct), bar.height), border_radius=5)


class MemoryLogicMinigame(MiniGame):
    """Memory / logic / selection family: T3, T7, T8, T10, T13, T24, T25, T26."""

    def __init__(self, task_id="T3", title="Mémoire & Logique", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.title = title
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(262, 150, 500, 340)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.sequence = random.sample(range(6), 3)
        self.progress = 0
        self.buttons = [
            pygame.Rect(312 + (i % 3) * 140, 250 + (i // 3) * 95, 110, 72)
            for i in range(6)
        ]

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, btn in enumerate(self.buttons):
                if btn.collidepoint(event.pos):
                    if i == self.sequence[self.progress]:
                        self.progress += 1
                        _play_sfx(self.sounds, "ui_click", volume=0.65)
                        if self.progress >= len(self.sequence):
                            self.done = True
                    else:
                        self.progress = 0
                    break

    def draw(self, surface):
        _draw_panel(surface, self.panel, f"{self.task_id} — {self.title}", (190, 155, 255), self.font, self.close_rect)
        target_str = " → ".join(str(x + 1) for x in self.sequence)
        tip = self.small_font.render(f"Clique les cases dans l'ordre : {target_str}", True, (235, 235, 250))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 52))
        for i, btn in enumerate(self.buttons):
            done_btn = i in self.sequence[: self.progress]
            col = (60, 200, 120) if done_btn else (52, 60, 84)
            pygame.draw.rect(surface, col, btn, border_radius=8)
            pygame.draw.rect(surface, (165, 180, 215), btn, 2, border_radius=8)
            lbl = self.font.render(str(i + 1), True, (255, 255, 255))
            surface.blit(lbl, (btn.centerx - lbl.get_width() // 2, btn.centery - lbl.get_height() // 2))


# =============================================================================
# 4 Sabotage Repair Minigames (S1-S4)
# =============================================================================


class S1RepairMinigame(MiniGame):
    """S1 (Lights Out): flip all 5 breakers from OFF to ON."""

    def __init__(self, task_id="S1", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(242, 170, 540, 300)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.switches = [False] * 5
        self.rects = [pygame.Rect(292 + i * 92, 275, 62, 110) for i in range(5)]

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, rect in enumerate(self.rects):
                if rect.collidepoint(event.pos):
                    self.switches[i] = not self.switches[i]
                    _play_sfx(self.sounds, "ui_click", volume=0.7)
                    if all(self.switches):
                        self.done = True
                    break

    def draw(self, surface):
        _draw_panel(surface, self.panel, "S1 — Disjoncteurs (5/5 ON)", (255, 210, 75), self.font, self.close_rect)
        tip = self.small_font.render("Active les 5 interrupteurs pour rétablir le courant", True, (210, 215, 230))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 52))
        for i, rect in enumerate(self.rects):
            on = self.switches[i]
            pygame.draw.rect(surface, (45, 52, 70), rect, border_radius=8)
            knob = pygame.Rect(rect.x + 8, rect.y + (10 if on else 58), rect.width - 16, 42)
            pygame.draw.rect(surface, (65, 225, 115) if on else (225, 70, 70), knob, border_radius=6)


class S2RepairMinigame(MiniGame):
    """S2 (Toxic Gas): hold valve button/key until synchronized with partner."""

    def __init__(self, task_id="S2", sounds=None, on_hold_change=None):
        super().__init__()
        self.task_id = task_id
        self.sounds = sounds
        self.on_hold_change = on_hold_change
        self.cancelled = False
        self.panel = pygame.Rect(262, 180, 500, 280)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.valve_rect = pygame.Rect(422, 285, 180, 82)
        self.holding = False
        self.hold_sec = 0.0

    def _set_holding(self, val: bool):
        if val != self.holding:
            self.holding = val
            if self.on_hold_change is not None:
                self.on_hold_change(val)

    def update(self, dt):
        if self.holding:
            self.hold_sec += dt
            if self.hold_sec >= 2.0:
                self.done = True
        else:
            self.hold_sec = 0.0

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self._set_holding(False)
            self.cancelled = True
            return
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.valve_rect.collidepoint(event.pos):
            self._set_holding(True)
        elif event.type == pygame.MOUSEBUTTONUP:
            self._set_holding(False)
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            self._set_holding(True)
        elif event.type == pygame.KEYUP and event.key == pygame.K_SPACE:
            self._set_holding(False)

    def draw(self, surface):
        _draw_panel(surface, self.panel, "S2 — Ventilation (Cafeteria + Gym)", (85, 235, 130), self.font, self.close_rect)
        tip = self.small_font.render("Maintiens le bouton (ou ESPACE) pour ouvrir la vanne", True, (210, 225, 215))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 52))
        col = (60, 220, 120) if self.holding else (180, 70, 70)
        pygame.draw.rect(surface, col, self.valve_rect, border_radius=12)
        lbl = self.font.render("MAINTENIR" if not self.holding else "ACTIF...", True, (255, 255, 255))
        surface.blit(lbl, (self.valve_rect.centerx - lbl.get_width() // 2, self.valve_rect.centery - lbl.get_height() // 2))


class S3RepairMinigame(MiniGame):
    """S3 (Comms Out): match frequency and amplitude sliders on live sine waves."""

    def __init__(self, task_id="S3", sounds=None):
        super().__init__()
        self.task_id = task_id
        self.sounds = sounds
        self.cancelled = False
        self.panel = pygame.Rect(232, 130, 560, 380)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 14)
        self.target_freq = 2.5
        self.target_amp = 42.0
        self.freq = 1.2
        self.amp = 18.0
        self.phase = 0.0

    def update(self, dt):
        self.phase += dt * 4.0
        if abs(self.freq - self.target_freq) <= 0.25 and abs(self.amp - self.target_amp) <= 5.0:
            self.done = True

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_LEFT:
                self.freq = max(0.8, self.freq - 0.2)
            elif event.key == pygame.K_RIGHT:
                self.freq = min(4.5, self.freq + 0.2)
            elif event.key == pygame.K_DOWN:
                self.amp = max(8.0, self.amp - 4.0)
            elif event.key == pygame.K_UP:
                self.amp = min(56.0, self.amp + 4.0)

    def draw(self, surface):
        _draw_panel(surface, self.panel, "S3 — Routeur (Signal Comms)", (110, 195, 255), self.font, self.close_rect)
        tip = self.small_font.render("Flèches Gauche/Droite : Fréquence  |  Haut/Bas : Amplitude", True, (200, 215, 235))
        surface.blit(tip, (self.panel.x + 20, self.panel.y + 48))

        graph = pygame.Rect(self.panel.x + 36, self.panel.y + 84, self.panel.width - 72, 180)
        pygame.draw.rect(surface, (14, 18, 28), graph, border_radius=8)
        pygame.draw.rect(surface, (70, 95, 130), graph, 2, border_radius=8)

        pts_t = []
        pts_p = []
        for x in range(0, graph.width, 4):
            t = x / 40.0
            pts_t.append((graph.x + x, graph.centery + math.sin(t * self.target_freq + self.phase) * self.target_amp))
            pts_p.append((graph.x + x, graph.centery + math.sin(t * self.freq + self.phase) * self.amp))
        pygame.draw.lines(surface, (60, 235, 120), False, pts_t, 3)
        pygame.draw.lines(surface, (255, 215, 70), False, pts_p, 2)


class S4RepairMinigame(MiniGame):
    """S4 (Print Room Fire): aim/spray extinguisher across fire base until 0%."""

    def __init__(self, task_id="S4", sounds=None, has_extinguisher=True):
        super().__init__()
        self.task_id = task_id
        self.sounds = sounds
        self.has_extinguisher = has_extinguisher
        self.cancelled = False
        self.panel = pygame.Rect(252, 140, 520, 360)
        self.close_rect = pygame.Rect(self.panel.right - 38, self.panel.y + 10, 28, 28)
        self.font = pygame.font.SysFont("arial", 20, bold=True)
        self.small_font = pygame.font.SysFont("arial", 15)
        self.fire_hp = 100.0
        self.fire_center = (self.panel.centerx, self.panel.centery + 55)

    def update(self, dt):
        if self.has_extinguisher and pygame.mouse.get_pressed()[0]:
            mx, my = pygame.mouse.get_pos()
            if math.dist((mx, my), self.fire_center) <= 68.0:
                self.fire_hp = max(0.0, self.fire_hp - 48.0 * dt)
                if self.fire_hp <= 0.0:
                    self.done = True

    def handle_event(self, event):
        if _check_close(event, self.close_rect):
            self.cancelled = True
            return
        if not self.has_extinguisher and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self.has_extinguisher = True
            self.done = True

    def draw(self, surface):
        title = "S4 — Extincteur (Print Room)" if self.has_extinguisher else "S4 — Prendre l'extincteur"
        _draw_panel(surface, self.panel, title, (255, 95, 70), self.font, self.close_rect)
        if not self.has_extinguisher:
            tip = self.font.render("Clique pour ramasser l'extincteur !", True, (255, 220, 120))
            surface.blit(tip, (self.panel.centerx - tip.get_width() // 2, self.panel.centery))
            return

        tip = self.small_font.render("Maintiens le clic sur la base du feu pour l'éteindre", True, (220, 220, 230))
        surface.blit(tip, (self.panel.x + 24, self.panel.y + 48))
        if self.fire_hp > 0:
            radius = int(20 + 0.48 * self.fire_hp + 5 * math.sin(pygame.time.get_ticks() * 0.02))
            pygame.draw.circle(surface, (255, 95, 25), self.fire_center, radius)
            pygame.draw.circle(surface, (255, 220, 80), self.fire_center, max(6, radius // 2))

        bar = pygame.Rect(self.panel.x + 80, self.panel.bottom - 48, 360, 20)
        pygame.draw.rect(surface, (60, 62, 74), bar, border_radius=6)
        pygame.draw.rect(surface, (255, 85, 45), (bar.x, bar.y, int(bar.width * (self.fire_hp / 100.0)), bar.height), border_radius=6)


# =============================================================================
# Task & Sabotage Factories (T1-T28 & S1-S4)
# =============================================================================

_FAMILY_CLASSES: dict[str, type[MiniGame]] = {
    "drag_drop": DragDropSortMinigame,
    "timing": TimingIndicatorMinigame,
    "dial_sliders": DialSlidersMinigame,
    "wiring": WiringMinigame,
    "trace_aim": TraceAimMinigame,
    "memory_logic": MemoryLogicMinigame,
}

SABOTAGE_MINIGAME_MAP: dict[str, type[MiniGame]] = {
    "S1": S1RepairMinigame,
    "blackout": S1RepairMinigame,
    "S2": S2RepairMinigame,
    "toxic_gas": S2RepairMinigame,
    "S3": S3RepairMinigame,
    "comms_down": S3RepairMinigame,
    "S4": S4RepairMinigame,
    "fire_print_room": S4RepairMinigame,
}


def _build_task_minigame_map() -> dict[str, type[MiniGame]]:
    from shared.task_catalog import TASK_CATALOG

    return {
        tid: _FAMILY_CLASSES.get(defn.family, MemoryLogicMinigame)
        for tid, defn in TASK_CATALOG.items()
    }


TASK_MINIGAME_MAP: dict[str, type[MiniGame]] = _build_task_minigame_map()


def create_task_minigame(task_id: str, sounds=None) -> MiniGame:
    """Instantiate the matching ``MiniGame`` for any task ``T1``-``T28``."""
    from shared.task_catalog import TASK_CATALOG

    defn = TASK_CATALOG.get(task_id)
    cls = TASK_MINIGAME_MAP.get(task_id, AudioMixerMinigame)
    if cls is WiringMinigame:
        return WiringMinigame(task_id=task_id, sounds=sounds)
    if cls in (DragDropSortMinigame, TimingIndicatorMinigame, DialSlidersMinigame, TraceAimMinigame, MemoryLogicMinigame):
        title = defn.title if defn is not None else task_id
        return cls(task_id=task_id, title=title, sounds=sounds)
    return cls(task_id=task_id, sounds=sounds)


def create_sabotage_minigame(sabotage_id_or_kind: str, **kwargs) -> MiniGame:
    """Instantiate the matching repair ``MiniGame`` for ``S1``-``S4`` or kind."""
    cls = SABOTAGE_MINIGAME_MAP.get(sabotage_id_or_kind, S1RepairMinigame)
    return cls(**kwargs)
