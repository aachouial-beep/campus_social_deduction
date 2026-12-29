import os
import re
from collections import deque
import pygame

# Y-l9a l-dossier assets/sprites/yacine b tari9a automatikiya men blasset had l-fichier
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_YACINE_FOLDER = os.path.join(BASE_DIR, "assets", "sprites", "yacine")


def _remove_edge_bg(surf: pygame.Surface) -> pygame.Surface:
    """Y-na7i l-fond l-abyad wella l-akhdar men l-haffat bark (bla ma y-mass l-badge/clipboard)."""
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
        return surf  # Deja transparent

    if r0 >= 235 and g0 >= 235 and b0 >= 235:
        is_bg = lambda r, g, b, a: a > 0 and r >= 235 and g >= 235 and b >= 235
    elif g0 >= 150 and g0 > r0 + 40 and g0 > b0 + 40:
        is_bg = lambda r, g, b, a: a > 0 and g >= 150 and g > r + 40 and g > b + 40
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


def _load_clean_frame(path: str, target_height: int) -> pygame.Surface:
    img = pygame.image.load(path)
    img = _remove_edge_bg(img)

    bbox = img.get_bounding_rect(min_alpha=20)
    if bbox.width > 0 and bbox.height > 0:
        img = img.subsurface(bbox).copy()

    ratio = target_height / img.get_height()
    new_w = max(1, int(img.get_width() * ratio))
    return pygame.transform.smoothscale(img, (new_w, target_height))


def load_yacine_sprites(folder: str = DEFAULT_YACINE_FOLDER, target_height: int = 96) -> dict:
    """Y-chargi down_*.png, up_*.png, right_*.png w y-sana3 left men right."""
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"Dossier ma l9inahch: {folder}")

    sprites = {"down": [], "up": [], "right": [], "left": []}

    for direction in ("down", "up", "right"):
        pattern = re.compile(rf"^{direction}_(\d+)\.png$", re.IGNORECASE)
        matches = []
        for fname in os.listdir(folder):
            m = pattern.match(fname)
            if m:
                matches.append((int(m.group(1)), fname))
        matches.sort(key=lambda item: item[0])

        for _, fname in matches:
            full_path = os.path.join(folder, fname)
            sprites[direction].append(_load_clean_frame(full_path, target_height))

    if not any((sprites["down"], sprites["up"], sprites["right"])):
        raise FileNotFoundError(
            f"Ma kayen 7atta sprite (down_1.png, right_1.png, up_1.png) f {folder}"
        )

    fallback = sprites["down"] or sprites["right"] or sprites["up"]
    for d in ("down", "up", "right"):
        if not sprites[d]:
            sprites[d] = fallback

    # Left = right ma9loub horizontalement
    sprites["left"] = [pygame.transform.flip(img, True, False) for img in sprites["right"]]
    return sprites


class YacineSprite:
    def __init__(self, x: float, y: float, folder: str = DEFAULT_YACINE_FOLDER, target_height: int = 96):
        self.x = x
        self.y = y  # Ligne t3 rajlih (midbottom)
        self.speed = 220.0
        self.sprites = load_yacine_sprites(folder, target_height)
        self.direction = "down"
        self.frame_index = 0
        self.frame_timer = 0.0
        self.frame_duration = 0.14

    def update(self, dx: float, dy: float, dt: float) -> None:
        moving = dx != 0 or dy != 0
        if moving:
            length = (dx * dx + dy * dy) ** 0.5
            self.x += (dx / length) * self.speed * dt
            self.y += (dy / length) * self.speed * dt

            if abs(dx) >= abs(dy):
                self.direction = "right" if dx > 0 else "left"
            else:
                self.direction = "down" if dy > 0 else "up"

            self.frame_timer += dt
            if self.frame_timer >= self.frame_duration:
                self.frame_timer = 0.0
                self.frame_index = (self.frame_index + 1) % len(self.sprites[self.direction])
        else:
            self.frame_index = 0
            self.frame_timer = 0.0

    def draw(self, surface: pygame.Surface) -> None:
        frames = self.sprites[self.direction]
        img = frames[self.frame_index % len(frames)]
        rect = img.get_rect(midbottom=(int(self.x), int(self.y)))
        surface.blit(img, rect)