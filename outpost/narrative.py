"""On-screen story, objectives, and game-over state."""

from __future__ import annotations

from typing import Callable

from ursina import camera, invoke, mouse

from outpost.constants import HUD_ACCENT, HUD_ALERT, HUD_MUTED, HUD_TEXT, STORY_FLAVOR
from outpost.god_death import GodDeathSequence
from outpost.ui import game_text


class StoryNarrator:
    """On-screen fiction, objectives, and end state (not an Entity — avoids extra scene nodes)."""

    def __init__(
        self,
        walker: "SimpleWalker",
        *,
        story_blurb: str | None = None,
        level_key: str = "yard",
        on_clear_yard_then_vault: Callable[[], None] | None = None,
    ) -> None:
        self.walker = walker
        self.level_key = level_key
        self._on_clear_yard_then_vault = on_clear_yard_then_vault
        self.enemies_total = 0
        self.enemies_killed = 0
        self._phase_title = ""
        self._phase_cleared_cb: Callable[[], None] | None = None
        self.phase = "play"
        self.mode = "story"
        self.practice_total = 0
        self.practice_destroyed = 0
        self.mp_client = False

        blurb = story_blurb if story_blurb is not None else STORY_FLAVOR
        self.story_blurb = game_text(
            parent=camera.ui,
            text=blurb,
            position=(-0.88, 0.36),
            scale=0.82,
            color=HUD_MUTED,
            wordwrap=40,
        )
        self.objective = game_text(
            parent=camera.ui,
            text="",
            position=(-0.88, -0.32),
            scale=0.98,
            color=HUD_ACCENT,
            wordwrap=38,
        )
        self.hp_label = game_text(
            parent=camera.ui,
            text="",
            position=(0.62, -0.42),
            scale=1.0,
            color=HUD_TEXT,
            wordwrap=28,
        )
        self.end_banner = game_text(
            parent=camera.ui,
            text="",
            position=(0, 0.02),
            origin=(0, 0),
            scale=1.08,
            color=HUD_TEXT,
            visible=False,
            wordwrap=52,
        )
        self._god_death: GodDeathSequence | None = None

    def begin_phase(self, title: str, quota: int, when_cleared: Callable[[], None]) -> None:
        """Story acts use sequential phases (drones → androids → RMC); each phase has its own quota."""
        self.enemies_killed = 0
        self.enemies_total = quota
        self._phase_title = title
        self._phase_cleared_cb = when_cleared
        self._refresh_objective()

    def set_enemy_quota(self, n: int) -> None:
        """LAN / legacy single-line objective (drones only)."""
        self.enemies_total = n
        self.enemies_killed = 0
        self._phase_title = "Eliminate maintenance drones"
        self._phase_cleared_cb = None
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
        if self.enemies_killed < self.enemies_total:
            return
        cb = self._phase_cleared_cb
        self._phase_cleared_cb = None
        if cb is not None:
            cb()
        else:
            self._win()

    def _refresh_objective(self) -> None:
        if self.mode == "practice":
            return
        if self._phase_title:
            self.objective.text = f"{self._phase_title}\n{self.enemies_killed} / {self.enemies_total}"
        else:
            self.objective.text = (
                f"Eliminate maintenance drones: {self.enemies_killed} / {self.enemies_total}"
            )

    def refresh_hp(self) -> None:
        w = self.walker
        inv = " · INV" if getattr(w, "invincible", False) else ""
        self.hp_label.text = f"Vitals {max(0, int(w.hp))} / {int(w.hp_max)}{inv}"
        if w.hp < 28:
            self.hp_label.color = HUD_ALERT
        elif w.hp < 55:
            self.hp_label.color = HUD_ACCENT
        else:
            self.hp_label.color = HUD_TEXT

    def _win(self) -> None:
        self.phase = "won"
        if (
            self.level_key == "yard"
            and self._on_clear_yard_then_vault is not None
            and self.mode == "story"
        ):
            self.end_banner.text = (
                "Relay quiet. The borrowed frequency lets go.\n\n"
                "The hatch accepts you. Loading Act II — the vault…"
            )
            self.end_banner.visible = True
            self.end_banner.color = HUD_TEXT
            mouse.locked = False
            invoke(self._on_clear_yard_then_vault, delay=2.75)
            return

        if self.level_key == "vault":
            self.end_banner.text = (
                "RMC offline. The vault goes dark — routing tables fall through to silence.\n"
                "Whatever used this shaft as an ear is blind again — for now."
            )
        else:
            self.end_banner.text = (
                "Relay quiet. The borrowed frequency lets go.\nWhatever was listening has no choir now — only you."
            )
        self.end_banner.visible = True
        self.end_banner.color = HUD_TEXT

    def on_player_death(self) -> None:
        if self.phase != "play":
            return
        self.phase = "lost"
        self.story_blurb.visible = False
        self.objective.visible = False
        self.hp_label.visible = False
        self.end_banner.visible = False

        def _spawn_god() -> None:
            self._god_death = GodDeathSequence()

        invoke(_spawn_god, delay=2.0)
