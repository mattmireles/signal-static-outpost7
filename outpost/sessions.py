"""Start single-player, practice, or LAN sessions."""

from fps_network import PROTOCOL_VERSION, LanClient, LanHost

from ursina import Vec2, Vec3, camera, mouse, scene as ursina_scene

from outpost.audio import SmoothRandomNoiseBed, ensure_white_noise_wav
from outpost.constants import HUD_MUTED, STORY_FLAVOR_VAULT
from outpost.entities import (
    AtmosphereController,
    DroneEnemy,
    NetDroneReplica,
    PlayerBuddy,
    RelayMainComputer,
    SecurityAndroid,
    SimpleWalker,
)
from outpost.net_bridge import LanGameBridge
from outpost.narrative import StoryNarrator
from outpost.scene import (
    build_scene,
    hud_controls_line,
    spawn_practice_targets,
    sync_scene_fog_for_lit,
)
from outpost.ui import game_text


def _spawn_yard_phased_combat(walker: SimpleWalker, story: StoryNarrator, plate_radius: float) -> None:
    """Act I: Phase 1 drones → Phase 2 security androids → Phase 3 RMC boss."""
    drone_y = 0.05 + 1.28 * 0.5
    android_y = 0.05 + 0.5 * 1.82
    pz = -plate_radius * 0.55
    rmc_y = (2.85 * 0.5) + 0.02

    def yard_phase3_rmc() -> None:
        def yard_act_done() -> None:
            story._win()

        story.begin_phase("Act I · Phase 3 — Relay Main Computer (RMC)", 1, yard_act_done)
        RelayMainComputer(
            walker,
            story,
            position=Vec3(-5.4, rmc_y, 6.9),
        )

    def yard_phase2_androids() -> None:
        posts = (
            Vec3(-7.2, android_y, pz + 7.8),
            Vec3(7.2, android_y, pz + 8.4),
        )
        story.begin_phase("Act I · Phase 2 — Security androids", len(posts), yard_phase3_rmc)
        for p in posts:
            SecurityAndroid(player=walker, narrator=story, position=p)

    def yard_phase1_drones() -> None:
        posts = (
            Vec3(-10.0, drone_y, pz + 6.0),
            Vec3(10.0, drone_y, pz + 6.0),
            Vec3(0.0, drone_y, pz + 9.0),
        )
        story.begin_phase("Act I · Phase 1 — Maintenance drones", len(posts), yard_phase2_androids)
        for p in posts:
            DroneEnemy(player=walker, narrator=story, position=p)

    yard_phase1_drones()


def _spawn_vault_phased_combat(walker: SimpleWalker, story: StoryNarrator) -> None:
    """Act II: same three-phase structure inside the vault."""
    drone_y = 0.05 + 1.28 * 0.5
    android_y = 0.05 + 0.5 * 1.82
    rmc_y = (2.85 * 0.5) + 0.02

    def vault_phase3_rmc() -> None:
        def vault_act_done() -> None:
            story._win()

        story.begin_phase("Act II · Phase 3 — Relay Main Computer (RMC)", 1, vault_act_done)
        RelayMainComputer(
            walker,
            story,
            position=Vec3(0.0, rmc_y, 6.85),
            hp=56,
            shoot_interval=2.15,
        )

    def vault_phase2_androids() -> None:
        posts = (
            Vec3(-6.5, android_y, 4.5),
            Vec3(6.5, android_y, 5.2),
        )
        story.begin_phase("Act II · Phase 2 — Security androids", len(posts), vault_phase3_rmc)
        for p in posts:
            SecurityAndroid(player=walker, narrator=story, position=p)

    def vault_phase1_drones() -> None:
        posts = (
            Vec3(-8.0, drone_y, 2.4),
            Vec3(8.0, drone_y, 2.8),
            Vec3(0.0, drone_y, 4.2),
        )
        story.begin_phase("Act II · Phase 1 — Maintenance drones", len(posts), vault_phase2_androids)
        for p in posts:
            DroneEnemy(player=walker, narrator=story, position=p)

    vault_phase1_drones()


