import math
import random
import pygame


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


class AudioMixerMinigame:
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


class TicketPrinterMinigame:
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


class ProjectorMinigame:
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


class WiringMinigame:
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