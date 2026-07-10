"""Player, drones, props, and atmosphere."""

from __future__ import annotations

import math
import random
from ursina import (
    Cylinder,
    Entity,
    Sky,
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
from ursina.shaders.unlit_shader import unlit_shader

from outpost.constants import PALETTE, SHOOT_SKIP_MIN_SCALE_X
from outpost.narrative import StoryNarrator
from outpost.util import entity_with_take_damage


class ShootableTarget(Entity):
    """Destructible crate for practice mode."""

    def __init__(self, narrator: StoryNarrator, hp: int = 3, **kwargs) -> None:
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
        self.blink(color.rgb32(255, 255, 240), duration=0.08)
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
        self.is_patrol_enemy = True
        self.model = "cube"
        self.color = color.rgb32(255, 72, 58)
        self.scale = (0.62, 1.28, 0.52)
        self.collider = "box"
        Entity(
            parent=self,
            model="sphere",
            color=color.rgb32(255, 200, 80),
            scale=(0.38, 0.26, 0.38),
            position=Vec3(0, 0.42, 0.28),
        )

    def take_damage(self, amount: float | int = 1) -> None:
        if self.bridge is not None:
            self.bridge.send_drone_hit(self.drone_index, int(amount))
        self.blink(color.rgb32(255, 220, 200), duration=0.07)


class PlayerBuddy(Entity):
    """Remote human player — visible and damageable; relays hits over LAN."""

    def __init__(self, relay_damage, **kwargs) -> None:
        pos = kwargs.pop("position", Vec3(0, 0, 0))
        super().__init__(
            model="cube",
            color=color.rgb32(120, 200, 255),
            scale=(0.45, 1.62, 0.45),
            position=pos,
            collider="box",
            **kwargs,
        )
        self._relay_damage = relay_damage

    def take_damage(self, amount: float | int = 1) -> None:
        self._relay_damage(float(amount))
        self.blink(color.rgb32(255, 120, 120), duration=0.07)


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
        show_drone_lens: bool = True,
        **kwargs,
    ) -> None:
        kwargs.setdefault("scale", (0.62, 1.28, 0.52))
        kwargs.setdefault("collider", "box")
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
        self.is_patrol_enemy = True
        self._shoot_cd = random.uniform(0.4, 2.4)
        self._path_fail_t = 0.0

        self.model = "cube"
        self.color = color.rgb32(255, 72, 58)
        self.collider = "box"
        sy = float(self.scale[1])
        self._half_h = sy * 0.5

        if show_drone_lens:
            Entity(
                parent=self,
                model="sphere",
                color=color.rgb32(255, 200, 80),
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

    def _movement_ignore(self) -> list:
        """Ignore prey and other patrol units (drones, security androids) so casts don't deadlock."""
        ign: list = [self]
        ign.extend(self._prey)
        for e in scene.entities:
            if e is self or getattr(e, "_dying", False):
                continue
            if getattr(e, "is_patrol_enemy", False):
                ign.append(e)
        return ign

    def _horizon_clear(self, delta: Vec3, y_boost: float, ign: list) -> bool:
        h = Vec3(delta.x, 0, delta.z)
        if h.length() < 1e-6:
            return True
        direction = h / h.length()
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
            if e is self or not getattr(e, "is_patrol_enemy", False) or getattr(e, "_dying", False):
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
        ign: list = [self]
        for e in scene.entities:
            if e is self or getattr(e, "_dying", False):
                continue
            if getattr(e, "is_patrol_enemy", False):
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
        self.blink(color.rgb32(255, 240, 220), duration=0.07)
        if self.hp <= 0:
            self._dying = True
            self.narrator.on_enemy_destroyed()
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

        probe = self.position + Vec3(0, -self._half_h + 0.55, 0)
        gh = raycast(probe, Vec3(0, -1, 0), 8.0, scene, ign)
        if gh.hit and gh.world_normal.y >= 0.35:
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


class SecurityAndroid(DroneEnemy):
    """Close-range security unit: presses in face-to-face, heavier shots than yard drones."""

    def __init__(
        self,
        player: "SimpleWalker",
        narrator: StoryNarrator,
        *,
        prey: list | None = None,
        **kwargs,
    ) -> None:
        kwargs.setdefault("scale", (0.56, 1.82, 0.5))
        super().__init__(
            player,
            narrator,
            prey=prey,
            move_speed=4.05,
            stop_distance=1.05,
            attack_range=11.5,
            shoot_interval=1.05,
            shot_damage=6.0,
            hp=15,
            aggro_range=62.0,
            show_drone_lens=False,
            **kwargs,
        )
        self.is_drone = False
        self.is_patrol_enemy = True
        self.color = color.rgb32(165, 176, 188)
        sy = float(self.scale[1])
        self._half_h = sy * 0.5

        Entity(
            parent=self,
            model="cube",
            color=color.rgb32(72, 210, 255),
            scale=(0.52, 0.14, 0.42),
            position=Vec3(0, 0.52, 0.22),
        )
        Entity(
            parent=self,
            model="cube",
            color=color.rgb32(95, 102, 112),
            scale=(0.38, 0.22, 0.35),
            position=Vec3(0, -0.25, -0.18),
        )


class RelayMainComputer(Entity):
    """Stationary Relay Main Computer (RMC) — boss-tier HP and timed suppression fire."""

    def __init__(
        self,
        player: "SimpleWalker",
        narrator: StoryNarrator,
        *,
        prey: list | None = None,
        shot_damage: float = 8.0,
        shoot_interval: float = 2.35,
        hp: int = 52,
        attack_range: float = 38.0,
        **kwargs,
    ) -> None:
        kwargs.setdefault("scale", (2.35, 2.85, 1.58))
        super().__init__(**kwargs)
        self.player = player
        self._prey = list(prey) if prey else [player]
        self.narrator = narrator
        self.hp = hp
        self._dying = False
        self.shot_damage = shot_damage
        self.shoot_interval = shoot_interval
        self.attack_range = attack_range
        self._shoot_cd = 1.1
        self.is_rmc = True

        self.model = "cube"
        self.color = color.rgb32(48, 54, 68)
        self.collider = "box"

        Entity(
            parent=self,
            model="cube",
            color=color.rgb32(72, 92, 120),
            scale=(0.85, 0.35, 0.65),
            position=Vec3(0, 0.55, 0.35),
        )
        Entity(
            parent=self,
            model=Cylinder(height=0.45, radius=0.14, start=0),
            color=color.rgb32(255, 190, 90),
            rotation_z=90,
            position=Vec3(0.55, 1.05, 0),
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

    def _los_ok(self) -> bool:
        ign: list = [self]
        for e in scene.entities:
            if e is self or getattr(e, "_dying", False):
                continue
            if getattr(e, "is_patrol_enemy", False):
                ign.append(e)
        o = self.world_position + Vec3(0, 1.15, 0)
        prey = self._primary_prey()
        target = prey.world_position + Vec3(0, 0.85, 0)
        d = target - o
        dist = d.length()
        if dist < 0.2:
            return True
        direction = d / dist
        hit = raycast(o, direction, dist - 0.35, scene, ign)
        return not hit.hit

    def take_damage(self, amount: float | int = 1) -> None:
        if self._dying:
            return
        self.hp -= int(amount)
        self.blink(color.rgb32(255, 220, 160), duration=0.09)
        if self.hp <= 0:
            self._dying = True
            self.narrator.on_enemy_destroyed()
            destroy(self, delay=0.03)

    def update(self) -> None:
        if self._dying or self.narrator.phase != "play" or getattr(self.player, "dead", False):
            return
        prey = self._primary_prey()
        flat = Vec3(
            prey.x - self.world_position.x,
            0.0,
            prey.z - self.world_position.z,
        )
        dist = flat.length()
        if dist > 0.05:
            self.rotation_y = math.degrees(math.atan2(flat.x, flat.z))

        self._shoot_cd -= time.dt
        if (
            dist <= self.attack_range
            and self._shoot_cd <= 0
            and self._los_ok()
        ):
            self._shoot_cd = self.shoot_interval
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
        self._iframes = 0.0
        self.invincible = False

        camera.parent = self
        camera.position = Vec3(0, eye_height, 0)
        camera.rotation = Vec3(0, 0, 0)
        camera.fov = 90
        camera.clip_plane_near = 0.05
        camera.clip_plane_far = 14
        mouse.locked = True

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
            color=color.rgb32(240, 230, 210),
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
            color=color.rgb32(40, 42, 48),
            shader=unlit_shader,
        )
        Entity(
            parent=root,
            model="cube",
            scale=(0.065, 0.07, 0.55),
            position=Vec3(0, 0.05, 0.46),
            color=color.rgb32(28, 28, 34),
            shader=unlit_shader,
        )
        Entity(
            parent=root,
            model="cube",
            scale=(0.11, 0.13, 0.07),
            position=Vec3(0, -0.02, -0.22),
            color=color.rgb32(52, 50, 58),
            shader=unlit_shader,
        )
        self._gun = root

    def _fire(self) -> None:
        if self._fire_cooldown > 0:
            return
        self._fire_cooldown = 0.2
        if self._gun:
            self._gun.blink(color.rgb32(255, 160, 80), duration=0.06)

        origin = camera.world_position
        direction = camera.forward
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
            if sc is not None and sc.x >= SHOOT_SKIP_MIN_SCALE_X:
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
            color=color.rgb32(255, 230, 120),
            scale=0.1,
            position=wp,
            shader=unlit_shader,
        )
        destroy(spark, delay=0.12)

        tgt = entity_with_take_damage(hit_info.entity)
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
        if self.invincible:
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
        if key == "i":
            self.invincible = not self.invincible
            if self.story:
                self.story.refresh_hp()


class AtmosphereController:
    """Night (lantern + murk) vs day (sun + sky); only one directional affects the lit shader at a time."""

    def __init__(self, walker: SimpleWalker) -> None:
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
        window.color = color.rgb32(1, 2, 4)
        scene.fog_color = color.rgba(0.014, 0.016, 0.026, 1.0)
        scene.fog_density = (1, 11)
        if Sky.instances:
            sk = Sky.instances[0]
            sk.texture = ""
            sk.color = color.rgba(0.009, 0.011, 0.028, 1)
        self.walker._lantern.enable()
        if self._sun:
            self._sun.disable()
        self._ensure_day_lights()
        if self._ambient:
            self._ambient.color = color.rgba(0.08, 0.09, 0.12, 1)
            self._ambient.enable()

    def apply_day(self) -> None:
        self.is_day = True
        self._ensure_day_lights()
        camera.clip_plane_far = 280
        window.color = color.rgb32(118, 145, 178)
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
