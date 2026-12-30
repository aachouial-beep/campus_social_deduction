import math
import pygame

try:
    from client.characters_viewer import CHARACTER_FICHES
    _CHAR_COUNT = len(CHARACTER_FICHES)
except Exception:
    _CHAR_COUNT = 7


def _draw_gear_icon(screen, cx, cy, outer_r, inner_r, hole_r, teeth, color, bg_color):
    """Dessine une icone d'engrenage nette sans dependre d'une image."""
    pts = []
    step = (2.0 * math.pi) / teeth
    for i in range(teeth):
        a = i * step
        pts.append((cx + math.cos(a - 0.16) * outer_r, cy + math.sin(a - 0.16) * outer_r))
        pts.append((cx + math.cos(a + 0.16) * outer_r, cy + math.sin(a + 0.16) * outer_r))
        v = a + step * 0.5
        pts.append((cx + math.cos(v - 0.20) * inner_r, cy + math.sin(v - 0.20) * inner_r))
        pts.append((cx + math.cos(v + 0.20) * inner_r, cy + math.sin(v + 0.20) * inner_r))
    pygame.draw.polygon(screen, color, pts)
    pygame.draw.circle(screen, color, (cx, cy), int(inner_r) + 1)
    pygame.draw.circle(screen, bg_color, (cx, cy), int(hole_r))


