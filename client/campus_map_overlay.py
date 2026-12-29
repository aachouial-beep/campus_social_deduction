"""Interactive schematic Campus Map Overlay (toggled with TAB) for Campus Fest.

Reads all zones and portal connections from ``server.map_loader.WorldMap``.
Highlights the current zone, shows remaining task markers, and allows ghost
players to click any zone card to teleport to its first spawn point.
"""

from __future__ import annotations

from typing import Iterable

import pygame

from server.map_loader import DEFAULT_ZONES_DIR, WorldMap

# Normalized (0.0..1.0) positions matching the Campus Fest building layout.
_ZONE_POSITIONS: dict[str, tuple[float, float]] = {
    # North-West Computer Lab wing
    "classroom_computer_lab_nw_1": (0.07, 0.14),
    "classroom_computer_lab_nw_2": (0.07, 0.25),
    "corridor_3_computer_lab_west": (0.16, 0.20),
    "classroom_computer_lab_nw_3": (0.25, 0.14),
    "classroom_computer_lab_nw_4": (0.25, 0.25),
    # North Wing
    "room1_gym": (0.41, 0.13),
    "room2_office": (0.41, 0.24),
    "corridor_1_entrance": (0.50, 0.19),
    "cafeteria": (0.59, 0.13),
    "room4_club": (0.59, 0.24),
    # North-East Computer Lab wing
    "classroom_computer_lab_ne_1": (0.75, 0.14),
    "classroom_computer_lab_ne_2": (0.75, 0.25),
    "corridor_3_computer_lab_east": (0.84, 0.20),
    "classroom_computer_lab_ne_3": (0.93, 0.14),
    "classroom_computer_lab_ne_4": (0.93, 0.25),
    # Central Merged Back Corridor
    "back_corridor_building": (0.50, 0.37),
    # Central Hub around Entrance Hall
    "admin_office": (0.37, 0.49),
    "room5_meeting": (0.37, 0.59),
    "entrance_hall": (0.50, 0.52),
    "room6_storage": (0.63, 0.49),
    "room3_print": (0.63, 0.59),
    # South-West Classrooms & Amphi wing
    "classroom_td_sw_1": (0.08, 0.67),
    "classroom_td_sw_2": (0.08, 0.77),
    "corridor_2_classroom_west": (0.17, 0.72),
    "classroom_td_sw_3": (0.26, 0.67),
    "classroom_td_sw_4": (0.26, 0.77),
    "courtyard_amphi": (0.17, 0.85),
    "classroom_amphi_sw_1": (0.08, 0.94),
    "classroom_amphi_sw_2": (0.17, 0.94),
    "classroom_amphi_sw_3": (0.26, 0.94),
    # South-East Classrooms & Amphi wing
    "classroom_td_se_1": (0.74, 0.67),
    "classroom_td_se_2": (0.74, 0.77),
    "corridor_2_classroom_east": (0.83, 0.72),
    "classroom_td_se_3": (0.92, 0.67),
    "classroom_td_se_4": (0.92, 0.77),
    "courtyard_amphi_2": (0.83, 0.85),
    "classroom_amphi_se_1": (0.77, 0.94),
    "classroom_amphi_se_2": (0.89, 0.94),
}

