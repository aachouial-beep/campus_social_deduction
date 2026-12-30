import os
import pygame


_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FICHES_ROOT = os.path.join(_PROJECT_ROOT, "assets", "sprites", "fiche")

CHARACTER_FICHES = [
    {
        "label": "Yacine",
        "stem": "yacine_fiche",
        "info": 'Yacine "Ka3boura" — Organisateur / Festival Staff',
    },
    {
        "label": "Skert7",
        "stem": "skert7_fiche",
        "info": "Skert7 — Etudiant au Sac a Dos (Urbain)",
    },
    {
        "label": "L3arbi",
        "stem": "L3arbi_fiche",
        "info": "Larbi Mirvanosia — Mriyah, Domino & Cafe",
    },
    {
        "label": "Hmida",
        "stem": "hmida_fiche",
        "info": "Hmida — Qamis & Siwak (Serein, Observateur)",
    },
    {
        "label": "Akram",
        "stem": "akram_fiche",
        "info": "Akram — Cheche Bleu Ciel & Sweat Noir",
    },
    {
        "label": "Adem",
        "stem": "adem_fiche",
        "info": "Adem — Supporter d'El Kahla (ES Setif) | Tag: 6",
    },
    {
        "label": "Islem",
        "stem": "islem_fiche",
        "info": "Islem — Le Rappeur Merengue (Real Madrid) | Tag: 7",
    },
]


def _play_sfx(sounds, name, volume=1.0, cooldown_ms=0):
    if sounds is None:
        return
    try:
        sounds.play(name, volume=volume, cooldown_ms=cooldown_ms)
    except TypeError:
        sounds.play(name)


def _load_fiche_surface(stem):
    """Charge la fiche depuis assets/sprites/fiche/ (.jpeg, .jpg, .png ou .webp)."""
    for ext in (".jpeg", ".jpg", ".png", ".webp"):
        path = os.path.join(_FICHES_ROOT, stem + ext)
        if not os.path.isfile(path):
            continue
        try:
            img = pygame.image.load(path)
            return img.convert_alpha() if ext in (".png", ".webp") else img.convert()
        except pygame.error:
            try:
                from PIL import Image

                pil_img = Image.open(path).convert("RGBA")
                from_bytes = getattr(pygame.image, "frombytes", pygame.image.fromstring)
                return from_bytes(
                    pil_img.tobytes(), pil_img.size, "RGBA"
                ).convert_alpha()
            except Exception as exc:
                print(f"[WARN] Impossible de lire {path} : {exc}")
                return None
    return None


