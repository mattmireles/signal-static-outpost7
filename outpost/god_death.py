"""Post-death vignette: spinning cube + stepped dialogue (voice-of-God tone)."""

from __future__ import annotations

from ursina import Entity, camera, invoke, time
from ursina.shaders.unlit_shader import unlit_shader

from outpost.constants import HUD_ACCENT
from outpost.ui import game_text


class GodDeathSequence(Entity):
    """Floating cube in front of the camera with timed dialogue lines."""

    _LINES = (
        "So.",
        "That frequency was never yours to finish.",
        "Close this window when you are ready to leave the threshold.",
        "Run the game again: python fps_world.py ... and walk once more.",
        "Or stay. The relay does not hurry.",
    )

    def __init__(self) -> None:
        super().__init__()
        self._idx = 0

        self.cube = Entity(
            parent=camera,
            model="cube",
            color=HUD_ACCENT,
            scale=(0.44, 0.44, 0.44),
            position=(0, 0.34, 1.92),
            shader=unlit_shader,
        )

        self.dialogue = game_text(
            parent=camera.ui,
            text="",
            position=(0, -0.24),
            origin=(0, 0),
            scale=0.82,
            color=HUD_ACCENT,
            wordwrap=52,
        )

        self._advance_line()

    def _advance_line(self) -> None:
        if self._idx >= len(self._LINES):
            return
        self.dialogue.text = self._LINES[self._idx]
        self._idx += 1
        if self._idx < len(self._LINES):
            invoke(self._advance_line, delay=2.65)

    def update(self) -> None:
        if not self.cube:
            return
        self.cube.rotation_y += 72 * time.dt
        self.cube.rotation_x += 28 * time.dt