def teardown_story_scene_and_begin_vault(plate_radius: float, prop_scale: float) -> None:
    """Clear Act I entities/UI and load Act II (campaign handoff)."""
    from ursina.prefabs.sky import Sky

    mouse.locked = False
    ursina_scene.clear()
    Sky.instances.clear()

    camera.parent = ursina_scene
    camera.position = Vec3(0, 0, -20)
    camera.rotation = Vec3(0, 0, 0)
    camera.fov = 90
    camera.clip_plane_near = 0.05
    camera.clip_plane_far = 14

    begin_singleplayer_story(plate_radius, prop_scale, act="vault")


def start_play_visible(walker: SimpleWalker) -> None:
    """Day + sun so the lit world is visible; press Q for night."""
    atm = getattr(walker, "atmosphere", None)
    if atm:
        atm.apply_day()


def begin_singleplayer_story(
    plate_radius: float,
    prop_scale: float,
    *,
    act: str = "yard",
    chain_vault_after_yard: bool = False,
) -> None:
    layout = "vault" if act == "vault" else "yard"
    build_scene(plate_radius, prop_multiplier=prop_scale, layout=layout)
    sync_scene_fog_for_lit()
    hud_controls_line()
    if act == "vault":
        spawn = Vec3(0, 0.05, -8.2)
    else:
        spawn = Vec3(0, 0.05, -plate_radius * 0.55)
    walker = SimpleWalker(
        position=spawn,
        speed=11,
        jump_impulse=7.5,
        eye_height=1.75,
        mouse_sensitivity=Vec2(42, 42),
    )
    walker.atmosphere = AtmosphereController(walker)
    start_play_visible(walker)

    def _handoff_to_vault() -> None:
        teardown_story_scene_and_begin_vault(plate_radius, prop_scale)

    if act == "vault":
        story = StoryNarrator(walker, story_blurb=STORY_FLAVOR_VAULT, level_key="vault")
    elif act == "yard" and chain_vault_after_yard:
        story = StoryNarrator(walker, on_clear_yard_then_vault=_handoff_to_vault)
    else:
        story = StoryNarrator(walker)
    walker.story = story
    story.refresh_hp()
    if act == "vault":
        _spawn_vault_phased_combat(walker, story)
    else:
        _spawn_yard_phased_combat(walker, story, plate_radius)
    SmoothRandomNoiseBed(wav_path=ensure_white_noise_wav())
    sync_scene_fog_for_lit()
    mouse.locked = True


def begin_practice(plate_radius: float, prop_scale: float) -> None:
    build_scene(plate_radius, prop_multiplier=prop_scale)
    sync_scene_fog_for_lit()
    hud_controls_line()
    walker = SimpleWalker(
        position=Vec3(0, 0.05, -plate_radius * 0.55),
        speed=11,
        jump_impulse=7.5,
        eye_height=1.75,
        mouse_sensitivity=Vec2(42, 42),
    )
    walker.atmosphere = AtmosphereController(walker)
    start_play_visible(walker)
    story = StoryNarrator(walker)
    walker.story = story
    story.refresh_hp()
    spawn_practice_targets(story, plate_radius)
    SmoothRandomNoiseBed(wav_path=ensure_white_noise_wav())
    sync_scene_fog_for_lit()
    mouse.locked = True


def begin_host_session(lan: LanHost, plate_radius: float, prop_scale: float) -> None:
    build_scene(plate_radius, prop_multiplier=prop_scale)
    sync_scene_fog_for_lit()
    hud_controls_line()
    game_text(
        text="LAN host — you are Player 1. Friend is Player 2.",
        position=(-0.88, 0.38),
        scale=0.85,
        color=HUD_MUTED,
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
    start_play_visible(walker)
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
    SmoothRandomNoiseBed(wav_path=ensure_white_noise_wav())
    sync_scene_fog_for_lit()
    mouse.locked = True


def begin_client_session(
    lan: LanClient,
    welcome: dict,
    *,
    pending_net: list[dict] | None = None,
) -> None:
    plate_radius = float(welcome["plate"])
    prop_scale = float(welcome["props"])
    build_scene(plate_radius, prop_multiplier=prop_scale)
    sync_scene_fog_for_lit()
    hud_controls_line()
    game_text(
        text="LAN client — you are Player 2. Drones are simulated on the host.",
        position=(-0.88, 0.38),
        scale=0.82,
        color=HUD_MUTED,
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
    start_play_visible(walker)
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
    for m in pending_net or []:
        bridge._client_handle_net(m)
    SmoothRandomNoiseBed(wav_path=ensure_white_noise_wav())
    sync_scene_fog_for_lit()
    mouse.locked = True