_SHORT_LABELS: dict[str, str] = {
    "back_corridor_building": "Back Corridor",
    "entrance_hall": "Entrance Hall",
    "admin_office": "Admin Office",
    "corridor_1_entrance": "North Corr.",
    "corridor_2_classroom_west": "SW Corr.",
    "corridor_2_classroom_east": "SE Corr.",
    "corridor_3_computer_lab_west": "NW Lab Corr.",
    "corridor_3_computer_lab_east": "NE Lab Corr.",
    "courtyard_amphi": "SW Courtyard",
    "courtyard_amphi_2": "SE Courtyard",
    "room1_gym": "Gym",
    "room2_office": "Office",
    "room3_print": "Print Room",
    "room4_club": "Club Room",
    "room5_meeting": "Meeting",
    "room6_storage": "Storage",
    "cafeteria": "Cafeteria",
    "classroom_computer_lab_nw_1": "Lab NW 1",
    "classroom_computer_lab_nw_2": "Lab NW 2",
    "classroom_computer_lab_nw_3": "Lab NW 3",
    "classroom_computer_lab_nw_4": "Lab NW 4",
    "classroom_computer_lab_ne_1": "Lab NE 1",
    "classroom_computer_lab_ne_2": "Lab NE 2",
    "classroom_computer_lab_ne_3": "Lab NE 3",
    "classroom_computer_lab_ne_4": "Lab NE 4",
    "classroom_td_sw_1": "TD SW 1",
    "classroom_td_sw_2": "TD SW 2",
    "classroom_td_sw_3": "TD SW 3",
    "classroom_td_sw_4": "TD SW 4",
    "classroom_td_se_1": "TD SE 1",
    "classroom_td_se_2": "TD SE 2",
    "classroom_td_se_3": "TD SE 3",
    "classroom_td_se_4": "TD SE 4",
    "classroom_amphi_sw_1": "Amphi SW 1",
    "classroom_amphi_sw_2": "Amphi SW 2",
    "classroom_amphi_sw_3": "Amphi SW 3",
    "classroom_amphi_se_1": "Amphi SE 1",
    "classroom_amphi_se_2": "Amphi SE 2",
}


