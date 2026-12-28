import math
import pygame


class FOVRaycaster:
    def __init__(self, screen_width, screen_height):
        self.width = screen_width
        self.height = screen_height
        self.fog_surface = pygame.Surface((screen_width, screen_height), pygame.SRCALPHA)
        self.wall_segments = []  # Liste de ((x1, y1), (x2, y2))

    def load_walls_from_rects(self, wall_rects):
        """Convertit les rectangles de collision de campus.tmx en segments (A, B)."""
        self.wall_segments.clear()
        for r in wall_rects:
            tl = (r.left, r.top)
            tr = (r.right, r.top)
            br = (r.right, r.bottom)
            bl = (r.left, r.bottom)
            self.wall_segments.extend([(tl, tr), (tr, br), (br, bl), (bl, tl)])

    def _ray_segment_intersection(self, ox, oy, dx, dy, seg):
        """Calcule l'intersection entre un rayon (O + t*D) et un segment (A, B)."""
        (x1, y1), (x2, y2) = seg
        sx, sy = x2 - x1, y2 - y1
        denom = dx * sy - dy * sx
        if abs(denom) < 1e-9:
            return None

        t = ((x1 - ox) * sy - (y1 - oy) * sx) / denom
        u = ((x1 - ox) * dy - (y1 - oy) * dx) / denom

        if t >= 0 and 0 <= u <= 1:
            return t, (ox + t * dx, oy + t * dy)
        return None

    def compute_visibility_polygon(self, origin, radius):
        """Projette des rayons vers les coins des murs et sur 360°."""
        ox, oy = origin
        angles = [math.radians(i) for i in range(0, 360, 6)]

        nearby_segments = []
        r_corner_sq = (radius * 1.25) ** 2
        for seg in self.wall_segments:
            (x1, y1), (x2, y2) = seg
            # Filtre par boîte englobante pour ne jamais rater un long mur
            if (
                max(x1, x2) < ox - radius
                or min(x1, x2) > ox + radius
                or max(y1, y2) < oy - radius
                or min(y1, y2) > oy + radius
            ):
                continue
            nearby_segments.append(seg)
            for px, py in (seg[0], seg[1]):
                if (px - ox) ** 2 + (py - oy) ** 2 <= r_corner_sq:
                    ang = math.atan2(py - oy, px - ox)
                    angles.extend([ang - 0.0002, ang, ang + 0.0002])

        angles.sort()
        polygon_points = []
        for ang in angles:
            dx, dy = math.cos(ang), math.sin(ang)
            closest_t = radius
            closest_pt = (ox + dx * radius, oy + dy * radius)

            for seg in nearby_segments:
                res = self._ray_segment_intersection(ox, oy, dx, dy, seg)
                if res and res[0] < closest_t:
                    closest_t, closest_pt = res

            polygon_points.append(closest_pt)

        return polygon_points

    def draw_fog(self, screen, player_world_pos, camera_offset, vision_radius, is_blackout=False):
        """Dessine le brouillard de guerre et découpe le polygone de visibilité."""
        if (self.width, self.height) != screen.get_size():
            self.width, self.height = screen.get_size()
            self.fog_surface = pygame.Surface((self.width, self.height), pygame.SRCALPHA)

        effective_radius = vision_radius * 0.42 if is_blackout else vision_radius
        poly_world = self.compute_visibility_polygon(player_world_pos, effective_radius)

        cam_x, cam_y = camera_offset
        poly_screen = [(px - cam_x, py - cam_y) for px, py in poly_world]

        alpha = 235 if is_blackout else 190
        self.fog_surface.fill((10, 12, 22, alpha))

        if len(poly_screen) >= 3:
            pygame.draw.polygon(self.fog_surface, (0, 0, 0, 0), poly_screen)

        screen.blit(self.fog_surface, (0, 0))