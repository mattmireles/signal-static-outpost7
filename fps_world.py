"""
First-person walkaround on a baseplate with props, hostile drones, and a short text story.

Uses a small custom walker instead of FirstPersonController: the stock prefab
raycasts on spawn and can snap `y` to the ground hit in a way that fights
`origin_y`, leaving the camera clipped inside the baseplate (black frame).

Rendering: `lit_with_shadows_shader`. **Q** toggles **night** (only the camera lantern, thick fog,
short clip) vs **day** (sky texture, sun + soft ambient, light haze, long clip). Shadow maps stay off.
On macOS, try `FPS_GL_VERSION=41` or `33` if shaders fail. Scene node fog is cleared.
"""

from __future__ import annotations

import array
import math
import os
import platform
import random
import wave
from pathlib import Path

from fps_network import DEFAULT_PORT, PROTOCOL_VERSION, LanClient, LanHost, guess_lan_ip

from ursina import (
    Audio,
    Button,
    Cylinder,
    Entity,
    InputField,
    Sky,
    Text,
    Ursina,
    Vec2,
    Vec3,
    camera,
    clamp,
    color,
    destroy,
    held_keys,
    mouse,
    raycast,
    scene,
    time,
    window,
)
from ursina.lights import AmbientLight, DirectionalLight
from ursina.shaders.lit_with_shadows_shader import lit_with_shadows_shader
from ursina.shaders.unlit_shader import unlit_shader

WHITE_NOISE_WAV = Path(__file__).resolve().parent / "fps_white_noise_loop_soft.wav"


PALETTE = (
    color.hex("e74c3c"),
    color.hex("3498db"),
    color.hex("2ecc71"),
    color.hex("f39c12"),
    color.hex("9b59b6"),
    color.hex("1abc9c"),
)

# Baseplate / mega blocks use scale.x this high; raycasts usually hit them first, so shots must pass through.
_SHOOT_SKIP_MIN_SCALE_X = 34.0

# HUD readable on a near-black frame.
HUD_TEXT = color.rgb(208, 198, 182)
HUD_MUTED = color.rgb(168, 158, 145)
HUD_ACCENT = color.rgb(255, 210, 155)
HUD_ALERT = color.rgb(255, 130, 110)

STORY_FLAVOR = """Signal Static — Outpost 7

You surfaced behind the perimeter blind. The ziggurat relay is
singing on a band no manual ever named. Five yard drones still
run the old maintenance loop — except the safeties are gone."""


def _entity_with_take_damage(ent: Entity | None, max_depth: int = 12):
    """Raycasts often hit a child mesh; walk parents to find damageable entity."""
    e = ent
    for _ in range(max_depth):
        if e is None:
            return None
        td = getattr(e, "take_damage", None)
        if callable(td):
            return e
        e = getattr(e, "parent", None)
    return None


def _ensure_white_noise_wav(
    path: Path = WHITE_NOISE_WAV,
    duration: float = 4.0,
    sample_rate: int = 44100,
) -> Path:
    if path.exists() and path.stat().st_size > 2048:
        return path
    n = int(sample_rate * duration)
    rng = random.Random(42)
    # Softer bed: low amplitude + triangular-ish samples + light one-pole low-pass.
    amp = 3200
    prev_f = 0.0
    alpha = 0.22
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        chunk = 4096
        written = 0
        while written < n:
            take = min(chunk, n - written)
            out: list[int] = []
            for _ in range(take):
                raw = (rng.randint(-amp, amp) + rng.randint(-amp, amp)) // 2
                prev_f = alpha * raw + (1.0 - alpha) * prev_f
                s = int(max(-30000, min(30000, prev_f)))
                out.append(s)
            buf = array.array("h", out)
            wf.writeframes(buf.tobytes())
            written += take
    return path


