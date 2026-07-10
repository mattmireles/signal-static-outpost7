"""Level geometry and fog."""

from __future__ import annotations

import math
import random
from typing import Literal

from ursina import Cylinder, Entity, Sky, Vec3, color, scene
from ursina.shaders.lit_with_shadows_shader import lit_with_shadows_shader

from outpost.constants import HUD_TEXT, PALETTE
from outpost.entities import ShootableTarget
from outpost.narrative import StoryNarrator
from outpost.ui import game_text


def configure_lit_world() -> None:
    """Lit materials required for real darkness; call before building the level."""
    Entity.default_shader = lit_with_shadows_shader


def ensure_base_sky() -> None:
    """Reuse Sky.instances[0] when present so AtmosphereController always drives the same dome."""
    night = color.rgba(0.009, 0.011, 0.028, 1)
    if Sky.instances:
        sk = Sky.instances[0]
        sk.texture = ""
        sk.color = night
    else:
        Sky(color=night, texture="")


def add_stairs() -> None:
    """Straight flight + landing; stone tones, colliders on treads only."""
    stair_x0 = 9.0
    stair_z = -7.0
    n_steps = 14
    run = 0.38
    rise = 0.15
    width = 2.8
    stone = color.rgb32(168, 162, 156)
    stone_dark = color.rgb32(130, 124, 118)

    for i in range(n_steps):
        cx = stair_x0 + (i + 0.5) * run
        cy = (i + 0.5) * rise
        Entity(
            model="cube",
            color=stone if i % 2 == 0 else stone_dark,
            texture="white_cube",
            texture_scale=(1.2, 0.5),
            scale=(run, rise, width),
            position=(cx, cy, stair_z),
            collider="box",
        )

    top_y = n_steps * rise
    deck_len = 2.8
    deck_h = 0.14
    deck_cx = stair_x0 + n_steps * run + deck_len / 2
    Entity(
        model="cube",
        color=color.rgb32(150, 144, 138),
        texture="white_cube",
        texture_scale=(3, 2),
        scale=(deck_len, deck_h, width + 0.35),
        position=(deck_cx, top_y + deck_h / 2, stair_z),
        collider="box",
    )

    rail_h = top_y + 0.55
    rail_x = deck_cx
    for rz in (stair_z - width / 2 - 0.06, stair_z + width / 2 + 0.06):
        Entity(
            model="cube",
            color=color.rgb32(92, 86, 82),
            scale=(0.07, rail_h * 0.5, 0.07),
            position=(rail_x, rail_h * 0.25, rz),
        )


def _build_vault_interior(*, prop_multiplier: float) -> None:
    """Enclosed relay vault — separate from the open yard; tighter, industrial."""
    floor_w, floor_d = 38.0, 22.0
    wall_h = 4.6
    t = 0.55
    stone_dark = color.rgb32(82, 78, 74)
    trim = color.rgb32(64, 60, 58)

    Entity(
        model="cube",
        color=color.rgba(0.06, 0.058, 0.055, 1),
        texture="",
        scale=(floor_w, 1, floor_d),
        position=(0, -0.5, 0),
        collider="box",
    )

    def wall(*, cx: float, cz: float, sx: float, sz: float) -> None:
        Entity(
            model="cube",
            color=stone_dark,
            texture="white_cube",
            texture_scale=(2.2, 1.4),
            scale=(sx, wall_h, sz),
            position=(cx, wall_h / 2, cz),
            collider="box",
        )

    hw, hd = floor_w / 2, floor_d / 2
    wall(cx=0, cz=hd + t / 2, sx=floor_w + t * 2, sz=t)
    wall(cx=0, cz=-hd - t / 2, sx=floor_w + t * 2, sz=t)
    wall(cx=-hw - t / 2, cz=0, sx=t, sz=floor_d)
    wall(cx=hw + t / 2, cz=0, sx=t, sz=floor_d)

    relay_x = 0.0
    relay_z = hd - 2.8
    cumulative = 0.0
    for lvl in range(4):
        h = 0.72
        s = 2.6 - lvl * 0.45
        cumulative += h
        Entity(
            model="cube",
            color=PALETTE[(lvl + 1) % len(PALETTE)],
            scale=(s, h, s),
            position=(relay_x, cumulative - h / 2, relay_z),
            collider="box",
        )
    coil = Entity(
        model=Cylinder(height=1.1, radius=1.15, start=0),
        position=(relay_x, cumulative + 0.55, relay_z),
        color=color.rgb32(90, 110, 140),
        collider="box",
    )
    Entity(
        parent=coil,
        model="sphere",
        color=color.rgb32(255, 210, 120),
        scale=(0.35, 0.35, 0.35),
        position=(0, 0.35, 0),
    )

    rng = random.Random(19)
    n_crates = max(8, int(22 * prop_multiplier))
    for _ in range(n_crates):
        sx = rng.uniform(0.5, 1.15)
        sy = rng.uniform(0.45, sx * 1.2)
        sz = sx * rng.uniform(0.85, 1.05)
        x = rng.uniform(-hw + 2.5, hw - 2.5)
        z = rng.uniform(-hd + 2.0, hd - 6.5)
        if abs(x) < 3.2 and z > hd - 9.0:
            continue
        Entity(
            model="cube",
            color=rng.choice(PALETTE),
            scale=(sx, sy, sz),
            position=(x, sy / 2, z),
            collider="box",
        )

    for i in range(6):
        bx = -hw + 3.0 + i * 2.85
        Entity(
            model="cube",
            color=trim,
            scale=(0.22, 2.4, 0.22),
            position=(bx, 1.2, -hd + 1.1),
        )

    n_orbs = max(3, int(8 * prop_multiplier))
    for _ in range(n_orbs):
        Entity(
            model="sphere",
            color=color.hsv(rng.random(), 0.35, 0.75),
            scale=rng.uniform(0.22, 0.48),
            position=(
                rng.uniform(-hw + 2, hw - 2),
                rng.uniform(1.0, 3.2),
                rng.uniform(-hd + 2, hd - 4),
            ),
        )


