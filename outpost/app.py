"""Application entry."""

import platform

from ursina import Ursina, Vec2, color, scene, window

from outpost.bootstrap import compile_presentation_shaders, configure_panda_for_this_machine
from outpost.menu import MainMenuRoot


def main() -> None:
    configure_panda_for_this_machine()

    app = Ursina(
        title="Signal Static — Outpost 7",
        borderless=False,
        fullscreen=False,
        vsync=True,
        development_mode=False,
        editor_ui_enabled=False,
    )
    compile_presentation_shaders()
    # Visible menu backdrop (pure black reads as “dead”; keep dark slate, not RGB 0)
    window.color = color.rgb32(42, 46, 58)
    if platform.system() != "Darwin":
        window.size = Vec2(1280, 720)
    scene.clearFog()

    plate_radius = 26.0
    prop_scale = 0.72 if platform.system() == "Darwin" and platform.machine() == "arm64" else 1.0
    MainMenuRoot(plate_radius=plate_radius, prop_scale=prop_scale)

    app.run()
