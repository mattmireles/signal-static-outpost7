"""Small helpers."""

from ursina import Entity


def entity_with_take_damage(ent: Entity | None, max_depth: int = 12):
    """Raycasts often hit a child mesh; walk parents to find damageable entity."""
    e = ent
    for _ in range(max_depth):
        if e is None:
            return None
        td = getattr(e, "take_damage", None)
        if callable(td):
            return e
        e = getattr(e, "parent", None)
    return None
