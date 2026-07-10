"""Main menu and LAN join flow."""

import traceback

from fps_network import DEFAULT_PORT, PROTOCOL_VERSION, LanClient, LanHost, guess_lan_ip

from ursina import Button, Entity, InputField, camera, color, destroy, invoke, mouse

from outpost.constants import HUD_ACCENT, HUD_ALERT, HUD_MUTED, HUD_TEXT
from outpost.protocol import welcome_message_ok
from outpost.sessions import (
    begin_client_session,
    begin_host_session,
    begin_practice,
    begin_singleplayer_story,
)
from outpost.ui import game_text


class MainMenuRoot(Entity):
    """Boot menu: story, practice, LAN host / join."""

    def __init__(self, plate_radius: float, prop_scale: float, **kwargs) -> None:
        # Parent entire menu under self so destroy(self) removes buttons/text; do not parent ui_root
        # directly to camera.ui or it survives after MainMenuRoot is destroyed.
        super().__init__(parent=camera.ui, **kwargs)
        self.plate_radius = plate_radius
        self.prop_scale = prop_scale
        self.state = "menu"
        self.lan_h: LanHost | None = None
        self.lan_c: LanClient | None = None
        self.ip_field: InputField | None = None
        self.ui_root = Entity(parent=self)
        mouse.locked = False
        self._build_main_panel()

    def _clear_panel(self) -> None:
        destroy(self.ui_root, delay=0)
        self.ui_root = Entity(parent=self)

    def _build_main_panel(self) -> None:
        self._clear_panel()
        self.state = "menu"
        game_text(
            parent=self.ui_root,
            text="Signal Static — Outpost 7",
            position=(0, 0.4),
            origin=(0, 0),
            scale=1.25,
            color=HUD_ACCENT,
        )
        game_text(
            parent=self.ui_root,
            text="Choose a mode",
            position=(0, 0.28),
            origin=(0, 0),
            scale=0.9,
            color=HUD_MUTED,
        )
        dy = 0.14
        y0 = 0.12
        Button(
            parent=self.ui_root,
            text="Single player — Story: yard then vault",
            scale=(0.42, 0.052),
            position=(0, y0),
            color=color.rgb32(38, 44, 54),
            highlight_color=color.rgb32(52, 60, 74),
            on_click=lambda: self._go_story(),
        )
        Button(
            parent=self.ui_root,
            text="Single player — Vault only (Act II)",
            scale=(0.42, 0.052),
            position=(0, y0 - dy),
            color=color.rgb32(38, 44, 54),
            highlight_color=color.rgb32(52, 60, 74),
            on_click=lambda: self._go_vault(),
        )
        Button(
            parent=self.ui_root,
            text="Practice range (no drones, shoot crates)",
            scale=(0.42, 0.052),
            position=(0, y0 - 2 * dy),
            color=color.rgb32(38, 44, 54),
            highlight_color=color.rgb32(52, 60, 74),
            on_click=lambda: self._go_practice(),
        )
        Button(
            parent=self.ui_root,
            text="LAN — Host game (this PC)",
            scale=(0.42, 0.052),
            position=(0, y0 - 3 * dy),
            color=color.rgb32(48, 42, 38),
            highlight_color=color.rgb32(62, 54, 48),
            on_click=lambda: self._go_host_wait(),
        )
        Button(
            parent=self.ui_root,
            text="LAN — Join game",
            scale=(0.42, 0.052),
            position=(0, y0 - 4 * dy),
            color=color.rgb32(38, 44, 54),
            highlight_color=color.rgb32(52, 60, 74),
            on_click=lambda: self._go_join_panel(),
        )
        game_text(
            parent=self.ui_root,
            text="See HOSTING.md on this machine for a step-by-step Wi-Fi guide.",
            position=(0, -0.38),
            origin=(0, 0),
            scale=0.65,
            color=HUD_MUTED,
        )

    def _go_story(self) -> None:
        pr, ps = self.plate_radius, self.prop_scale
        destroy(self, delay=0)
        invoke(lambda: begin_singleplayer_story(pr, ps, chain_vault_after_yard=True), delay=0.02)

    def _go_vault(self) -> None:
        pr, ps = self.plate_radius, self.prop_scale
        destroy(self, delay=0)
        invoke(lambda: begin_singleplayer_story(pr, ps, act="vault"), delay=0.02)

    def _go_practice(self) -> None:
        pr, ps = self.plate_radius, self.prop_scale
        destroy(self, delay=0)
        invoke(begin_practice, pr, ps, delay=0.02)

    def _go_host_wait(self) -> None:
        self._clear_panel()
        self.state = "wait_host"
        self.lan_h = LanHost(DEFAULT_PORT)
        ip = guess_lan_ip()
        game_text(
            parent=self.ui_root,
            text="Hosting — waiting for a joiner",
            position=(0, 0.32),
            origin=(0, 0),
            scale=1.05,
            color=HUD_ACCENT,
        )
        game_text(
            parent=self.ui_root,
            text=f"Port {DEFAULT_PORT}\nYour LAN IP (give to friend): {ip}",
            position=(0, 0.14),
            origin=(0, 0),
            scale=0.85,
            color=HUD_TEXT,
        )
        game_text(
            parent=self.ui_root,
            text="Friend runs the game, Join, types this IP.\nWhen they connect, the match loads.",
            position=(0, -0.08),
            origin=(0, 0),
            scale=0.72,
            color=HUD_MUTED,
        )

    def _recover_from_join_failure(self) -> None:
        if self.lan_c is not None:
            try:
                self.lan_c.close()
            except OSError:
                pass
            self.lan_c = None
        self._build_main_panel()

    def _join_failure_banner(self, message: str) -> None:
        game_text(
            parent=self.ui_root,
            text=message,
            position=(0, -0.12),
            origin=(0, 0),
            scale=0.62,
            color=HUD_ALERT,
        )
        Button(
            parent=self.ui_root,
            text="Back to menu",
            scale=(0.28, 0.05),
            position=(0, -0.28),
            color=color.rgb32(38, 44, 54),
            highlight_color=color.rgb32(52, 60, 74),
            on_click=self._recover_from_join_failure,
        )

    def _go_join_panel(self) -> None:
        self._clear_panel()
        self.state = "join_form"
        game_text(
            parent=self.ui_root,
            text="Join LAN host",
            position=(0, 0.28),
            origin=(0, 0),
            scale=1.05,
            color=HUD_ACCENT,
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
            color=color.rgb32(38, 44, 54),
            highlight_color=color.rgb32(52, 60, 74),
            on_click=lambda: self._try_join(),
        )
        Button(
            parent=self.ui_root,
            text="Back",
            scale=(0.22, 0.05),
            position=(0.14, -0.08),
            color=color.rgb32(48, 42, 38),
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
            game_text(
                parent=self.ui_root,
                text="Could not connect. Check IP, firewall, and that host is waiting.",
                position=(0, -0.22),
                origin=(0, 0),
                scale=0.65,
                color=HUD_ALERT,
            )
            return
        self.lan_c.send({"type": "hello", "v": PROTOCOL_VERSION})
        self._clear_panel()
        self.state = "wait_client"
        game_text(
            parent=self.ui_root,
            text="Connected — waiting for welcome from host...",
            position=(0, 0.1),
            origin=(0, 0),
            scale=0.85,
            color=HUD_TEXT,
        )

    def update(self) -> None:
        if self.state == "wait_host" and self.lan_h is not None:
            self.lan_h.poll_accept()
            for m in self.lan_h.poll_incoming():
                if m.get("type") == "hello" and int(m.get("v", -1)) == PROTOCOL_VERSION:
                    lan, pr, ps = self.lan_h, self.plate_radius, self.prop_scale
                    destroy(self, delay=0)
                    invoke(begin_host_session, lan, pr, ps, delay=0.02)
                    return
        elif self.state == "wait_client" and self.lan_c is not None:
            msgs = self.lan_c.poll_incoming()
            if any(x.get("type") == "_disconnect" for x in msgs):
                if self.lan_c is not None:
                    self.lan_c.close()
                    self.lan_c = None
                self._join_failure_banner(
                    "Host disconnected before the match started.\n"
                    "Check firewall and that the host is still waiting."
                )
                return
            for i, m in enumerate(msgs):
                if m.get("type") != "welcome":
                    continue
                ok, reason = welcome_message_ok(m)
                if not ok:
                    if self.lan_c is not None:
                        self.lan_c.close()
                        self.lan_c = None
                    self._join_failure_banner(f"{reason}\nSame game version on both PCs?")
                    return
                plate_r = self.plate_radius
                prop_s = self.prop_scale
                lan = self.lan_c
                pending = msgs[i + 1 :]
                welcome_msg = m
                destroy(self, delay=0)

                def _start_client() -> None:
                    try:
                        begin_client_session(lan, welcome_msg, pending_net=pending)
                    except Exception:
                        traceback.print_exc()
                        try:
                            lan.close()
                        except OSError:
                            pass
                        MainMenuRoot(plate_radius=plate_r, prop_scale=prop_s)

                invoke(_start_client, delay=0.02)
                return
