import pygame


def _play_sfx(sounds, name, volume=1.0, cooldown_ms=0):
    if sounds is None:
        return
    try:
        sounds.play(name, volume=volume, cooldown_ms=cooldown_ms)
    except TypeError:
        sounds.play(name)


class VotingUI:
    QUICK_PHRASES = [
        "Corps trouvé près de la scène !",
        "J'étais avec quelqu'un.",
        "C'est suspect...",
        "Je passe mon vote (Skip).",
    ]

    def __init__(self, screen_width, screen_height, outgoing_queue, sounds=None):
        self.width = screen_width
        self.height = screen_height
        self.outgoing_queue = outgoing_queue
        self.sounds = sounds
        self.font = pygame.font.SysFont("arial", 16)
        self.bold_font = pygame.font.SysFont("arial", 16, bold=True)
        self.small_font = pygame.font.SysFont("arial", 14)
        self.title_font = pygame.font.SysFont("arial", 23, bold=True)

        self.chat_history = []  # Liste de (sender, text)
        self.input_text = ""
        self.has_voted = False
        self.voted_players = set()
        self.reason_text = "Réunion d'urgence"
        self.player_buttons = {}
        self.skip_rect = pygame.Rect(45, screen_height - 78, 290, 44)
        self.phrase_rects = []

        # Animation d'expulsion
        self.expulsion_active = False
        self.expulsion_timer = 0.0
        self.expulsion_title = ""
        self.expulsion_sub = ""
        self.expulsion_color = (255, 220, 100)

    def start_meeting(self, caller, reason):
        self.has_voted = False
        self.voted_players.clear()
        self.input_text = ""
        self.expulsion_active = False
        self.expulsion_timer = 0.0
        self.reason_text = f"Réunion : {caller} ({reason})"

    def add_chat_message(self, sender, text):
        self.chat_history.append((sender, text))
        if len(self.chat_history) > 40:
            self.chat_history.pop(0)

    def mark_voted(self, pid):
        self.voted_players.add(pid)

    def trigger_expulsion(self, title, subtitle, color=(255, 220, 100), duration=3.0):
        self.expulsion_active = True
        self.expulsion_timer = duration
        self.expulsion_title = title
        self.expulsion_sub = subtitle
        self.expulsion_color = color
        _play_sfx(self.sounds, "eject", volume=0.8)

    def update(self, dt):
        if self.expulsion_active:
            self.expulsion_timer = max(0.0, self.expulsion_timer - dt)
            if self.expulsion_timer <= 0:
                self.expulsion_active = False
                return True  # Animation terminée
        return False

    def _wrap_text(self, text, max_width):
        words = text.split(" ")
        lines = []
        current = ""
        for w in words:
            test = (current + " " + w).strip()
            if self.font.size(test)[0] <= max_width:
                current = test
            else:
                if current:
                    lines.append(current)
                current = w
        if current:
            lines.append(current)
        return lines or [""]

    def handle_event(self, event, local_is_ghost):
        if local_is_ghost or self.expulsion_active:
            return

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_RETURN and self.input_text.strip():
                self.outgoing_queue.put({"type": "CHAT_MSG", "text": self.input_text.strip()})
                _play_sfx(self.sounds, "ui_click", volume=0.45)
                self.input_text = ""
            elif event.key == pygame.K_BACKSPACE:
                self.input_text = self.input_text[:-1]
            elif len(self.input_text) < 80 and event.unicode and event.unicode.isprintable():
                self.input_text += event.unicode

        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            pos = event.pos
            if not self.has_voted:
                for pid, rect in self.player_buttons.items():
                    if rect.collidepoint(pos):
                        self.outgoing_queue.put({"type": "CAST_VOTE", "target_id": pid})
                        self.has_voted = True
                        _play_sfx(self.sounds, "vote_cast", volume=0.75)
                        return
                if self.skip_rect.collidepoint(pos):
                    self.outgoing_queue.put({"type": "CAST_VOTE", "target_id": "SKIP"})
                    self.has_voted = True
                    _play_sfx(self.sounds, "vote_cast", volume=0.65)
                    return

            for idx, rect in enumerate(self.phrase_rects):
                if rect.collidepoint(pos):
                    self.outgoing_queue.put({"type": "CHAT_MSG", "text": self.QUICK_PHRASES[idx]})
                    _play_sfx(self.sounds, "ui_click", volume=0.55)
                    return

    def draw(self, screen, players, local_is_ghost, timer_sec=30):
        screen.fill((22, 26, 38))

        if self.expulsion_active:
            card = pygame.Rect(162, 190, 700, 260)
            pygame.draw.rect(screen, (32, 38, 56), card, border_radius=16)
            pygame.draw.rect(screen, self.expulsion_color, card, 3, border_radius=16)
            t1 = self.title_font.render(self.expulsion_title, True, self.expulsion_color)
            t2 = self.bold_font.render(self.expulsion_sub, True, (235, 240, 250))
            screen.blit(t1, (card.centerx - t1.get_width() // 2, card.y + 82))
            screen.blit(t2, (card.centerx - t2.get_width() // 2, card.y + 136))
            return

        # En-tête
        title = self.title_font.render(f"{self.reason_text}   |   Temps : {int(max(0, timer_sec))}s", True, (255, 220, 100))
        screen.blit(title, (45, 24))

        # Grille de vote (gauche)
        self.player_buttons.clear()
        mouse_pos = pygame.mouse.get_pos()
        y = 82
        for pid, p in players.items():
            rect = pygame.Rect(45, y, 290, 52)
            is_dead = p.get("is_ghost", False)
            hover = (not is_dead and not local_is_ghost and not self.has_voted and rect.collidepoint(mouse_pos))
            bg = (45, 48, 58) if is_dead else ((65, 105, 165) if hover else (45, 72, 114))
            pygame.draw.rect(screen, bg, rect, border_radius=8)
            pygame.draw.rect(screen, (115, 160, 225) if hover else (70, 88, 120), rect, 2, border_radius=8)

            # Pastille couleur joueur
            col = tuple(p.get("color", (120, 180, 255)))
            pygame.draw.circle(screen, col, (rect.x + 24, rect.centery), 11)

            label = p.get("name", "?") + (" (Éliminé)" if is_dead else "")
            screen.blit(self.bold_font.render(label, True, (165, 170, 180) if is_dead else (255, 255, 255)), (rect.x + 44, rect.y + 16))

            if pid in self.voted_players and not is_dead:
                badge = pygame.Rect(rect.right - 72, rect.y + 13, 62, 26)
                pygame.draw.rect(screen, (45, 175, 95), badge, border_radius=5)
                bt = self.small_font.render("A VOTÉ", True, (255, 255, 255))
                screen.blit(bt, (badge.centerx - bt.get_width() // 2, badge.centery - bt.get_height() // 2))

            if not is_dead and not local_is_ghost:
                self.player_buttons[pid] = rect
            y += 62

        # Bouton Skip / Confirmation
        if not local_is_ghost:
            skip_bg = (58, 62, 74) if self.has_voted else (140, 105, 38)
            pygame.draw.rect(screen, skip_bg, self.skip_rect, border_radius=8)
            skip_txt = "Vote enregistré !" if self.has_voted else "Passer le vote (Skip)"
            st = self.bold_font.render(skip_txt, True, (255, 255, 255))
            screen.blit(st, (self.skip_rect.centerx - st.get_width() // 2, self.skip_rect.centery - st.get_height() // 2))
        else:
            gt = self.bold_font.render("Mode Fantôme : vote désactivé", True, (190, 190, 210))
            screen.blit(gt, (45, self.skip_rect.y + 12))

        # Zone Chat (droite)
        chat_box = pygame.Rect(375, 82, 604, 326)
        pygame.draw.rect(screen, (30, 35, 48), chat_box, border_radius=8)
        pygame.draw.rect(screen, (62, 74, 98), chat_box, 1, border_radius=8)

        rendered_lines = []
        for sender, text in self.chat_history:
            col = (255, 215, 95) if sender == "SYSTÈME" else (120, 200, 255)
            wrapped = self._wrap_text(f"{sender}: {text}", chat_box.width - 28)
            for line in wrapped:
                rendered_lines.append((line, col))

        max_lines = (chat_box.height - 20) // 22
        cy = chat_box.y + 12
        for line, col in rendered_lines[-max_lines:]:
            screen.blit(self.font.render(line, True, col), (chat_box.x + 14, cy))
            cy += 22

        # Champ de saisie
        input_box = pygame.Rect(375, 422, 604, 40)
        pygame.draw.rect(screen, (45, 52, 68), input_box, border_radius=6)
        pygame.draw.rect(screen, (105, 165, 235) if not local_is_ghost else (70, 75, 88), input_box, 2, border_radius=6)
        if local_is_ghost:
            prompt = "Chat désactivé (Mode Fantôme)"
            pcol = (150, 155, 170)
        elif self.input_text:
            cursor = "|" if (pygame.time.get_ticks() // 500) % 2 == 0 else ""
            prompt = self.input_text + cursor
            pcol = (255, 255, 255)
        else:
            prompt = "Écrire un message puis [Entrée]..."
            pcol = (150, 160, 180)
        screen.blit(self.font.render(prompt, True, pcol), (input_box.x + 12, input_box.y + 10))

        # Boutons phrases rapides (grille 2x2)
        self.phrase_rects.clear()
        for idx, phrase in enumerate(self.QUICK_PHRASES):
            col_i = idx % 2
            row_i = idx // 2
            r = pygame.Rect(375 + col_i * 308, 478 + row_i * 46, 296, 36)
            hover = (not local_is_ghost and r.collidepoint(mouse_pos))
            pygame.draw.rect(screen, (72, 118, 150) if hover else (52, 84, 108), r, border_radius=6)
            screen.blit(self.small_font.render(phrase, True, (255, 255, 255)), (r.x + 12, r.y + 10))
            self.phrase_rects.append(r)