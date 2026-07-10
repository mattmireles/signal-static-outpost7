"""Shared colors, copy, and paths (repo root = parent of this package)."""

from pathlib import Path

from ursina import color

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent

WHITE_NOISE_WAV = REPO_ROOT / "fps_white_noise_loop_soft.wav"

PALETTE = (
    color.hex("e74c3c"),
    color.hex("3498db"),
    color.hex("2ecc71"),
    color.hex("f39c12"),
    color.hex("9b59b6"),
    color.hex("1abc9c"),
)

# Baseplate / mega blocks use scale.x this high; raycasts usually hit them first, so shots must pass through.
SHOOT_SKIP_MIN_SCALE_X = 34.0

HUD_TEXT = color.rgb32(208, 198, 182)
HUD_MUTED = color.rgb32(168, 158, 145)
HUD_ACCENT = color.rgb32(255, 210, 155)
HUD_ALERT = color.rgb32(255, 130, 110)

STORY_FLAVOR = """Signal Static — Outpost 7

You surfaced behind the perimeter blind. The ziggurat relay is
singing on a band no manual ever named. The yard still runs its old
protocol in layers — drones, then security androids face-to-face,
then the Relay Main Computer (RMC) that names the frequency to the sky.
Safeties are gone everywhere."""

STORY_FLAVOR_VAULT = """Signal Static — The Vault Below

The hatch under the blind was never on any map — rust, concrete sweat,
and relay grease. Down here the same stack repeats in the dark: maintenance
drones, security units, and the vault's RMC — the throat that still routes
traffic for ears you can't see."""
