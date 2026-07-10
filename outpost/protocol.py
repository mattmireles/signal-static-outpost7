"""LAN message validation."""

from fps_network import PROTOCOL_VERSION


def welcome_message_ok(msg: dict) -> tuple[bool, str]:
    """Validate host welcome before tearing down the join UI (avoids blank session on mismatch)."""
    if msg.get("type") != "welcome":
        return False, "expected welcome message"
    if int(msg.get("v", -1)) != PROTOCOL_VERSION:
        return False, f"protocol mismatch (game build v{PROTOCOL_VERSION}, host sent v{msg.get('v')})"
    try:
        float(msg["plate"])
        float(msg["props"])
    except (KeyError, TypeError, ValueError):
        return False, "invalid world parameters from host"
    drones = msg.get("drones")
    if not isinstance(drones, list):
        return False, "missing drone list from host"
    for row in drones:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            return False, "bad drone data from host"
    for key in ("p0", "p1"):
        p = msg.get(key)
        if not isinstance(p, (list, tuple)) or len(p) < 3:
            return False, f"missing spawn {key} from host"
    return True, ""