class SettingsUI:
    """Bouton icone Parametres + panneau Audio detaille + acces Personnages."""

    SLIDER_ROWS = [
        ("master", "Volume global", "ui_click"),
        ("music", "Musique de fond", None),
        ("actions", "Actions & alertes", "report"),
        ("minigames", "Mini-jeux", "task_ok"),
        ("ui", "Interface & chat", "chat_msg"),
        ("steps", "Bruits de pas", "step"),
    ]

    def __init__(self, screen_width, screen_height, sounds, button_rect=None):
        self.sounds = sounds
        self.is_open = False
        self.dragging_key = None

        self.button_rect = (
            pygame.Rect(button_rect)
            if button_rect is not None
            else pygame.Rect(screen_width - 58, 50, 38, 38)
        )
        panel_w, panel_h = 660, 540
        self.panel_rect = pygame.Rect(
            (screen_width - panel_w) // 2,
            (screen_height - panel_h) // 2,
            panel_w,
            panel_h,
        )

        self.title_font = pygame.font.SysFont("arial", 22, bold=True)
        self.section_font = pygame.font.SysFont("arial", 14, bold=True)
        self.font = pygame.font.SysFont("arial", 15, bold=True)
        self.small_font = pygame.font.SysFont("arial", 13)
        self.arrow_font = pygame.font.SysFont("arial", 22, bold=True)

    def _get_layout(self):
        p = self.panel_rect
        close_rect = pygame.Rect(p.right - 46, p.top + 12, 34, 34)

        y_offsets = (66, 114, 196, 238, 280, 322)
        heights = (38, 38, 36, 36, 36, 36)
        rows = []
        for (key, label, preview), y_off, h in zip(self.SLIDER_ROWS, y_offsets, heights):
            cy = p.top + y_off + h // 2
            minus_rect = pygame.Rect(p.left + 218, cy - 13, 26, 26)
            track_rect = pygame.Rect(p.left + 252, cy - 5, 224, 10)
            hit_rect = pygame.Rect(track_rect.x - 8, cy - 15, track_rect.w + 16, 30)
            plus_rect = pygame.Rect(p.left + 484, cy - 13, 26, 26)
            pct_center = (p.left + 542, cy)
            mute_rect = pygame.Rect(p.left + 572, cy - 13, 58, 26)
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "preview": preview,
                    "cy": cy,
                    "minus": minus_rect,
                    "track": track_rect,
                    "hit": hit_rect,
                    "plus": plus_rect,
                    "pct_center": pct_center,
                    "mute": mute_rect,
                }
            )

        btn_y = p.top + 372
        btn_h = 38
        btn_w = (p.w - 60 - 24) // 3
        btn_mute_all = pygame.Rect(p.left + 30, btn_y, btn_w, btn_h)
        btn_test = pygame.Rect(btn_mute_all.right + 12, btn_y, btn_w, btn_h)
        btn_reset = pygame.Rect(btn_test.right + 12, btn_y, btn_w, btn_h)
        btn_chars = pygame.Rect(p.left + 30, p.top + 440, p.w - 60, 56)

        return close_rect, rows, btn_mute_all, btn_test, btn_reset, btn_chars

    def _apply_slider_from_x(self, key, mx, track_rect, save=False):
        ratio = (mx - track_rect.x) / max(1, track_rect.w)
        val = max(0.0, min(1.0, ratio))
        self.sounds.set_volume(key, val, save=save)

    def _play_preview(self, preview_name):
        if preview_name:
            self.sounds.play(preview_name, volume=0.75, cooldown_ms=140)

    def _play_test_sound(self):
        if self.sounds.muted:
            return
        for name in ("task_ok", "report", "ui_click", "step"):
            if self.sounds.is_channel_on(self.sounds.get_category(name)):
                self.sounds.play(name, volume=0.8)
                return

    def handle_event(self, event, allow_button_click=True):
        """Retourne False, True (evenement consomme) ou 'OPEN_CHARACTERS'."""
        if not self.is_open:
            if (
                allow_button_click
                and event.type == pygame.MOUSEBUTTONDOWN
                and event.button == 1
                and self.button_rect.collidepoint(event.pos)
            ):
                self.is_open = True
                self.dragging_key = None
                self.sounds.play("ui_click", volume=0.6)
                return True
            return False

        close_rect, rows, btn_mute_all, btn_test, btn_reset, btn_chars = self._get_layout()
        row_map = {r["key"]: r for r in rows}

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.is_open = False
                self.dragging_key = None
                self.sounds.play("ui_click", volume=0.55)
            return True

        if event.type == pygame.MOUSEMOTION and self.dragging_key is not None:
            r = row_map.get(self.dragging_key)
            if r is not None:
                self._apply_slider_from_x(self.dragging_key, event.pos[0], r["track"], save=False)
            return True

        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self.dragging_key is not None:
                r = row_map.get(self.dragging_key)
                self.dragging_key = None
                self.sounds.save_settings()
                if r is not None:
                    self._play_preview(r["preview"])
            return True

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            pos = event.pos
            if close_rect.collidepoint(pos) or not self.panel_rect.collidepoint(pos):
                self.is_open = False
                self.dragging_key = None
                self.sounds.play("ui_click", volume=0.55)
                return True

            for r in rows:
                key = r["key"]
                if r["hit"].collidepoint(pos):
                    self.dragging_key = key
                    self._apply_slider_from_x(key, pos[0], r["track"], save=False)
                    return True
                if r["minus"].collidepoint(pos):
                    cur = self.sounds.get_volume(key)
                    self.sounds.set_volume(key, cur - 0.10, save=True)
                    self._play_preview(r["preview"])
                    return True
                if r["plus"].collidepoint(pos):
                    cur = self.sounds.get_volume(key)
                    self.sounds.set_volume(key, cur + 0.10, save=True)
                    self._play_preview(r["preview"])
                    return True
                if r["mute"].collidepoint(pos):
                    is_now_on = self.sounds.toggle_channel(key)
                    if is_now_on:
                        self._play_preview(r["preview"])
                    return True

            if btn_mute_all.collidepoint(pos):
                muted = self.sounds.toggle_mute()
                if not muted:
                    self.sounds.play("ui_click", volume=0.6)
                return True
            if btn_test.collidepoint(pos):
                self._play_test_sound()
                return True
            if btn_reset.collidepoint(pos):
                self.sounds.reset_defaults()
                self.sounds.play("ui_click", volume=0.7)
                return True
            if btn_chars.collidepoint(pos):
                self.sounds.play("ui_click", volume=0.65)
                return "OPEN_CHARACTERS"
            return True

        return False

    def draw_button(self, screen):
        """Dessine l'icone engrenage en haut a droite."""
        mouse_pos = pygame.mouse.get_pos()
        hovered = self.button_rect.collidepoint(mouse_pos)
        bg = (42, 74, 120) if (hovered or self.is_open) else (24, 42, 72)
        border = (140, 210, 255) if (hovered or self.is_open) else (85, 160, 235)
        icon_col = (245, 250, 255) if not self.sounds.muted else (175, 185, 200)

        pygame.draw.rect(screen, bg, self.button_rect, border_radius=9)
        pygame.draw.rect(screen, border, self.button_rect, 2, border_radius=9)
        _draw_gear_icon(
            screen,
            self.button_rect.centerx,
            self.button_rect.centery,
            outer_r=12,
            inner_r=8.5,
            hole_r=4.2,
            teeth=8,
            color=icon_col,
            bg_color=bg,
        )

        if self.sounds.muted:
            pygame.draw.line(
                screen,
                (235, 82, 82),
                (self.button_rect.left + 8, self.button_rect.bottom - 8),
                (self.button_rect.right - 8, self.button_rect.top + 8),
                3,
            )

        if hovered and not self.is_open:
            label = "Paramètres (Muet)" if self.sounds.muted else "Paramètres"
            tip = self.small_font.render(label, True, (240, 248, 255))
            tip_rect = pygame.Rect(
                self.button_rect.left - tip.get_width() - 22,
                self.button_rect.centery - 13,
                tip.get_width() + 16,
                26,
            )
            pygame.draw.rect(screen, (18, 28, 46), tip_rect, border_radius=6)
            pygame.draw.rect(screen, (95, 165, 235), tip_rect, 1, border_radius=6)
            screen.blit(tip, (tip_rect.x + 8, tip_rect.y + 5))

    def draw_overlay(self, screen):
        if not self.is_open:
            return

        screen_w, screen_h = screen.get_size()
        mouse_pos = pygame.mouse.get_pos()

        backdrop = pygame.Surface((screen_w, screen_h), pygame.SRCALPHA)
        backdrop.fill((8, 12, 22, 200))
        screen.blit(backdrop, (0, 0))

        p = self.panel_rect
        pygame.draw.rect(screen, (18, 26, 44), p, border_radius=14)
        pygame.draw.rect(screen, (95, 175, 245), p, 2, border_radius=14)

        close_rect, rows, btn_mute_all, btn_test, btn_reset, btn_chars = self._get_layout()

        # En-tete
        _draw_gear_icon(screen, p.left + 32, p.top + 30, 11, 7.8, 3.8, 8, (140, 210, 255), (18, 26, 44))
        title = self.title_font.render("PARAMÈTRES", True, (242, 248, 255))
        screen.blit(title, (p.left + 52, p.top + 16))

        c_col = (215, 65, 65) if close_rect.collidepoint(mouse_pos) else (145, 45, 52)
        pygame.draw.rect(screen, c_col, close_rect, border_radius=7)
        x_txt = self.font.render("X", True, (255, 255, 255))
        screen.blit(x_txt, x_txt.get_rect(center=close_rect.center))

        # Separateur + sous-titre categories
        pygame.draw.line(screen, (48, 68, 102), (p.left + 30, p.top + 162), (p.right - 30, p.top + 162), 1)
        sub = self.section_font.render("Bruitages par catégorie :", True, (160, 192, 228))
        screen.blit(sub, (p.left + 30, p.top + 170))

        master_muted = self.sounds.muted

        for r in rows:
            key = r["key"]
            cy = r["cy"]
            val = self.sounds.get_volume(key)
            ch_on = self.sounds.is_channel_on(key)
            effective_on = ch_on and (not master_muted or key == "master")

            lbl_col = (235, 242, 252) if effective_on else (130, 142, 162)
            lbl_surf = self.font.render(r["label"], True, lbl_col)
            screen.blit(lbl_surf, (p.left + 30, cy - lbl_surf.get_height() // 2))

            # Boutons - et +
            for b_rect, sym in ((r["minus"], "-"), (r["plus"], "+")):
                hov = b_rect.collidepoint(mouse_pos)
                b_bg = (62, 92, 140) if hov else (38, 54, 82)
                pygame.draw.rect(screen, b_bg, b_rect, border_radius=6)
                pygame.draw.rect(screen, (95, 138, 196), b_rect, 1, border_radius=6)
                s_txt = self.font.render(sym, True, (245, 250, 255))
                screen.blit(s_txt, s_txt.get_rect(center=b_rect.center))

            # Barre slider
            tr = r["track"]
            pygame.draw.rect(screen, (46, 56, 78), tr, border_radius=5)
            fill_w = int(tr.w * val)
            if fill_w > 0:
                fill_col = (76, 178, 255) if (effective_on and key in ("master", "music")) else (
                    (78, 214, 152) if effective_on else (96, 104, 122)
                )
                pygame.draw.rect(screen, fill_col, (tr.x, tr.y, fill_w, tr.h), border_radius=5)

            knob_x = tr.x + fill_w
            knob_col = (248, 252, 255) if effective_on else (165, 172, 188)
            knob_r = 9 if (self.dragging_key == key or r["hit"].collidepoint(mouse_pos)) else 7
            pygame.draw.circle(screen, knob_col, (knob_x, tr.centery), knob_r)
            pygame.draw.circle(screen, (22, 34, 56), (knob_x, tr.centery), knob_r, 2)

            # Pourcentage
            pct_str = f"{int(round(val * 100))}%"
            pct_surf = self.font.render(pct_str, True, lbl_col)
            screen.blit(pct_surf, pct_surf.get_rect(center=r["pct_center"]))

            # Toggle ON / OFF
            m_rect = r["mute"]
            if ch_on:
                m_bg = (52, 168, 102) if not m_rect.collidepoint(mouse_pos) else (66, 192, 118)
                m_txt = "ON"
            else:
                m_bg = (145, 58, 66) if not m_rect.collidepoint(mouse_pos) else (175, 72, 80)
                m_txt = "OFF"
            pygame.draw.rect(screen, m_bg, m_rect, border_radius=6)
            mt_surf = self.small_font.render(m_txt, True, (255, 255, 255))
            screen.blit(mt_surf, mt_surf.get_rect(center=m_rect.center))

        # Boutons rapides audio
        mute_label = "Réactiver [F9]" if master_muted else "Tout couper [F9]"
        mute_bg = (175, 62, 68) if master_muted else (52, 72, 108)
        for rect, txt, base_col, hov_col in (
            (btn_mute_all, mute_label, mute_bg, (198, 76, 82) if master_muted else (70, 98, 146)),
            (btn_test, "Tester le son", (42, 118, 165), (58, 144, 198)),
            (btn_reset, "Par défaut", (68, 76, 98), (92, 104, 132)),
        ):
            col = hov_col if rect.collidepoint(mouse_pos) else base_col
            pygame.draw.rect(screen, col, rect, border_radius=8)
            pygame.draw.rect(screen, (118, 162, 214), rect, 1, border_radius=8)
            s = self.font.render(txt, True, (248, 252, 255))
            screen.blit(s, s.get_rect(center=rect.center))

        # Separateur + acces Personnages
        pygame.draw.line(screen, (48, 68, 102), (p.left + 30, p.top + 426), (p.right - 30, p.top + 426), 1)
        ch_hov = btn_chars.collidepoint(mouse_pos)
        ch_bg = (46, 92, 152) if ch_hov else (30, 58, 98)
        ch_border = (175, 222, 255) if ch_hov else (96, 166, 236)
        pygame.draw.rect(screen, ch_bg, btn_chars, border_radius=10)
        pygame.draw.rect(screen, ch_border, btn_chars, 2, border_radius=10)

        ch_title = self.title_font.render("Personnages", True, (245, 250, 255))
        ch_sub = self.small_font.render(
            f"Voir les {_CHAR_COUNT} fiches des personnages  [F1]",
            True,
            (196, 224, 250),
        )
        screen.blit(ch_title, (btn_chars.x + 22, btn_chars.y + 6))
        screen.blit(ch_sub, (btn_chars.x + 22, btn_chars.y + 32))
        chev = self.arrow_font.render(">", True, (210, 235, 255))
        screen.blit(chev, (btn_chars.right - 30, btn_chars.centery - chev.get_height() // 2))

        tip = self.small_font.render(
            "[F9] Muet rapide   |   [F10] Paramètres   |   [F1] Personnages   |   [Échap] Fermer",
            True,
            (168, 192, 222),
        )
        screen.blit(tip, (p.centerx - tip.get_width() // 2, p.top + 510))