class CampusMapOverlay:
    """Schematic interactive campus map overlay for navigation and ghost teleport."""

    def __init__(
        self,
        screen_width: int,
        screen_height: int,
        world_map: WorldMap | None = None,
    ) -> None:
        self.width = screen_width
        self.height = screen_height
        self.world_map = (
            world_map if world_map is not None else WorldMap(DEFAULT_ZONES_DIR)
        )
        self.is_open = False

        self.font = pygame.font.SysFont("arial", 11, bold=True)
        self.title_font = pygame.font.SysFont("arial", 18, bold=True)
        self.badge_font = pygame.font.SysFont("arial", 13, bold=True)

        self.panel_rect = pygame.Rect(
            42, 42, screen_width - 84, screen_height - 84
        )
        self._node_rects: dict[str, pygame.Rect] = {}
        self._edges: list[tuple[str, str]] = []
        self._build_layout()

    def _build_layout(self) -> None:
        inner_x = self.panel_rect.x + 24
        inner_y = self.panel_rect.y + 52
        inner_w = self.panel_rect.width - 48
        inner_h = self.panel_rect.height - 74

        unknown_idx = 0
        for zone_id in sorted(self.world_map.zones.keys()):
            if zone_id in _ZONE_POSITIONS:
                nx, ny = _ZONE_POSITIONS[zone_id]
            else:
                nx = 0.1 + (unknown_idx % 6) * 0.15
                ny = 0.48 + (unknown_idx // 6) * 0.08
                unknown_idx += 1

            cx = inner_x + int(nx * inner_w)
            cy = inner_y + int(ny * inner_h)
            if zone_id == "back_corridor_building":
                bw, bh = 360, 30
            elif zone_id == "entrance_hall":
                bw, bh = 112, 34
            else:
                bw, bh = 74, 26
            self._node_rects[zone_id] = pygame.Rect(
                cx - bw // 2, cy - bh // 2, bw, bh
            )

        seen: set[tuple[str, str]] = set()
        for zid, zone in self.world_map.zones.items():
            for portal in zone.portals:
                tz = portal.target_zone
                if tz not in self._node_rects:
                    continue
                edge = (zid, tz) if zid < tz else (tz, zid)
                if edge not in seen:
                    seen.add(edge)
                    self._edges.append(edge)

    def handle_click(self, pos: tuple[int, int], is_ghost: bool) -> str | None:
        """Return the clicked ``zone_id`` if ghost teleport is allowed."""
        if not self.is_open or not is_ghost:
            return None
        for zone_id, rect in self._node_rects.items():
            if rect.collidepoint(pos):
                return zone_id
        return None

    def draw_corner_badge(self, screen: pygame.Surface, current_zone: str) -> None:
        """Draw a compact corner HUD badge with current zone and ``[TAB] Map``."""
        label = _SHORT_LABELS.get(current_zone, current_zone)
        text = self.badge_font.render(f"{label}  |  [TAB] Map", True, (235, 242, 255))
        badge = pygame.Rect(20, 102, text.get_width() + 20, 26)
        surf = pygame.Surface(badge.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (20, 24, 36, 200), surf.get_rect(), border_radius=6)
        pygame.draw.rect(surf, (95, 165, 255, 220), surf.get_rect(), 1, border_radius=6)
        screen.blit(surf, badge.topleft)
        screen.blit(text, (badge.x + 10, badge.y + 5))

    def draw(
        self,
        screen: pygame.Surface,
        current_zone: str,
        tasks: Iterable[dict] | None = None,
        is_ghost: bool = False,
    ) -> None:
        """Draw the centered semi-transparent schematic campus map."""
        if not self.is_open:
            return

        backdrop = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        backdrop.fill((8, 10, 18, 175))
        screen.blit(backdrop, (0, 0))

        panel = pygame.Surface(self.panel_rect.size, pygame.SRCALPHA)
        pygame.draw.rect(panel, (22, 28, 42, 240), panel.get_rect(), border_radius=14)
        pygame.draw.rect(panel, (95, 150, 230, 230), panel.get_rect(), 2, border_radius=14)
        screen.blit(panel, self.panel_rect.topleft)

        zone_label = _SHORT_LABELS.get(current_zone, current_zone)
        header = f"CAMPUS MAP — {zone_label}"
        if is_ghost:
            header += "   [Ghost: click a zone to teleport]"
        header_surf = self.title_font.render(header, True, (245, 225, 120))
        screen.blit(header_surf, (self.panel_rect.x + 20, self.panel_rect.y + 14))

        close_hint = self.badge_font.render("[TAB] Close", True, (180, 198, 225))
        screen.blit(
            close_hint,
            (self.panel_rect.right - close_hint.get_width() - 20, self.panel_rect.y + 18),
        )

        # Draw portal connections
        for a, b in self._edges:
            ra = self._node_rects[a]
            rb = self._node_rects[b]
            pygame.draw.line(screen, (95, 118, 155), ra.center, rb.center, 2)

        # Zones with incomplete tasks
        task_zones: set[str] = set()
        if tasks:
            for t in tasks:
                if isinstance(t, dict) and not t.get("completed", False):
                    tz = t.get("zone_id")
                    if tz:
                        task_zones.add(tz)

        mouse_pos = pygame.mouse.get_pos()

        # Draw zone cards
        for zone_id, rect in self._node_rects.items():
            is_current = zone_id == current_zone
            is_hovered = is_ghost and rect.collidepoint(mouse_pos)
            if is_current:
                fill = (42, 130, 210)
                border = (140, 225, 255)
            elif is_hovered:
                fill = (105, 65, 160)
                border = (225, 175, 255)
            else:
                fill = (42, 50, 70)
                border = (95, 112, 145)

            pygame.draw.rect(screen, fill, rect, border_radius=6)
            pygame.draw.rect(screen, border, rect, 2 if (is_current or is_hovered) else 1, border_radius=6)

            short = _SHORT_LABELS.get(zone_id, zone_id.replace("_", " ")[:12])
            lbl = self.font.render(short, True, (245, 248, 255))
            screen.blit(
                lbl,
                (rect.centerx - lbl.get_width() // 2, rect.centery - lbl.get_height() // 2),
            )

            if zone_id in task_zones:
                pygame.draw.circle(screen, (255, 220, 60), (rect.right - 5, rect.top + 5), 5)
                pygame.draw.circle(screen, (40, 30, 0), (rect.right - 5, rect.top + 5), 5, 1)
