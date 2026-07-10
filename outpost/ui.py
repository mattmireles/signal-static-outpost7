"""Ursina UI helpers (Text + shader quirks on Ursina 8+)."""

from ursina import Text
from ursina.shaders.text_shader import text_shader


def game_text(**kwargs) -> Text:
    """Force text_shader last so Entity.default_shader (lit) cannot break Text.shader_setter.

    Ursina's ``wordwrap`` setter reads ``raw_text``; that only exists after ``text`` has been assigned
    through the property (empty string may skip init depending on ctor order).
    """
    text_shader.compile()
    ww = kwargs.pop("wordwrap", None)
    t = Text(**kwargs, shader=text_shader)
    if not hasattr(t, "raw_text"):
        t.text = ""
    if ww is not None:
        t.wordwrap = ww
    return t
