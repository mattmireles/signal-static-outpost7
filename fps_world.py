"""
First-person walkaround on a baseplate with props, hostile drones, and a short text story.

Uses a small custom walker instead of FirstPersonController: the stock prefab
raycasts on spawn and can snap `y` to the ground hit in a way that fights
`origin_y`, leaving the camera clipped inside the baseplate (black frame).

Rendering: `lit_with_shadows_shader`. **Q** toggles **night** (only the camera lantern, thick fog,
short clip) vs **day** (sky texture, sun + soft ambient, light haze, long clip). Shadow maps stay off.
On macOS, **OpenGL 3.2 core** is requested by default (`gl-version 3 2`, ``FPS_GL_VERSION`` unset)
so GLSL shaders compile. **Shader errors** → try `FPS_GL_VERSION=41` or `FPS_GL_VERSION=33`.
Scene node fog is cleared.

Implementation lives in the `outpost` package; this file is the CLI entry point.

``loadPrcFileData`` / GL version must run before importing Ursina (otherwise macOS can stay
on a legacy GL profile and GLSL ``#version 130`` shaders fail to compile).
"""

from outpost.bootstrap import configure_panda_for_this_machine

configure_panda_for_this_machine()

from outpost.app import main

if __name__ == "__main__":
    main()