LayoutName = Literal["yard", "vault"]


def build_scene(
    plate_radius: float,
    *,
    prop_multiplier: float = 1.0,
    layout: LayoutName = "yard",
) -> None:
    configure_lit_world()
    random.seed(7)

    ensure_base_sky()

    if layout == "vault":
        _build_vault_interior(prop_multiplier=prop_multiplier)
        return

    Entity(
        model="cube",
        color=color.rgba(0.05, 0.052, 0.06, 1),
        texture="",
        scale=(plate_radius * 2, 1, plate_radius * 2),
        position=(0, -0.5, 0),
        collider="box",
    )

    Entity(
        model="cube",
        color=color.yellow,
        scale=(2.5, 2.5, 2.5),
        position=(4, 1.25, 6),
        collider="box",
    )

    add_stairs()

    edge = plate_radius - 1.25
    corners = ((edge, edge), (-edge, edge), (edge, -edge), (-edge, -edge))
    for i, (x, z) in enumerate(corners):
        Entity(
            model=Cylinder(height=4.25, radius=0.42, start=0),
            position=(x, 2.125, z),
            color=PALETTE[i % len(PALETTE)],
            collider="box",
        )

    n_crates = max(12, int(48 * prop_multiplier))
    for _ in range(n_crates):
        sx = random.uniform(0.65, 1.45)
        sy = random.uniform(0.55, sx * 1.35)
        sz = sx * random.uniform(0.85, 1.05)
        x = random.uniform(-plate_radius + 3.5, plate_radius - 3.5)
        z = random.uniform(-plate_radius + 3.5, plate_radius - 3.5)
        if abs(x) < 6 and abs(z) < 6:
            continue
        if 7.0 < x < 18.5 and -9.2 < z < -4.8:
            continue
        Entity(
            model="cube",
            color=random.choice(PALETTE),
            scale=(sx, sy, sz),
            position=(x, sy / 2, z),
            collider="box",
        )

    cumulative = 0.0
    for lvl in range(5):
        h = 0.85
        s = 4.2 - lvl * 0.7
        cumulative += h
        Entity(
            model="cube",
            color=PALETTE[lvl % len(PALETTE)],
            scale=(s, h, s),
            position=(0, cumulative - h / 2, 0),
            collider="box",
        )

    n_orbs = max(4, int(14 * prop_multiplier))
    for _ in range(n_orbs):
        Entity(
            model="sphere",
            color=color.hsv(random.random(), 0.45, 0.95),
            scale=random.uniform(0.35, 0.85),
            position=(
                random.uniform(-plate_radius + 2, plate_radius - 2),
                random.uniform(1.2, 4.0),
                random.uniform(-plate_radius + 2, plate_radius - 2),
            ),
        )

    n_posts = max(4, int(10 * prop_multiplier))
    for i in range(n_posts):
        r = plate_radius * 0.55
        x = random.uniform(-r, r)
        z = random.uniform(-r, r)
        if abs(x) < 5 and abs(z) < 5:
            continue
        h = random.uniform(2.0, 4.2)
        Entity(
            model="cube",
            color=PALETTE[(i + 2) % len(PALETTE)],
            scale=(0.35, h, 0.35),
            position=(x, h / 2, z),
            collider="box",
        )

    for i in range(16):
        ang = math.radians((i / 16) * 360)
        rad = 10.0
        x = rad * math.cos(ang)
        z = rad * math.sin(ang)
        Entity(
            model="cube",
            color=PALETTE[i % len(PALETTE)],
            scale=(0.9, 0.35, 0.9),
            position=(x, 0.2, z),
            collider="box",
        )


def sync_scene_fog_for_lit() -> None:
    """Push fog into shader inputs after entities exist (scene setter only updates current list)."""
    scene.fog_color = color.rgba(0.014, 0.016, 0.026, 1.0)
    scene.fog_density = (1, 11)


def spawn_practice_targets(narrator: StoryNarrator, plate_radius: float) -> None:
    rng = random.Random(7)
    n = 14
    narrator.set_practice_quota(n)
    for i in range(n):
        ang = (i / n) * math.tau
        r = plate_radius * 0.36 + (i % 4) * 0.55
        x, z = r * math.cos(ang), r * math.sin(ang)
        y = 0.45 + (i % 5) * 0.09
        ShootableTarget(
            narrator,
            hp=3,
            position=Vec3(x, y, z),
            scale=(0.48 + (i % 4) * 0.05, 0.5, 0.48),
            color=rng.choice(PALETTE),
            texture="white_cube",
            texture_scale=(1.1, 1.1),
        )


def hud_controls_line() -> None:
    game_text(
        text="WASD · Space · shoot · Q day/night · I invincible · Mouse · Esc unlock",
        position=(-0.88, 0.47),
        scale=1.0,
        color=HUD_TEXT,
        wordwrap=44,
    )
