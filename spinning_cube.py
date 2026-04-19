"""Spinning 3D cube rendered with matplotlib."""

from __future__ import annotations

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

# Unit cube centered at the origin
VERTICES = np.array(
    [
        [-1.0, -1.0, -1.0],
        [1.0, -1.0, -1.0],
        [1.0, 1.0, -1.0],
        [-1.0, 1.0, -1.0],
        [-1.0, -1.0, 1.0],
        [1.0, -1.0, 1.0],
        [1.0, 1.0, 1.0],
        [-1.0, 1.0, 1.0],
    ]
)

# Six faces (quads) as vertex indices
FACE_IDX = (
    [0, 1, 2, 3],
    [4, 5, 6, 7],
    [0, 1, 5, 4],
    [2, 3, 7, 6],
    [0, 3, 7, 4],
    [1, 2, 6, 5],
)

FACE_COLORS = (
    "#e74c3c",
    "#3498db",
    "#2ecc71",
    "#f39c12",
    "#9b59b6",
    "#1abc9c",
)


def rotation_x(angle: float) -> np.ndarray:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def rotation_y(angle: float) -> np.ndarray:
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def transform(vertices: np.ndarray, angle_x: float, angle_y: float) -> np.ndarray:
    r = rotation_y(angle_y) @ rotation_x(angle_x)
    return (r @ vertices.T).T


def main() -> None:
    fig = plt.figure(figsize=(7.0, 7.0), facecolor="#111111")
    ax = fig.add_subplot(111, projection="3d")
    ax.set_facecolor("#111111")
    ax.axis("off")

    lim = 1.85
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_zlim(-lim, lim)
    ax.set_box_aspect((1, 1, 1))

    collection = Poly3DCollection(
        [],
        facecolors=FACE_COLORS,
        edgecolor="#2c3e50",
        linewidths=0.8,
        alpha=0.95,
    )
    ax.add_collection3d(collection)

    tick = {"n": 0}

    def update(_frame: int) -> tuple:
        tick["n"] += 1
        t = tick["n"] * 0.035
        pts = transform(VERTICES, angle_x=t * 0.9, angle_y=t * 1.2)
        collection.set_verts([pts[list(idxs)] for idxs in FACE_IDX])
        return (collection,)

    update(0)

    ani = FuncAnimation(fig, update, interval=30, blit=False, cache_frame_data=False)
    fig.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
