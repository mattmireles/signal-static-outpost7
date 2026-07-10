# Signal Static — Outpost 7

A small **first-person** game built with **[Ursina](https://www.ursinaengine.org/)** (Python / Panda3D). You explore outpost geometry, fight **drones**, **security androids**, and a stationary **Relay Main Computer (RMC)** boss each act, and read a short **science-fiction** vignette delivered as on-screen text. Game logic lives in the `outpost` package; **`fps_world.py`** is the command-line entry point.

## Quick start

```bash
pip install -r requirements.txt
python fps_world.py
```

- **Python 3.12+** is recommended for Ursina 8.x (see `requirements.txt` for older Python).
- On **macOS**, if the window is blank or shaders fail in the terminal, try `FPS_GL_VERSION=41` or `33` before launching.

## How the project is organized

| Piece | Role |
|--------|------|
| `fps_world.py` | Launches the app; notes on rendering and env vars in its module docstring. |
| `outpost/app.py` | Creates the Ursina window, sets fog/window defaults, shows the **main menu**. |
| `outpost/menu.py` | Menu buttons: story campaign, vault-only, practice, LAN host/join. |
| `outpost/sessions.py` | Builds levels, spawns the player (`SimpleWalker`), drones, audio bed, and wires story UI. |
| `outpost/scene.py` | **Act I — yard**: open plate, props, stairs, ziggurat stack. **Act II — vault**: enclosed room, relay coil, tighter layout. |
| `outpost/entities.py` | Player movement, shooting (raycasts), **drone / Security Android AI**, **RMC boss** suppression fire, lights/day-night. |
| `outpost/narrative.py` | HUD copy, objectives, win/lose banners, optional **yard → vault** handoff. |
| `outpost/audio.py` | Procedural / cached white-noise loop for ambience. |
| `fps_network.py` | TCP LAN helpers; default port **37000**. |

Rendering uses **`lit_with_shadows_shader`** with **fog** tuned per day/night. The player uses a **custom walker** instead of Ursina’s default first-person controller so the camera stays correctly above the ground.

---

## Story

The fiction is **diegetic UI**: intro blurbs and end banners, not cutscenes.

**Act I — The yard (Outpost 7)**  
You arrive past a **perimeter blind** toward a **ziggurat relay** on an unnamed band. Combat runs in **three phases**: maintenance **drones**, **security androids** (close-range, face-to-face pressure), then the yard’s **Relay Main Computer (RMC)** — the machine that binds the signal.

**Act II — The vault**  
After the yard act completes, the campaign continues **underground** (or start **Vault only**). The same **three-phase ladder** repeats in the enclosed relay chamber: drones, androids, then the vault **RMC**.

**End states**  
- Finish **all three phases** of an act (destroy the RMC) to see that act’s **victory** banner.  
- **Story: yard → vault**: clearing Act I (including the yard RMC) **automatically loads Act II** after a short pause.  
- **Vault only** skips Act I and starts in the vault with the same phased structure.  
- **LAN** is unchanged: **yard** layout, **five drones only** (no phases / androids / RMC); host simulates drones (see `HOSTING.md`).

---

## Gameplay

### Controls

- **W A S D** — move  
- **Mouse** — look (cursor locked in play)  
- **Space** — jump  
- **Left mouse** — shoot (raycast; repeated hits damage enemies and the RMC)  
- **Q** — toggle **day** (sun, sky, longer view distance) vs **night** (handheld-style light, heavier fog, shorter clip)  
- **Esc** — unlock mouse  

A control reminder is drawn on the HUD when a session starts.

### Objectives and rules

Each **story act** has **three phases** (HUD shows phase name and **kills / quota**):

1. **Phase 1 — Maintenance drones** (three drones).  
2. **Phase 2 — Security androids** (two units): taller, faster closing distance, heavier shots — built for **face-to-face** fights.  
3. **Phase 3 — RMC** (one boss): **Relay Main Computer** — stationary rack with **high HP** and periodic suppression fire until destroyed.

- **Vitals**: **100 HP**; HUD tints when low. Enemies shoot on a cadence when you’re in range and they have line of sight (RMC always checks range toward you).  
- **Practice**: Same **yard** map, **no combat units**. Shoot destructible **crates** until the quota clears.

### Modes (main menu)

1. **Single player — Story: yard → vault** — Full campaign: Act I, then automatic transition to Act II after you win the yard.  
2. **Single player — Vault only (Act II)** — Start in the enclosed vault with vault story text.  
3. **Practice range** — Yard, crates only.  
4. **LAN — Host / Join** — Two players on the same Wi‑Fi; host runs drone AI. Details: **`HOSTING.md`**.

### Win / lose / exiting

- **Win**: You complete **phase 3** by destroying the **RMC** (and all prior enemies in that act).  
- **Lose**: Vitals reach zero — game over text explains that this is intentional, not a crash; restart the run or close the window.  
- After a win in **practice**, the game tells you to restart to use the menu again (there is no in-game return to the menu except by restarting the app).

---

## Ambient audio

If `fps_white_noise_loop_soft.wav` is missing or tiny, the game **generates** a short loop on first run for the **SmoothRandomNoiseBed** (volume drifts slightly over time).

---

## Further reading

- **`HOSTING.md`** — Step-by-step LAN setup (firewall, IP, join flow).