class SmoothRandomNoiseBed(Entity):
    """Loops white noise and drifts volume smoothly between min_vol and max_vol."""

    def __init__(
        self,
        wav_path: Path,
        min_vol: float = 0.1,
        max_vol: float = 0.25,
        smoothing: float = 1.35,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.min_vol = min_vol
        self.max_vol = max_vol
        self.smoothing = smoothing
        self._level = (min_vol + max_vol) * 0.5
        self._target = self._level
        self._hold = random.uniform(1.2, 3.0)

        self.sound = Audio(
            wav_path,
            volume=self._level,
            loop=True,
            autoplay=True,
            group="ambient",
        )

    def update(self) -> None:
        if not self.sound or not self.sound.clip:
            return
        self._hold -= time.dt
        if self._hold <= 0:
            self._target = random.uniform(self.min_vol, self.max_vol)
            self._hold = random.uniform(2.2, 5.5)
        k = min(1.0, self.smoothing * time.dt)
        self._level += (self._target - self._level) * k
        self.sound.volume = clamp(self._level, self.min_vol, self.max_vol)


class StoryNarrator:
    """On-screen fiction, objectives, and end state (not an Entity — avoids extra scene nodes)."""

    def __init__(self, walker: "SimpleWalker") -> None:
        self.walker = walker
        self.enemies_total = 0
        self.enemies_killed = 0
        self.phase = "play"
        self.mode = "story"
        self.practice_total = 0
        self.practice_destroyed = 0
        self.mp_client = False

        self.story_blurb = Text(
            parent=camera.ui,
            text=STORY_FLAVOR,
            position=(-0.88, 0.36),
            scale=0.85,
            color=HUD_MUTED,
            shader=unlit_shader,
        )
        self.objective = Text(
            parent=camera.ui,
            text="",
            position=(-0.88, -0.32),
            scale=1.05,
            color=HUD_ACCENT,
            shader=unlit_shader,
        )
        self.hp_label = Text(
            parent=camera.ui,
            text="",
            position=(0.62, -0.42),
            scale=1.0,
            color=HUD_TEXT,
            shader=unlit_shader,
        )
        self.end_banner = Text(
            parent=camera.ui,
            text="",
            position=(0, 0.06),
            scale=1.35,
            color=HUD_TEXT,
            shader=unlit_shader,
            visible=False,
        )

    def set_enemy_quota(self, n: int) -> None:
        self.enemies_total = n
        self._refresh_objective()

    def set_practice_quota(self, n: int) -> None:
        self.mode = "practice"
        self.practice_total = n
        self.practice_destroyed = 0
        self.enemies_total = 0
        self.story_blurb.text = (
            "Practice range — same yard, no drones.\n"
            "Shoot every glowing crate. Q still toggles day/night."
        )
        self.story_blurb.color = HUD_ACCENT
        self.objective.text = f"Shootable crates: 0 / {n}"

    def on_practice_target_destroyed(self) -> None:
        if self.mode != "practice":
            return
        self.practice_destroyed += 1
        self.objective.text = f"Shootable crates: {self.practice_destroyed} / {self.practice_total}"
        if self.practice_destroyed >= self.practice_total:
            self.phase = "won"
            self.end_banner.text = "Range cleared.\nRestart the game to open the menu again."
            self.end_banner.visible = True
            self.end_banner.color = HUD_TEXT
            mouse.locked = False

    def sync_multiplayer_client(self, kills: int, total: int, phase: str) -> None:
        if not self.mp_client:
            return
        self.enemies_killed = kills
        self.enemies_total = max(1, total)
        self.phase = phase
        self.objective.text = f"Drones (host sim): {kills} / {total}"
        if phase == "play":
            self.refresh_hp()
        if phase == "won":
            self.end_banner.text = "Host: relay quiet — you both made it.\nRestart to return to menu."
            self.end_banner.visible = True
            self.end_banner.color = HUD_TEXT
            mouse.locked = False
        elif phase == "lost":
            self.end_banner.text = "Host player fell. Session over.\nRestart to return to menu."
            self.end_banner.visible = True
            self.end_banner.color = HUD_ALERT
            mouse.locked = False

    def on_enemy_destroyed(self) -> None:
        if self.phase != "play":
            return
        self.enemies_killed += 1
        self._refresh_objective()
        if self.enemies_killed >= self.enemies_total:
            self._win()

    def _refresh_objective(self) -> None:
        self.objective.text = (
            f"Eliminate maintenance drones: {self.enemies_killed} / {self.enemies_total}"
        )

    def refresh_hp(self) -> None:
        w = self.walker
        self.hp_label.text = f"Vitals {max(0, int(w.hp))} / {int(w.hp_max)}"
        if w.hp < 28:
            self.hp_label.color = HUD_ALERT
        elif w.hp < 55:
            self.hp_label.color = HUD_ACCENT
        else:
            self.hp_label.color = HUD_TEXT

    def _win(self) -> None:
        self.phase = "won"
        self.end_banner.text = (
            "Relay quiet. The borrowed frequency lets go.\nWhatever was listening has no choir now — only you."
        )
        self.end_banner.visible = True
        self.end_banner.color = HUD_TEXT

    def on_player_death(self) -> None:
        if self.phase != "play":
            return
        self.phase = "lost"
        # Clear header so it reads as intentional game over, not a hung app.
        self.end_banner.text = (
            "GAME OVER — vitals zero\n\n"
            "The yard drones burned you down. The line about static is the ending,\n"
            "not a crash: you can close the window or run the game again to retry."
        )
        self.end_banner.visible = True
        self.end_banner.color = HUD_ALERT


class ShootableTarget(Entity):
    """Destructible crate for practice mode."""

    def __init__(self, narrator: "StoryNarrator", hp: int = 3, **kwargs) -> None:
        if "model" not in kwargs:
            kwargs["model"] = "cube"
        if "texture" not in kwargs:
            kwargs["texture"] = "white_cube"
        kwargs.setdefault("collider", "box")
        super().__init__(**kwargs)
        self.narrator = narrator
        self.hp = hp
        self.is_shootable_target = True

    def take_damage(self, amount: float | int = 1) -> None:
        self.hp -= int(amount)
        self.blink(color.rgb(255, 255, 240), duration=0.08)
        if self.hp <= 0:
            self.narrator.on_practice_target_destroyed()
            destroy(self, delay=0.02)


class NetDroneReplica(Entity):
    """Client-side drone pose; real AI and HP live on the host."""

    def __init__(self, index: int, bridge: "LanGameBridge | None" = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.drone_index = index
        self.bridge = bridge
        self.is_drone = True
        self.model = "cube"
        self.color = color.rgb(255, 72, 58)
        self.scale = (0.62, 1.28, 0.52)
        self.collider = "box"
        Entity(
            parent=self,
            model="sphere",
            color=color.rgb(255, 200, 80),
            scale=(0.38, 0.26, 0.38),
            position=Vec3(0, 0.42, 0.28),
        )

    def take_damage(self, amount: float | int = 1) -> None:
        if self.bridge is not None:
            self.bridge.send_drone_hit(self.drone_index, int(amount))
        self.blink(color.rgb(255, 220, 200), duration=0.07)


class PlayerBuddy(Entity):
    """Remote human player — visible and damageable; relays hits over LAN."""

    def __init__(self, relay_damage, **kwargs) -> None:
        pos = kwargs.pop("position", Vec3(0, 0, 0))
        super().__init__(
            model="cube",
            color=color.rgb(120, 200, 255),
            scale=(0.45, 1.62, 0.45),
            position=pos,
            collider="box",
            **kwargs,
        )
        self._relay_damage = relay_damage

    def take_damage(self, amount: float | int = 1) -> None:
        self._relay_damage(float(amount))
        self.blink(color.rgb(255, 120, 120), duration=0.07)


class DroneEnemy(Entity):
    """Chases the player with horizontal collision, LOS shooting, and light separation from other drones."""

    def __init__(
        self,
        player: "SimpleWalker",
        narrator: StoryNarrator,
        *,
        prey: list | None = None,
        move_speed: float = 3.1,
        stop_distance: float = 2.0,
        attack_range: float = 14.0,
        shoot_interval: float = 2.0,
        shot_damage: float = 4.0,
        hp: int = 4,
        aggro_range: float = 55.0,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.player = player
        self.story_player = player
        self._prey = list(prey) if prey else [player]
        self.narrator = narrator
        self.move_speed = move_speed
        self.stop_distance = stop_distance
        self.attack_range = attack_range
        self.shoot_interval = shoot_interval
        self.shot_damage = shot_damage
        self.hp = hp
        self.aggro_range = aggro_range
        self._dying = False
        self.is_drone = True
        self._half_h = 1.28 * 0.5
        self._shoot_cd = random.uniform(0.4, 2.4)
        self._path_fail_t = 0.0

        self.model = "cube"
        self.color = color.rgb(255, 72, 58)
        self.scale = (0.62, 1.28, 0.52)
        self.collider = "box"

        Entity(
            parent=self,
            model="sphere",
            color=color.rgb(255, 200, 80),
            scale=(0.38, 0.26, 0.38),
            position=Vec3(0, 0.42, 0.28),
        )

    def _primary_prey(self) -> Entity:
        best: Entity | None = None
        best_d = 1e12
        p = self.world_position
        for t in self._prey:
            w = t.world_position
            dx, dz = w.x - p.x, w.z - p.z
            d = dx * dx + dz * dz
            if d < best_d:
                best_d = d
                best = t
        return best if best is not None else self.player

    def _collision_ignore(self) -> list:
        """Movement / LOS: skip self and prey."""
        ign: list = [self]
        ign.extend(self._prey)
        return ign

    def _movement_ignore(self) -> list:
        """Also ignore other drones so they don't deadlock each other's forward casts."""
        ign: list = [self]
        ign.extend(self._prey)
        for e in scene.entities:
            if e is self or not getattr(e, "is_drone", False) or getattr(e, "_dying", False):
                continue
            ign.append(e)
        return ign

    def _horizon_clear(self, delta: Vec3, y_boost: float, ign: list) -> bool:
        h = Vec3(delta.x, 0, delta.z)
        if h.length() < 1e-6:
            return True
        direction = h / h.length()
        # Cast from in front of the hull, not from the feet center — those points sit *inside*
        # this drone's box collider; Panda can still register hits and stall every frame.
        sx = float(self.scale_x) if hasattr(self, "scale_x") else float(self.scale[0])
        sz = float(self.scale_z) if hasattr(self, "scale_z") else float(self.scale[2])
        lead = direction * (max(sx, sz) * 0.5 + 0.08)
        sole = self.position + Vec3(0, -self._half_h + 0.08, 0)
        base = sole + Vec3(0, y_boost, 0) + Vec3(lead.x, 0, lead.z)
        origins = (
            base + Vec3(0, 0.12, 0),
            base + Vec3(0, 0.55, 0),
            base + Vec3(0, 2 * self._half_h - 0.08 - 0.05, 0),
        )
        length = h.length()
        dist = max(0.5, length + 0.2)
        for o in origins:
            if raycast(o, direction, dist, scene, ign).hit:
                return False
        return True

    def _headroom_for_step(self, boost: float, ign: list) -> bool:
        if boost <= 0:
            return True
        o = self.position + Vec3(0, self._half_h + 0.06 + boost, 0)
        return not raycast(o, Vec3(0, 1, 0), 0.38, scene, ign).hit

    def _try_slide_move(self, move_flat: Vec3, ign: list) -> None:
        if move_flat.length() < 1e-6:
            return
        max_step = 0.38
        step_boosts = (0.0, 0.14, 0.28, max_step)

        def try_step(delta: Vec3) -> bool:
            if abs(delta.x) < 1e-6 and abs(delta.z) < 1e-6:
                return False
            for boost in step_boosts:
                if not self._horizon_clear(delta, boost, ign):
                    continue
                if not self._headroom_for_step(boost, ign):
                    continue
                self.position += delta
                self.y += boost
                return True
            return False

        # Prefer the real travel vector; axis-only tries fail in diagonal gaps.
        moved = try_step(move_flat) or try_step(Vec3(move_flat.x, 0, 0)) or try_step(
            Vec3(0, 0, move_flat.z)
        )
        if not moved:
            self._path_fail_t += time.dt
        else:
            self._path_fail_t = 0.0

    def _separation_nudge(self) -> Vec3:
        push = Vec3(0, 0, 0)
        for e in scene.entities:
            if e is self or not getattr(e, "is_drone", False) or getattr(e, "_dying", False):
                continue
            d = self.world_position - e.world_position
            d = Vec3(d.x, 0.0, d.z)
            dist = d.length()
            if 0.08 < dist < 2.0:
                push += d.normalized() * ((2.0 - dist) / 2.0) * 0.55
        return push

    def _steer_toward(self, flat: Vec3, dist: float, ign: list) -> None:
        if dist < 0.02:
            return
        desired = flat.normalized()
        sep = self._separation_nudge()
        blended = desired + sep
        if blended.length() < 0.01:
            blended = desired
        else:
            blended = blended.normalized()

        # If hugging a wall, blend in a sideways probe so we don't stall.
        if self._path_fail_t > 0.35:
            ang = math.radians(50 if int(self._path_fail_t * 3) % 2 == 0 else -50)
            c, s = math.cos(ang), math.sin(ang)
            blended = Vec3(blended.x * c - blended.z * s, 0, blended.x * s + blended.z * c)
            if self._path_fail_t > 2.0:
                self._path_fail_t = 0.0

        move = blended * time.dt * self.move_speed
        primary = Vec3(move.x, 0, move.z)
        if not self._horizon_clear(primary, 0.0, ign):
            left = Vec3(-primary.z, 0, primary.x)
            right = Vec3(primary.z, 0, -primary.x)
            if left.length() > 1e-6 and self._horizon_clear(left.normalized() * primary.length(), 0.0, ign):
                primary = left
            elif right.length() > 1e-6 and self._horizon_clear(right.normalized() * primary.length(), 0.0, ign):
                primary = right

        self._try_slide_move(primary, ign)

    def _los_ignore(self) -> list:
        """Do not include human prey — their colliders should block LOS."""
        ign: list = [self]
        for e in scene.entities:
            if e is self or not getattr(e, "is_drone", False) or getattr(e, "_dying", False):
                continue
            ign.append(e)
        return ign

    def _has_line_of_sight(self) -> bool:
        ign = self._los_ignore()
        o = self.world_position + Vec3(0, 0.72, 0)
        prey = self._primary_prey()
        target = prey.world_position + Vec3(0, 0.85, 0)
        d = target - o
        dist = d.length()
        if dist < 0.15:
            return True
        direction = d / dist
        hit = raycast(o, direction, dist - 0.45, scene, ign)
        return not hit.hit

    def take_damage(self, amount: int = 1) -> None:
        if self._dying:
            return
        self.hp -= amount
        self.blink(color.rgb(255, 240, 220), duration=0.07)
        if self.hp <= 0:
            self._dying = True
            self.narrator.on_enemy_destroyed()
            # Never destroy synchronously from update/take_damage — it can freeze Ursina's entity loop.
            destroy(self, delay=0.03)

    def update(self) -> None:
        if self._dying or self.narrator.phase != "play" or getattr(self.story_player, "dead", False):
            return
        ign = self._movement_ignore()
        prey = self._primary_prey()
        p = prey.world_position
        flat = Vec3(p.x - self.world_position.x, 0.0, p.z - self.world_position.z)
        dist = flat.length()

        if dist <= self.aggro_range and dist > self.stop_distance:
            self._steer_toward(flat, dist, ign)
        elif dist > self.aggro_range:
            self._path_fail_t = 0.0

        if dist > 0.02:
            self.rotation_y = math.degrees(math.atan2(flat.x, flat.z))

        # Cast from mid-body like SimpleWalker so we don't snag stair risers / wall faces under the feet.
        probe = self.position + Vec3(0, -self._half_h + 0.55, 0)
        gh = raycast(probe, Vec3(0, -1, 0), 8.0, scene, ign)
        if gh.hit and gh.world_normal.y >= 0.35:
            # Center Y = ground hit + half height (+ small gap). Using minus here buried feet in the deck and broke all casts.
            target_cy = gh.world_point.y + self._half_h + 0.03
            if abs(self.y - target_cy) < 0.85:
                self.y = target_cy

        self._shoot_cd -= time.dt
        can_shoot = (
            dist <= self.attack_range
            and dist >= self.stop_distance * 0.85
            and self._has_line_of_sight()
        )
        if can_shoot and self._shoot_cd <= 0:
            self._shoot_cd = self.shoot_interval
            prey = self._primary_prey()
            td = getattr(prey, "take_damage", None)
            if callable(td):
                td(self.shot_damage)


class SimpleWalker(Entity):
    """WASD + mouse look + jump, with horizontal collision against level colliders."""

    def __init__(
        self,
        speed: float = 10,
        jump_impulse: float = 7.5,
        eye_height: float = 1.75,
        collider_height: float = 1.75,
        mouse_sensitivity: Vec2 | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.speed = speed
        self.jump_impulse = jump_impulse
        self.collider_height = collider_height
        self._collision_ignore: list = [self]
        self._vspeed = 0.0
        self._grounded = False
        self._fire_cooldown = 0.0
        self._gun: Entity | None = None
        self.mouse_sensitivity = mouse_sensitivity or Vec2(45, 45)
        self.story: StoryNarrator | None = None
        self.hp_max = 100.0
        self.hp = self.hp_max
        self.dead = False
        # Brief invulnerability so several drones cannot delete you in one burst (felt like a freeze).
        self._iframes = 0.0

        camera.parent = self
        camera.position = Vec3(0, eye_height, 0)
        camera.rotation = Vec3(0, 0, 0)
        camera.fov = 90
        camera.clip_plane_near = 0.05
        # Tight draw distance — tiny visibility bubble (raise if drones vanish too early).
        camera.clip_plane_far = 14
        mouse.locked = True

        # Sole light in the world: warm directional parented to the camera (flashlight).
        # Shadow maps stay off — per-frame shadow frustum updates made blocks shimmer/pop.
        self._lantern = DirectionalLight(
            parent=camera,
            rotation_x=0,
            rotation_y=0,
            rotation_z=0,
            shadows=False,
            color=color.rgba(0.78, 0.62, 0.44, 1),
        )

        Entity(
            parent=camera.ui,
            model="quad",
            color=color.rgb(240, 230, 210),
            scale=0.007,
            position=(0, 0),
            z=-0.01,
            shader=unlit_shader,
        )

        self._setup_gun()

    def _setup_gun(self) -> None:
        root = Entity(
            parent=camera,
            position=Vec3(0.4, -0.36, 0.58),
            rotation=Vec3(-5, 10, 2),
        )
        Entity(
            parent=root,
            model="cube",
            scale=(0.14, 0.2, 0.4),
            position=Vec3(0, 0, 0),
            color=color.rgb(40, 42, 48),
            shader=unlit_shader,
        )
        Entity(
            parent=root,
            model="cube",
            scale=(0.065, 0.07, 0.55),
            position=Vec3(0, 0.05, 0.46),
            color=color.rgb(28, 28, 34),
            shader=unlit_shader,
        )
        Entity(
            parent=root,
            model="cube",
            scale=(0.11, 0.13, 0.07),
            position=Vec3(0, -0.02, -0.22),
            color=color.rgb(52, 50, 58),
            shader=unlit_shader,
        )
        self._gun = root

    def _fire(self) -> None:
        if self._fire_cooldown > 0:
            return
        self._fire_cooldown = 0.2
        if self._gun:
            self._gun.blink(color.rgb(255, 160, 80), duration=0.06)

        origin = camera.world_position
        direction = camera.forward
        # First hit is often the huge floor; skip it (and other jumbo colliders) until we reach drones/props.
        ignore: list = [self]
        hit_info = None
        for _ in range(48):
            hit_info = raycast(
                origin,
                direction,
                distance=200,
                traverse_target=scene,
                ignore=ignore,
            )
            if not hit_info.hit:
                return
            ent = hit_info.entity
            if ent is None:
                return
            sc = getattr(ent, "scale", None)
            if sc is not None and sc.x >= _SHOOT_SKIP_MIN_SCALE_X:
                ignore.append(ent)
                continue
            break
        else:
            return

        wp = hit_info.world_point
        n = hit_info.world_normal
        if n.length() > 0.01:
            wp = wp + n * 0.04
        spark = Entity(
            model="cube",
            color=color.rgb(255, 230, 120),
            scale=0.1,
            position=wp,
            shader=unlit_shader,
        )
        destroy(spark, delay=0.12)

        tgt = _entity_with_take_damage(hit_info.entity)
        if tgt is not None and tgt is not self:
            tgt.take_damage(1)
            return
        ent = hit_info.entity
        if ent and ent is not self._gun and getattr(ent, "scale", None) is not None:
            if ent.scale.x < 35:
                ent.blink(color.white, duration=0.1)

    def take_damage(self, amount: float) -> None:
        if self.dead:
            return
        if self._iframes > 0:
            return
        self.hp -= amount
        self.hp = max(0.0, self.hp)
        self._iframes = 1.05
        if self.story:
            self.story.refresh_hp()
        if self.hp <= 0:
            self.dead = True
            mouse.locked = False
            if self.story:
                self.story.on_player_death()

    def update(self) -> None:
        if self.dead:
            return
        self._iframes = max(0.0, self._iframes - time.dt)
        self._fire_cooldown = max(0.0, self._fire_cooldown - time.dt)
        self.rotation_y += mouse.velocity[0] * self.mouse_sensitivity[1]
        camera.rotation_x -= mouse.velocity[1] * self.mouse_sensitivity[0]
        camera.rotation_x = clamp(camera.rotation_x, -88, 88)

        move_dir = self.forward * (held_keys["w"] - held_keys["s"]) + self.right * (
            held_keys["d"] - held_keys["a"]
        )
        ign = self._collision_ignore
        max_step = 0.42
        step_boosts = (0.0, 0.17, 0.34, max_step)

        if move_dir.length() > 0.001:
            move_amount = move_dir.normalized() * time.dt * self.speed

            def horizon_clear(delta: Vec3, y_boost: float) -> bool:
                h = Vec3(delta.x, 0, delta.z)
                if h.length() < 1e-6:
                    return True
                base = self.position + Vec3(0, y_boost, 0)
                origins = (
                    base + Vec3(0, 0.12, 0),
                    base + Vec3(0, 0.55, 0),
                    base + Vec3(0, self.collider_height - 0.05, 0),
                )
                length = h.length()
                direction = h / length
                dist = max(0.5, length + 0.2)
                for o in origins:
                    if raycast(o, direction, dist, scene, ign).hit:
                        return False
                return True

            def headroom_for_step(boost: float) -> bool:
                if boost <= 0:
                    return True
                o = self.position + Vec3(0, self.collider_height + 0.04 + boost, 0)
                return not raycast(o, Vec3(0, 1, 0), 0.38, scene, ign).hit

            def try_move_axis(delta: Vec3) -> None:
                if abs(delta.x) < 1e-6 and abs(delta.z) < 1e-6:
                    return
                for boost in step_boosts:
                    if not horizon_clear(delta, boost):
                        continue
                    if not headroom_for_step(boost):
                        continue
                    self.position += delta
                    self.y += boost
                    return

            try_move_axis(Vec3(move_amount.x, 0, 0))
            try_move_axis(Vec3(0, 0, move_amount.z))

        self._vspeed -= 32 * time.dt
        dy = self._vspeed * time.dt
        if dy < 0:
            dy = max(dy, -0.34)
        new_y = self.y + dy
        if dy > 0:
            up = raycast(
                self.position + Vec3(0, self.collider_height + 0.03, 0),
                Vec3(0, 1, 0),
                max(0.25, dy + 0.22),
                scene,
                ign,
            )
            if up.hit:
                max_feet = up.world_point.y - self.collider_height - 0.06
                if new_y > max_feet:
                    new_y = max_feet
                    self._vspeed = 0.0
        self.y = new_y

        probe = self.world_position + Vec3(0, 0.65, 0)
        hit = raycast(
            probe,
            Vec3(0, -1, 0),
            distance=14,
            traverse_target=scene,
            ignore=ign,
        )
        floor_ny = 1.0
        gy = 0.0
        if hit.hit:
            fn = hit.world_normal
            if fn.length() > 0.01:
                floor_ny = fn.y
            gy = hit.world_point.y
        if hit.hit and floor_ny >= 0.35:
            on_floor = self.y <= gy + 0.18
            if self._vspeed <= 0 and on_floor:
                self.y = gy
                self._vspeed = 0.0
            if self.y < gy - 0.06:
                self.y = gy
                self._vspeed = min(0.0, self._vspeed)
            self._grounded = on_floor and self._vspeed <= 0
        else:
            self._grounded = False
            rescue = raycast(
                self.world_position + Vec3(0, 12, 0),
                Vec3(0, -1, 0),
                distance=40,
                traverse_target=scene,
                ignore=ign,
            )
            if rescue.hit and rescue.world_normal.y >= 0.35:
                rgy = rescue.world_point.y
                if self.y < rgy - 0.5:
                    self.y = rgy
                    self._vspeed = min(0.0, self._vspeed)

        if self.y < -80:
            self.world_position = Vec3(0, 0.05, -18)

    def input(self, key: str) -> None:
        if key == "escape":
            mouse.locked = False
        if key == "left mouse down":
            self._fire()
        if key == "space" and self._grounded:
            self._vspeed = self.jump_impulse
            self._grounded = False
        if key == "q":
            atm = getattr(self, "atmosphere", None)
            if atm:
                atm.toggle()


class AtmosphereController:
    """Night (lantern + murk) vs day (sun + sky); only one directional affects the lit shader at a time."""

    def __init__(self, walker: "SimpleWalker") -> None:
        self.walker = walker
        self.is_day = False
        self._ambient: AmbientLight | None = None
        self._sun: DirectionalLight | None = None

    def _ensure_day_lights(self) -> None:
        if self._sun is not None:
            return
        self._ambient = AmbientLight(color=color.rgba(0.42, 0.48, 0.55, 1))
        self._ambient.disable()
        self._sun = DirectionalLight(
            shadows=False,
            color=color.rgba(1.0, 0.97, 0.9, 1),
            rotation_x=0,
            rotation_y=0,
            rotation_z=0,
        )
        self._sun.position = Vec3(44, 62, 32)
        self._sun.look_at(Vec3(0, 0, 0))
        self._sun.disable()

    def apply_night(self) -> None:
        self.is_day = False
        camera.clip_plane_far = 14
        window.color = color.rgb(1, 2, 4)
        scene.fog_color = color.rgba(0.014, 0.016, 0.026, 1.0)
        scene.fog_density = (1, 11)
        if Sky.instances:
            sk = Sky.instances[0]
            sk.texture = ""
            sk.color = color.rgba(0.009, 0.011, 0.028, 1)
        self.walker._lantern.enable()
        if self._sun:
            self._sun.disable()
        if self._ambient:
            self._ambient.disable()

    def apply_day(self) -> None:
        self.is_day = True
        self._ensure_day_lights()
        camera.clip_plane_far = 280
        window.color = color.rgb(118, 145, 178)
        scene.fog_color = color.rgba(0.62, 0.7, 0.82, 0.22)
        scene.fog_density = (90, 520)
        if Sky.instances:
            sk = Sky.instances[0]
            sk.texture = "sky_default"
            sk.color = color.rgba(0.72, 0.78, 0.92, 1)
        self.walker._lantern.disable()
        if self._sun and self._ambient:
            self._sun.enable()
            self._ambient.enable()

    def toggle(self) -> None:
        if self.is_day:
            self.apply_night()
        else:
            self.apply_day()


def _add_stairs() -> None:
    """Straight flight + landing; stone tones, colliders on treads only."""
    stair_x0 = 9.0
    stair_z = -7.0
    n_steps = 14
    run = 0.38
    rise = 0.15
    width = 2.8
    stone = color.rgb(168, 162, 156)
    stone_dark = color.rgb(130, 124, 118)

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
        color=color.rgb(150, 144, 138),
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
            color=color.rgb(92, 86, 82),
            scale=(0.07, rail_h * 0.5, 0.07),
            position=(rail_x, rail_h * 0.25, rz),
        )


def build_scene(plate_radius: float, *, prop_multiplier: float = 1.0) -> None:
    random.seed(7)

    # Unlit sky: falsy texture clears the dome map (otherwise samples as white). Color must be 0–1 or it blows out.
    Sky(color=color.rgba(0.009, 0.011, 0.028, 1), texture="")

    # No bright atlas (white_cube) — under lit shaders it stays near-white; use flat dark albedo for night.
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

    _add_stairs()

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


def _configure_lit_world() -> None:
    """Lit materials required for real darkness; call before building the level."""
    Entity.default_shader = lit_with_shadows_shader


def _sync_scene_fog_for_lit() -> None:
    """Push fog into shader inputs after entities exist (scene setter only updates current list)."""
    # Very thick fog: alpha 1 = at t=1 the fragment is fully murk (no leftover albedo silhouette).
    scene.fog_color = color.rgba(0.014, 0.016, 0.026, 1.0)
    scene.fog_density = (1, 11)


def _configure_panda_for_this_machine() -> None:
    """Panda3D boot config: texture vars; optional macOS GL core via FPS_GL_VERSION (41 or 33)."""
    from panda3d.core import loadPrcFileData

    loadPrcFileData("", "textures-auto-power-2 false")
    loadPrcFileData("", "textures-power-2 none")
    if platform.system() == "Darwin":
        # Default off: compatibility profile often works; core 3.3/4.1 can blank the framebuffer here.
        gl = os.environ.get("FPS_GL_VERSION", "off").strip().lower()
        if gl in ("33", "3", "3.3"):
            loadPrcFileData("", "gl-version 3 3")
        elif gl in ("41", "4", "4.1"):
            loadPrcFileData("", "gl-version 4 1")
    if platform.system() == "Darwin" and os.environ.get("FPS_PANDA_EXPERIMENTAL", "").lower() in (
        "1",
        "true",
        "yes",
    ):
        loadPrcFileData("", "threading-model Cull/Draw")


def _spawn_practice_targets(narrator: StoryNarrator, plate_radius: float) -> None:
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


def _hud_controls_line() -> None:
    Text(
        text="WASD · Space · shoot · Q day/night · Mouse · Esc unlock",
        position=(-0.88, 0.47),
        scale=1.0,
        color=HUD_TEXT,
        shader=unlit_shader,
    )


def _begin_singleplayer_story(plate_radius: float, prop_scale: float) -> None:
    build_scene(plate_radius, prop_multiplier=prop_scale)
    _sync_scene_fog_for_lit()
    _hud_controls_line()
    walker = SimpleWalker(
        position=Vec3(0, 0.05, -plate_radius * 0.55),
        speed=11,
        jump_impulse=7.5,
        eye_height=1.75,
        mouse_sensitivity=Vec2(42, 42),
    )
    walker.atmosphere = AtmosphereController(walker)
    story = StoryNarrator(walker)
    walker.story = story
    story.refresh_hp()
    drone_y = 0.05 + 1.28 * 0.5
    pz = -plate_radius * 0.55
    drone_posts = (
        Vec3(-10.0, drone_y, pz + 5.5),
        Vec3(10.0, drone_y, pz + 5.5),
        Vec3(0.0, drone_y, pz + 8.0),
        Vec3(-6.5, drone_y, pz + 11.0),
        Vec3(6.5, drone_y, pz + 11.0),
    )
    story.set_enemy_quota(len(drone_posts))
    for pos in drone_posts:
        DroneEnemy(player=walker, narrator=story, position=pos)
    SmoothRandomNoiseBed(wav_path=_ensure_white_noise_wav())
    _sync_scene_fog_for_lit()
    mouse.locked = True


def _begin_practice(plate_radius: float, prop_scale: float) -> None:
    build_scene(plate_radius, prop_multiplier=prop_scale)
    _sync_scene_fog_for_lit()
    _hud_controls_line()
    walker = SimpleWalker(
        position=Vec3(0, 0.05, -plate_radius * 0.55),
        speed=11,
        jump_impulse=7.5,
        eye_height=1.75,
        mouse_sensitivity=Vec2(42, 42),
    )
    walker.atmosphere = AtmosphereController(walker)
    story = StoryNarrator(walker)
    walker.story = story
    story.refresh_hp()
    _spawn_practice_targets(story, plate_radius)
    SmoothRandomNoiseBed(wav_path=_ensure_white_noise_wav())
    _sync_scene_fog_for_lit()
    mouse.locked = True


def _begin_host_session(lan: LanHost, plate_radius: float, prop_scale: float) -> None:
    build_scene(plate_radius, prop_multiplier=prop_scale)
    _sync_scene_fog_for_lit()
    _hud_controls_line()
    Text(
        text="LAN host — you are Player 1. Friend is Player 2.",
        position=(-0.88, 0.38),
        scale=0.85,
        color=HUD_MUTED,
        shader=unlit_shader,
    )
    pz = -plate_radius * 0.55
    p1_spawn = Vec3(-5.5, 0.05 + 0.64, pz + 9.0)
    holder: list[LanGameBridge | None] = [None]

    def relay_to_client(amt: float) -> None:
        b = holder[0]
        if b is not None:
            b.lan.send({"type": "player_dmg", "v": amt})

    remote_buddy = PlayerBuddy(relay_to_client, position=p1_spawn)
    walker = SimpleWalker(
        position=Vec3(0, 0.05, pz),
        speed=11,
        jump_impulse=7.5,
        eye_height=1.75,
        mouse_sensitivity=Vec2(42, 42),
    )
    walker.atmosphere = AtmosphereController(walker)
    story = StoryNarrator(walker)
    walker.story = story
    story.refresh_hp()
    drone_y = 0.05 + 1.28 * 0.5
    drone_posts = (
        Vec3(-10.0, drone_y, pz + 5.5),
        Vec3(10.0, drone_y, pz + 5.5),
        Vec3(0.0, drone_y, pz + 8.0),
        Vec3(-6.5, drone_y, pz + 11.0),
        Vec3(6.5, drone_y, pz + 11.0),
    )
    story.set_enemy_quota(len(drone_posts))
    drones: list[DroneEnemy] = []
    for pos in drone_posts:
        d = DroneEnemy(
            player=walker,
            narrator=story,
            position=pos,
            prey=[walker, remote_buddy],
        )
        drones.append(d)
    lan.send(
        {
            "type": "welcome",
            "v": PROTOCOL_VERSION,
            "plate": plate_radius,
            "props": prop_scale,
            "drones": [[float(p.x), float(p.y), float(p.z)] for p in drone_posts],
            "p0": [float(walker.x), float(walker.y), float(walker.z)],
            "p1": [float(p1_spawn.x), float(p1_spawn.y), float(p1_spawn.z)],
        }
    )
    bridge = LanGameBridge(
        role="host",
        lan=lan,
        local_walker=walker,
        remote_buddy=remote_buddy,
        story=story,
        host_drone_list=drones,
    )
    holder[0] = bridge
    SmoothRandomNoiseBed(wav_path=_ensure_white_noise_wav())
    _sync_scene_fog_for_lit()
    mouse.locked = True


def _begin_client_session(lan: LanClient, welcome: dict) -> None:
    if int(welcome.get("v", 0)) != PROTOCOL_VERSION:
        return
    plate_radius = float(welcome["plate"])
    prop_scale = float(welcome["props"])
    build_scene(plate_radius, prop_multiplier=prop_scale)
    _sync_scene_fog_for_lit()
    _hud_controls_line()
    Text(
        text="LAN client — you are Player 2. Drones are simulated on the host.",
        position=(-0.88, 0.38),
        scale=0.82,
        color=HUD_MUTED,
        shader=unlit_shader,
    )
    p1 = Vec3(*welcome["p1"])
    p0 = Vec3(*welcome["p0"])
    walker = SimpleWalker(
        position=p1,
        speed=11,
        jump_impulse=7.5,
        eye_height=1.75,
        mouse_sensitivity=Vec2(42, 42),
    )
    walker.atmosphere = AtmosphereController(walker)
    story = StoryNarrator(walker)
    walker.story = story
    story.mp_client = True
    story.refresh_hp()
    holder: list[LanGameBridge | None] = [None]

    def relay_to_host(amt: float) -> None:
        b = holder[0]
        if b is not None:
            b.lan.send({"type": "peer_hit", "v": amt})

    remote_buddy = PlayerBuddy(relay_to_host, position=p0)
    replicas: dict[int, NetDroneReplica] = {}
    for i, row in enumerate(welcome["drones"]):
        r = NetDroneReplica(i, None, position=Vec3(float(row[0]), float(row[1]), float(row[2])))
        replicas[i] = r
    story.set_enemy_quota(len(replicas))
    bridge = LanGameBridge(
        role="client",
        lan=lan,
        local_walker=walker,
        remote_buddy=remote_buddy,
        story=story,
        client_replicas=replicas,
    )
    holder[0] = bridge
    for r in replicas.values():
        r.bridge = bridge
    SmoothRandomNoiseBed(wav_path=_ensure_white_noise_wav())
    _sync_scene_fog_for_lit()
    mouse.locked = True


class LanGameBridge(Entity):
    """Host: send world snapshots. Client: send pose + forward hits."""

    def __init__(
        self,
        *,
        role: str,
        lan: LanHost | LanClient,
        local_walker: SimpleWalker,
        remote_buddy: PlayerBuddy,
        story: StoryNarrator,
        host_drone_list: list[DroneEnemy] | None = None,
        client_replicas: dict[int, NetDroneReplica] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.role = role
        self.lan: LanHost | LanClient = lan
        self.local_walker = local_walker
        self.remote_buddy = remote_buddy
        self.story = story
        self._drones = host_drone_list or []
        self._replicas = client_replicas or {}
        self._snap_acc = 0.0
        self._pose_acc = 0.0

    def send_drone_hit(self, index: int, dmg: int) -> None:
        if self.role != "client":
            return
        self.lan.send({"type": "drone_hit", "i": index, "v": int(dmg)})

    def _host_handle_net(self, m: dict) -> None:
        if m.get("type") == "pose":
            self.remote_buddy.position = Vec3(float(m["x"]), float(m["y"]), float(m["z"]))
            self.remote_buddy.rotation_y = float(m["ry"])
        elif m.get("type") == "peer_hit":
            self.local_walker.take_damage(float(m["v"]))
        elif m.get("type") == "drone_hit":
            i = int(m["i"])
            if 0 <= i < len(self._drones):
                d = self._drones[i]
                if not getattr(d, "_dying", False):
                    d.take_damage(int(m.get("v", 1)))
        elif m.get("type") == "_disconnect":
            pass

    def _client_handle_net(self, m: dict) -> None:
        if m.get("type") == "player_dmg":
            self.local_walker.take_damage(float(m["v"]))
        elif m.get("type") == "snap":
            p0 = m["p0"]
            self.remote_buddy.position = Vec3(float(p0["x"]), float(p0["y"]), float(p0["z"]))
            self.remote_buddy.rotation_y = float(p0["ry"])
            seen: set[int] = set()
            for d in m.get("drones", []):
                idx = int(d["i"])
                seen.add(idx)
                rep = self._replicas.get(idx)
                if rep is not None:
                    rep.position = Vec3(float(d["x"]), float(d["y"]), float(d["z"]))
                    rep.rotation_y = float(d["ry"])
            for idx in list(self._replicas.keys()):
                if idx not in seen:
                    destroy(self._replicas[idx], delay=0)
                    del self._replicas[idx]
            st = m.get("story", {})
            self.story.sync_multiplayer_client(
                int(st.get("k", 0)),
                int(st.get("tot", 1)),
                str(st.get("ph", "play")),
            )
        elif m.get("type") == "_disconnect":
            pass

    def _host_build_snap(self) -> dict:
        w = self.local_walker
        dlist: list[dict] = []
        for i, d in enumerate(self._drones):
            if getattr(d, "_dying", False):
                continue
            dlist.append(
                {
                    "i": i,
                    "x": float(d.x),
                    "y": float(d.y),
                    "z": float(d.z),
                    "ry": float(d.rotation_y),
                    "hp": int(d.hp),
                }
            )
        return {
            "type": "snap",
            "p0": {
                "x": float(w.x),
                "y": float(w.y),
                "z": float(w.z),
                "ry": float(w.rotation_y),
                "rx": float(camera.rotation_x),
            },
            "drones": dlist,
            "story": {
                "k": int(self.story.enemies_killed),
                "tot": int(self.story.enemies_total),
                "ph": str(self.story.phase),
            },
        }

    def update(self) -> None:
        if self.role == "host":
            for m in self.lan.poll_incoming():
                self._host_handle_net(m)
            self._snap_acc += time.dt
            if self._snap_acc >= 0.05:
                self._snap_acc = 0.0
                self.lan.send(self._host_build_snap())
        else:
            for m in self.lan.poll_incoming():
                self._client_handle_net(m)
            self._pose_acc += time.dt
            if self._pose_acc >= 0.05:
                self._pose_acc = 0.0
                w = self.local_walker
                self.lan.send(
                    {
                        "type": "pose",
                        "x": float(w.x),
                        "y": float(w.y),
                        "z": float(w.z),
                        "ry": float(w.rotation_y),
                    }
                )


class MainMenuRoot(Entity):
    """Boot menu: story, practice, LAN host / join."""

    def __init__(self, plate_radius: float, prop_scale: float, **kwargs) -> None:
        super().__init__(**kwargs)
        self.plate_radius = plate_radius
        self.prop_scale = prop_scale
        self.state = "menu"
        self.lan_h: LanHost | None = None
        self.lan_c: LanClient | None = None
        self.ip_field: InputField | None = None
        self.ui_root = Entity(parent=camera.ui)
        mouse.locked = False
        self._build_main_panel()

    def _clear_panel(self) -> None:
        destroy(self.ui_root, delay=0)
        self.ui_root = Entity(parent=camera.ui)

    def _build_main_panel(self) -> None:
        self._clear_panel()
        self.state = "menu"
        Text(
            parent=self.ui_root,
            text="Signal Static — Outpost 7",
            position=(0, 0.4),
            origin=(0, 0),
            scale=1.25,
            color=HUD_ACCENT,
            shader=unlit_shader,
        )
        Text(
            parent=self.ui_root,
            text="Choose a mode",
            position=(0, 0.28),
            origin=(0, 0),
            scale=0.9,
            color=HUD_MUTED,
            shader=unlit_shader,
        )
        dy = 0.14
        y0 = 0.12
        Button(
            parent=self.ui_root,
            text="Single player (story + drones)",
            scale=(0.42, 0.052),
            position=(0, y0),
            color=color.rgb(38, 44, 54),
            highlight_color=color.rgb(52, 60, 74),
            on_click=lambda: self._go_story(),
        )
        Button(
            parent=self.ui_root,
            text="Practice range (no drones, shoot crates)",
            scale=(0.42, 0.052),
            position=(0, y0 - dy),
            color=color.rgb(38, 44, 54),
            highlight_color=color.rgb(52, 60, 74),
            on_click=lambda: self._go_practice(),
        )
        Button(
            parent=self.ui_root,
            text="LAN — Host game (this PC)",
            scale=(0.42, 0.052),
            position=(0, y0 - 2 * dy),
            color=color.rgb(48, 42, 38),
            highlight_color=color.rgb(62, 54, 48),
            on_click=lambda: self._go_host_wait(),
        )
        Button(
            parent=self.ui_root,
            text="LAN — Join game",
            scale=(0.42, 0.052),
            position=(0, y0 - 3 * dy),
            color=color.rgb(38, 44, 54),
            highlight_color=color.rgb(52, 60, 74),
            on_click=lambda: self._go_join_panel(),
        )
        Text(
            parent=self.ui_root,
            text="See HOSTING.md on this machine for a step-by-step Wi-Fi guide.",
            position=(0, -0.38),
            origin=(0, 0),
            scale=0.65,
            color=HUD_MUTED,
            shader=unlit_shader,
        )

    def _go_story(self) -> None:
        destroy(self, delay=0)
        _begin_singleplayer_story(self.plate_radius, self.prop_scale)

    def _go_practice(self) -> None:
        destroy(self, delay=0)
        _begin_practice(self.plate_radius, self.prop_scale)

    def _go_host_wait(self) -> None:
        self._clear_panel()
        self.state = "wait_host"
        self.lan_h = LanHost(DEFAULT_PORT)
        ip = guess_lan_ip()
        Text(
            parent=self.ui_root,
            text="Hosting — waiting for a joiner",
            position=(0, 0.32),
            origin=(0, 0),
            scale=1.05,
            color=HUD_ACCENT,
            shader=unlit_shader,
        )
        Text(
            parent=self.ui_root,
            text=f"Port {DEFAULT_PORT}\nYour LAN IP (give to friend): {ip}",
            position=(0, 0.14),
            origin=(0, 0),
            scale=0.85,
            color=HUD_TEXT,
            shader=unlit_shader,
        )
        Text(
            parent=self.ui_root,
            text="Friend runs the game → Join → types this IP.\nWhen they connect, the match loads.",
            position=(0, -0.08),
            origin=(0, 0),
            scale=0.72,
            color=HUD_MUTED,
            shader=unlit_shader,
        )

    def _go_join_panel(self) -> None:
        self._clear_panel()
        self.state = "join_form"
        Text(
            parent=self.ui_root,
            text="Join LAN host",
            position=(0, 0.28),
            origin=(0, 0),
            scale=1.05,
            color=HUD_ACCENT,
            shader=unlit_shader,
        )
        self.ip_field = InputField(
            parent=self.ui_root,
            default_value="127.0.0.1",
            position=(0, 0.1),
            scale=(0.45, 0.055),
        )
        Button(
            parent=self.ui_root,
            text="Connect",
            scale=(0.22, 0.05),
            position=(-0.14, -0.08),
            color=color.rgb(38, 44, 54),
            on_click=lambda: self._try_join(),
        )
        Button(
            parent=self.ui_root,
            text="Back",
            scale=(0.22, 0.05),
            position=(0.14, -0.08),
            color=color.rgb(48, 42, 38),
            on_click=lambda: self._build_main_panel(),
        )

    def _try_join(self) -> None:
        if not self.ip_field:
            return
        addr = self.ip_field.text_field.text.strip()
        if not addr:
            return
        self.lan_c = LanClient()
        try:
            self.lan_c.connect_blocking(addr, DEFAULT_PORT, timeout=8.0)
        except OSError:
            self.lan_c = None
            Text(
                parent=self.ui_root,
                text="Could not connect. Check IP, firewall, and that host is waiting.",
                position=(0, -0.22),
                origin=(0, 0),
                scale=0.65,
                color=HUD_ALERT,
                shader=unlit_shader,
            )
            return
        self.lan_c.send({"type": "hello", "v": PROTOCOL_VERSION})
        self._clear_panel()
        self.state = "wait_client"
        Text(
            parent=self.ui_root,
            text="Connected — waiting for welcome from host...",
            position=(0, 0.1),
            origin=(0, 0),
            scale=0.85,
            color=HUD_TEXT,
            shader=unlit_shader,
        )

    def update(self) -> None:
        if self.state == "wait_host" and self.lan_h is not None:
            self.lan_h.poll_accept()
            for m in self.lan_h.poll_incoming():
                if m.get("type") == "hello" and int(m.get("v", -1)) == PROTOCOL_VERSION:
                    destroy(self, delay=0)
                    _begin_host_session(self.lan_h, self.plate_radius, self.prop_scale)
                    return
        elif self.state == "wait_client" and self.lan_c is not None:
            for m in self.lan_c.poll_incoming():
                if m.get("type") == "welcome":
                    destroy(self, delay=0)
                    _begin_client_session(self.lan_c, m)
                    return


def main() -> None:
    _configure_panda_for_this_machine()

    app = Ursina(
        title="Signal Static — Outpost 7",
        borderless=False,
        fullscreen=False,
        vsync=True,
        development_mode=False,
        editor_ui_enabled=False,
    )
    window.color = color.rgb(1, 2, 4)
    if platform.system() != "Darwin":
        window.size = Vec2(1280, 720)
    scene.clearFog()
    _configure_lit_world()

    plate_radius = 26.0
    prop_scale = 0.72 if platform.system() == "Darwin" and platform.machine() == "arm64" else 1.0
    MainMenuRoot(plate_radius=plate_radius, prop_scale=prop_scale)

    app.run()


if __name__ == "__main__":
    main()
