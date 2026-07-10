"""Multiplayer sync entity."""

from ursina import Entity, Vec3, camera, destroy, time

from fps_network import LanClient, LanHost

from outpost.entities import DroneEnemy, NetDroneReplica, PlayerBuddy, SimpleWalker
from outpost.narrative import StoryNarrator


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
            try:
                self.local_walker.take_damage(float(m["v"]))
            except (KeyError, TypeError, ValueError):
                pass
        elif m.get("type") == "snap":
            p0 = m.get("p0")
            if not isinstance(p0, dict):
                return
            try:
                self.remote_buddy.position = Vec3(float(p0["x"]), float(p0["y"]), float(p0["z"]))
                self.remote_buddy.rotation_y = float(p0["ry"])
            except (KeyError, TypeError, ValueError):
                return
            seen: set[int] = set()
            for d in m.get("drones", []):
                if not isinstance(d, dict):
                    continue
                try:
                    idx = int(d["i"])
                    seen.add(idx)
                    rep = self._replicas.get(idx)
                    if rep is not None:
                        rep.position = Vec3(float(d["x"]), float(d["y"]), float(d["z"]))
                        rep.rotation_y = float(d["ry"])
                except (KeyError, TypeError, ValueError):
                    continue
            for idx in list(self._replicas.keys()):
                if idx not in seen:
                    destroy(self._replicas[idx], delay=0)
                    del self._replicas[idx]
            st = m.get("story", {})
            if not isinstance(st, dict):
                st = {}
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