class CharactersViewer:
    def __init__(self, screen_width, screen_height, button_rect=None, sounds=None):
        self.is_open = False
        self.current_idx = 0
        self.sounds = sounds
        self._loaded = False
        self._raw_images = {}
        self._scaled_cache = {}

        # Sous le Ping en haut a droite (adapté à 1024x640, ne chevauche rien)
        self.button_rect = (
            pygame.Rect(button_rect)
            if button_rect is not None
            else pygame.Rect(screen_width - 165, 50, 145, 34)
        )

        self.title_font = pygame.font.SysFont("arial", 22, bold=True)
        self.btn_font = pygame.font.SysFont("arial", 15, bold=True)
        self.info_font = pygame.font.SysFont("arial", 15)
        self.arrow_font = pygame.font.SysFont("arial", 28, bold=True)

    def _ensure_loaded(self):
        if self._loaded or pygame.display.get_surface() is None:
            return
        self._loaded = True
        for item in CHARACTER_FICHES:
            surf = _load_fiche_surface(item["stem"])
            self._raw_images[item["stem"]] = surf
            if surf is None:
                print(f"[WARN] Fiche introuvable : assets/sprites/fiche/{item['stem']}.*")

    def _get_rects(self, screen_w, screen_h):
        panel_w = min(screen_w - 48, 1140)
        panel_h = min(screen_h - 48, 760)
        panel_rect = pygame.Rect(
            (screen_w - panel_w) // 2,
            (screen_h - panel_h) // 2,
            panel_w,
            panel_h,
        )
        close_rect = pygame.Rect(panel_rect.right - 46, panel_rect.top + 12, 34, 34)

        n = len(CHARACTER_FICHES)
        gap = 8
        tabs_area_w = panel_rect.w - 40
        tab_w = max(60, (tabs_area_w - gap * (n - 1)) // n)
        tab_y = panel_rect.top + 58
        tab_h = 34
        tab_rects = [
            pygame.Rect(panel_rect.left + 20 + i * (tab_w + gap), tab_y, tab_w, tab_h)
            for i in range(n)
        ]

        img_area = pygame.Rect(
            panel_rect.left + 64,
            tab_y + tab_h + 14,
            panel_rect.w - 128,
            panel_rect.bottom - (tab_y + tab_h + 14) - 52,
        )
        prev_rect = pygame.Rect(panel_rect.left + 12, img_area.centery - 28, 40, 56)
        next_rect = pygame.Rect(panel_rect.right - 52, img_area.centery - 28, 40, 56)
        return panel_rect, close_rect, tab_rects, img_area, prev_rect, next_rect

    def _get_scaled_image(self, stem, max_w, max_h):
        raw = self._raw_images.get(stem)
        if raw is None or max_w <= 0 or max_h <= 0:
            return None
        key = (stem, max_w, max_h)
        if key not in self._scaled_cache:
            iw, ih = raw.get_size()
            ratio = min(max_w / iw, max_h / ih)
            new_size = (max(1, int(iw * ratio)), max(1, int(ih * ratio)))
            self._scaled_cache[key] = pygame.transform.smoothscale(raw, new_size)
        return self._scaled_cache[key]

    def handle_event(self, event):
        """Retourne True si l'evenement est consomme par le bouton ou la fenetre."""
        surf = pygame.display.get_surface()
        screen_w, screen_h = surf.get_size() if surf else (1024, 640)

        if not self.is_open:
            if (
                event.type == pygame.MOUSEBUTTONDOWN
                and event.button == 1
                and self.button_rect.collidepoint(event.pos)
            ):
                self.is_open = True
                _play_sfx(self.sounds, "ui_click", volume=0.6)
                return True
            if event.type == pygame.KEYDOWN and event.key == pygame.K_F1:
                self.is_open = True
                _play_sfx(self.sounds, "ui_click", volume=0.6)
                return True
            return False

        n = len(CHARACTER_FICHES)
        if event.type == pygame.KEYDOWN:
            prev_idx = self.current_idx
            if event.key in (pygame.K_ESCAPE, pygame.K_F1):
                self.is_open = False
                _play_sfx(self.sounds, "ui_click", volume=0.55)
            elif event.key in (pygame.K_RIGHT, pygame.K_d):
                self.current_idx = (self.current_idx + 1) % n
            elif event.key in (pygame.K_LEFT, pygame.K_a, pygame.K_q):
                self.current_idx = (self.current_idx - 1) % n
            elif pygame.K_1 <= event.key <= pygame.K_7:
                self.current_idx = event.key - pygame.K_1
            if self.current_idx != prev_idx:
                _play_sfx(self.sounds, "ui_click", volume=0.5)
            return True

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            panel_rect, close_rect, tab_rects, _, prev_rect, next_rect = self._get_rects(
                screen_w, screen_h
            )
            pos = event.pos
            prev_idx = self.current_idx
            if close_rect.collidepoint(pos) or not panel_rect.collidepoint(pos):
                self.is_open = False
                _play_sfx(self.sounds, "ui_click", volume=0.55)
            elif prev_rect.collidepoint(pos):
                self.current_idx = (self.current_idx - 1) % n
            elif next_rect.collidepoint(pos):
                self.current_idx = (self.current_idx + 1) % n
            else:
                for i, rect in enumerate(tab_rects):
                    if rect.collidepoint(pos):
                        self.current_idx = i
                        break
            if self.current_idx != prev_idx:
                _play_sfx(self.sounds, "ui_click", volume=0.5)
            return True

        return False

    def draw_button(self, screen, label="Personnages"):
        """Dessine le bouton cliquable sur le menu/lobby ou le HUD."""
        hovered = self.button_rect.collidepoint(pygame.mouse.get_pos())
        bg = (42, 74, 120) if hovered else (24, 42, 72)
        border = (140, 210, 255) if hovered else (85, 160, 235)
        pygame.draw.rect(screen, bg, self.button_rect, border_radius=8)
        pygame.draw.rect(screen, border, self.button_rect, 2, border_radius=8)
        txt = self.btn_font.render(label, True, (240, 248, 255))
        screen.blit(
            txt,
            (
                self.button_rect.centerx - txt.get_width() // 2,
                self.button_rect.centery - txt.get_height() // 2,
            ),
        )

    def draw_overlay(self, screen):
        """Dessine la galerie plein ecran quand self.is_open == True."""
        if not self.is_open:
            return
        self._ensure_loaded()

        screen_w, screen_h = screen.get_size()
        mouse_pos = pygame.mouse.get_pos()

        backdrop = pygame.Surface((screen_w, screen_h), pygame.SRCALPHA)
        backdrop.fill((8, 12, 22, 215))
        screen.blit(backdrop, (0, 0))

        panel_rect, close_rect, tab_rects, img_area, prev_rect, next_rect = self._get_rects(
            screen_w, screen_h
        )
        pygame.draw.rect(screen, (16, 30, 54), panel_rect, border_radius=12)
        pygame.draw.rect(screen, (95, 175, 245), panel_rect, 2, border_radius=12)

        title = self.title_font.render(
            "CAMPUS FEST — PERSONNAGES", True, (240, 248, 255)
        )
        screen.blit(title, (panel_rect.left + 20, panel_rect.top + 16))

        close_col = (215, 65, 65) if close_rect.collidepoint(mouse_pos) else (145, 45, 52)
        pygame.draw.rect(screen, close_col, close_rect, border_radius=7)
        x_txt = self.btn_font.render("X", True, (255, 255, 255))
        screen.blit(
            x_txt,
            (
                close_rect.centerx - x_txt.get_width() // 2,
                close_rect.centery - x_txt.get_height() // 2,
            ),
        )

        for i, rect in enumerate(tab_rects):
            active = i == self.current_idx
            hovered = rect.collidepoint(mouse_pos)
            bg = (52, 122, 200) if active else ((36, 62, 102) if hovered else (24, 44, 76))
            border = (195, 230, 255) if active else (75, 125, 185)
            pygame.draw.rect(screen, bg, rect, border_radius=7)
            pygame.draw.rect(screen, border, rect, 2 if active else 1, border_radius=7)
            lbl = self.btn_font.render(CHARACTER_FICHES[i]["label"], True, (255, 255, 255))
            screen.blit(
                lbl,
                (rect.centerx - lbl.get_width() // 2, rect.centery - lbl.get_height() // 2),
            )

        pygame.draw.rect(screen, (10, 20, 38), img_area, border_radius=8)
        pygame.draw.rect(screen, (55, 105, 160), img_area, 1, border_radius=8)

        current = CHARACTER_FICHES[self.current_idx]
        scaled = self._get_scaled_image(
            current["stem"], img_area.w - 12, img_area.h - 12
        )
        if scaled is not None:
            screen.blit(scaled, scaled.get_rect(center=img_area.center))
        else:
            miss = self.info_font.render(
                f"Image introuvable : assets/sprites/fiche/{current['stem']}.*",
                True,
                (255, 175, 105),
            )
            screen.blit(miss, miss.get_rect(center=img_area.center))

        for rect, symbol in ((prev_rect, "<"), (next_rect, ">")):
            col = (52, 102, 165) if rect.collidepoint(mouse_pos) else (26, 48, 82)
            pygame.draw.rect(screen, col, rect, border_radius=8)
            pygame.draw.rect(screen, (110, 185, 245), rect, 1, border_radius=8)
            s_txt = self.arrow_font.render(symbol, True, (255, 255, 255))
            screen.blit(s_txt, s_txt.get_rect(center=rect.center))

        counter = f"{self.current_idx + 1} / {len(CHARACTER_FICHES)}"
        info_txt = self.info_font.render(
            f"{counter}  |  {current['info']}  |  [Fleches] Changer  [Esc] Fermer",
            True,
            (205, 225, 250),
        )
        screen.blit(
            info_txt,
            (panel_rect.centerx - info_txt.get_width() // 2, panel_rect.bottom - 34),
        )


if __name__ == "__main__":
    # Test rapide : py -m client.characters_viewer
    pygame.init()
    screen = pygame.display.set_mode((1024, 640))
    pygame.display.set_caption("Test Galerie Personnages")
    clock = pygame.time.Clock()
    viewer = CharactersViewer(1024, 640, button_rect=(412, 293, 200, 54))

    running = True
    while running:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
                break
            viewer.handle_event(ev)
        screen.fill((20, 32, 52))
        viewer.draw_button(screen, "Voir Personnages")
        viewer.draw_overlay(screen)
        pygame.display.flip()
        clock.tick(60)
    pygame.quit()