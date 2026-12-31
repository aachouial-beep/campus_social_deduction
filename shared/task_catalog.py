"""Canonical catalog of Campus Fest tasks (T1-T28) and sabotages (S1-S4).

Shared between server and client with zero pygame or networking dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class TaskDefinition:
    task_id: str
    zone_id: str
    x: float
    y: float
    duration_sec: int
    title: str
    minigame: str
    family: str  # drag_drop | timing | dial_sliders | wiring | trace_aim | memory_logic


@dataclass(frozen=True, slots=True)
class SabotageDefinition:
    sabotage_id: str
    kind: str
    title: str
    timer_sec: float
    repair_locations: tuple[tuple[str, float, float], ...]
    location_label: str


TASK_CATALOG: Final[dict[str, TaskDefinition]] = {
    "T1": TaskDefinition("T1", "corridor_1_entrance", 575, 195, 10, "Affiches", "poster_frames", "drag_drop"),
    "T2": TaskDefinition("T2", "corridor_1_entrance", 342, 290, 12, "Distributeur", "sort_cans", "drag_drop"),
    "T3": TaskDefinition("T3", "entrance_hall", 722, 630, 20, "Accueil invités", "guest_checkin", "memory_logic"),
    "T4": TaskDefinition("T4", "entrance_hall", 722, 295, 15, "Bannière", "banner_needles", "timing"),
    "T5": TaskDefinition("T5", "cafeteria", 180, 290, 20, "Sandwichs", "sandwich_stack", "drag_drop"),
    "T6": TaskDefinition("T6", "cafeteria", 440, 290, 15, "Assiettes", "plate_stack", "timing"),
    "T7": TaskDefinition("T7", "cafeteria", 687, 290, 10, "Monnaie eau", "coin_match", "memory_logic"),
    "T8": TaskDefinition("T8", "cafeteria", 565, 500, 20, "Disposition tables", "table_memory", "memory_logic"),
    "T9": TaskDefinition("T9", "admin_office", 480, 465, 12, "Tampon permis", "stamp_permit", "timing"),
    "T10": TaskDefinition("T10", "admin_office", 225, 200, 15, "Dossier club", "find_club_book", "memory_logic"),
    "T11": TaskDefinition("T11", "room1_gym", 750, 912, 15, "Maillots équipes", "sort_jerseys", "drag_drop"),
    "T12": TaskDefinition("T12", "room1_gym", 170, 825, 20, "Ballons", "shoot_balls", "trace_aim"),
    "T13": TaskDefinition("T13", "room1_gym", 216, 410, 10, "Échauffement", "warmup_meter", "memory_logic"),
    "T14": TaskDefinition("T14", "room2_office", 685, 265, 15, "Tri dossiers", "sort_files", "drag_drop"),
    "T15": TaskDefinition("T15", "room2_office", 904, 275, 15, "Coffre budget", "safe_dial", "dial_sliders"),
    "T16": TaskDefinition("T16", "room3_print", 350, 365, 20, "Couleurs affiches", "color_sliders", "dial_sliders"),
    "T17": TaskDefinition("T17", "room3_print", 420, 320, 12, "Ordre pages", "order_pages", "drag_drop"),
    "T18": TaskDefinition("T18", "room3_print", 220, 650, 15, "Découpe tickets", "trace_cut", "trace_aim"),
    "T19": TaskDefinition("T19", "room4_club", 247, 470, 10, "Calibrage drone", "drone_calibrate", "trace_aim"),
    "T20": TaskDefinition("T20", "room4_club", 705, 470, 10, "Câblage lumières", "wiring", "wiring"),
    "T21": TaskDefinition("T21", "room4_club", 705, 820, 20, "Impression trophée", "print_trophy", "timing"),
    "T22": TaskDefinition("T22", "room5_meeting", 720, 240, 15, "Diapos ouverture", "order_slides", "drag_drop"),
    "T23": TaskDefinition("T23", "room5_meeting", 722, 730, 15, "Planning", "schedule_slots", "drag_drop"),
    "T24": TaskDefinition("T24", "room6_storage", 480, 860, 15, "Boîte déco", "search_boxes", "memory_logic"),
    "T25": TaskDefinition("T25", "room6_storage", 144, 470, 12, "Inventaire chaises", "count_chairs", "memory_logic"),
    "T26": TaskDefinition("T26", "back_corridor_building", 1290, 300, 15, "Guirlandes", "string_lights", "memory_logic"),
    "T27": TaskDefinition("T27", "back_corridor_building", 720, 600, 15, "Arrosage jardin", "water_plants", "timing"),
    "T28": TaskDefinition("T28", "back_corridor_building", 2900, 820, 20, "Nettoyage cour", "sort_trash", "drag_drop"),
}

SABOTAGE_CATALOG: Final[dict[str, SabotageDefinition]] = {
    "blackout": SabotageDefinition(
        sabotage_id="S1",
        kind="blackout",
        title="COUPURE ÉLECTRIQUE",
        timer_sec=60.0,
        repair_locations=(("room6_storage", 195.0, 730.0),),
        location_label="Storage (195, 730)",
    ),
    "toxic_gas": SabotageDefinition(
        sabotage_id="S2",
        kind="toxic_gas",
        title="GAZ TOXIQUE",
        timer_sec=45.0,
        repair_locations=(
            ("cafeteria", 1100.0, 200.0),
            ("room1_gym", 200.0, 500.0),
        ),
        location_label="Cafeteria & Gym",
    ),
    "comms_down": SabotageDefinition(
        sabotage_id="S3",
        kind="comms_down",
        title="COMMS COUPÉES",
        timer_sec=60.0,
        repair_locations=(("room2_office", 1200.0, 250.0),),
        location_label="Office (1200, 250)",
    ),
    "fire_print_room": SabotageDefinition(
        sabotage_id="S4",
        kind="fire_print_room",
        title="INCENDIE IMPRIMERIE",
        timer_sec=60.0,
        repair_locations=(
            ("room6_storage", 195.0, 790.0),
            ("room3_print", 489.0, 178.0),
        ),
        location_label="Storage → Print Room",
    ),
}

SABOTAGE_ID_TO_KIND: Final[dict[str, str]] = {
    defn.sabotage_id: kind for kind, defn in SABOTAGE_CATALOG.items()
}

SABOTAGE_REPAIR_POINTS: Final[dict[str, list[dict[str, float | str]]]] = {
    "blackout": [
        {"zone": "room6_storage", "x": 195.0, "y": 730.0, "label": "Disjoncteurs"},
    ],
    "toxic_gas": [
        {"zone": "cafeteria", "x": 1100.0, "y": 200.0, "label": "Ventilation Cafétéria"},
        {"zone": "room1_gym", "x": 200.0, "y": 500.0, "label": "Ventilation Gymnase"},
    ],
    "comms_down": [
        {"zone": "room2_office", "x": 1200.0, "y": 250.0, "label": "Routeur Comms"},
    ],
    "fire_print_room": [
        {"zone": "room3_print", "x": 489.0, "y": 178.0, "label": "Éteindre le feu"},
    ],
}

S4_EXTINGUISHER_POINT: Final[dict[str, float | str]] = {
    "zone": "room6_storage",
    "x": 195.0,
    "y": 790.0,
    "label": "Extincteur",
}


def get_sabotage_repair_points(
    kind_or_id: str,
    *,
    has_extinguisher: bool = False,
) -> list[dict[str, float | str]]:
    """Return the exact fixed repair point list for a sabotage (zero randomness)."""
    kind = SABOTAGE_ID_TO_KIND.get(kind_or_id, kind_or_id)
    if kind == "fire_print_room" and not has_extinguisher:
        return [dict(S4_EXTINGUISHER_POINT)]
    pts = SABOTAGE_REPAIR_POINTS.get(kind, [])
    return [dict(pt) for pt in pts]

