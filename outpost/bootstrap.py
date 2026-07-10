"""Panda3D / Ursina startup configuration.

Do not import Ursina at module import time: it must load *after* `configure_panda_for_this_machine`
so `loadPrcFileData` (e.g. gl-version) takes effect before the GL context is created.
"""

import os
import platform


def configure_panda_for_this_machine() -> None:
    """Panda3D boot config: texture vars; optional macOS GL core via FPS_GL_VERSION (41 or 33)."""
    from panda3d.core import loadPrcFileData

    loadPrcFileData("", "textures-auto-power-2 false")
    loadPrcFileData("", "textures-power-2 none")
    if platform.system() == "Darwin":
        raw = os.environ.get("FPS_GL_VERSION")
        # Must run before Ursina / ShowBase: Panda manual uses ``gl-version 3 2`` on macOS so
        # GLSL 1.30+ / 3.30 shaders compile (Apple legacy profile rejects #version 130 otherwise).
        # Still errors? Try FPS_GL_VERSION=41, 33, or off (last may break lit shaders).
        if raw is None or str(raw).strip() == "":
            loadPrcFileData("", "gl-version 3 2")
        else:
            gl = str(raw).strip().lower()
            if gl not in ("off", "0", "none", "false", "no"):
                if gl in ("33", "3", "3.3"):
                    loadPrcFileData("", "gl-version 3 3")
                elif gl in ("32", "3.2"):
                    loadPrcFileData("", "gl-version 3 2")
                elif gl in ("41", "4", "4.1"):
                    loadPrcFileData("", "gl-version 4 1")
    if platform.system() == "Darwin" and os.environ.get("FPS_PANDA_EXPERIMENTAL", "").lower() in (
        "1",
        "true",
        "yes",
    ):
        loadPrcFileData("", "threading-model Cull/Draw")


def compile_presentation_shaders() -> None:
    """After ShowBase exists — needed so Entity(...) can use unlit_shader (has _shader)."""
    from ursina.shaders.lit_with_shadows_shader import lit_with_shadows_shader
    from ursina.shaders.text_shader import text_shader
    from ursina.shaders.unlit_shader import unlit_shader

    unlit_shader.compile()
    lit_with_shadows_shader.compile()
    text_shader.compile()
