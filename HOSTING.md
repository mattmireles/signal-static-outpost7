# LAN multiplayer — step-by-step (Signal Static / `fps_world.py`)

This build uses **TCP** on your **local Wi‑Fi** (same router). One computer is the **host** (runs drone AI); the other **joins** with the host’s **LAN IP**.

## What you need

- Two computers on the **same Wi‑Fi** (not guest/isolated networks if you can avoid them).
- **Python 3** with dependencies installed (`pip install -r requirements.txt`).
- The game folder available on **both** machines (copy the project or share it).

## 1. Install on both PCs

On **each** computer, in the project folder:

```bash
pip install -r requirements.txt
```

### macOS: shaders / black window

By default **no** GL version is forced (fewer blank-frame issues). If the log shows GLSL errors, try `FPS_GL_VERSION=41` or `33`. The level starts in **day** mode so you can see the world; press **Q** for night.

## 2. Find the host’s LAN IP

On the computer that will **Host**:

- **macOS**: System Settings → Network → Wi‑Fi → Details → IP address  
  (often `192.168.x.x` or `10.0.x.x`)
- **Windows**: `ipconfig` in Command Prompt → “IPv4 Address” under Wi‑Fi

The menu’s **Host** screen also shows a **guess** via `guess_lan_ip()` — use that if it matches what the router shows.

**Do not** use a “public” IP from a website unless you know you’re doing port forwarding; on a normal home LAN you want the **private** address above.

## 3. Host starts first

1. Run: `python fps_world.py`
2. Click **LAN — Host game (this PC)**.
3. Leave this window open on **“Waiting for a joiner”**.
4. Note the **port** (default **37000**) and the **IP** shown.

## 4. Allow the firewall (host only)

The **host** must accept **inbound** TCP on the port (default **37000**).

- **macOS**: when Python first listens, allow incoming connections if prompted; or add Python under Firewall Options.
- **Windows**: allow **Python** (or “Private networks”) when Windows Defender Firewall asks.

If the client always times out, the firewall is the first thing to check.

## 5. Client joins

On the **second** computer:

1. Run: `python fps_world.py`
2. Click **LAN — Join game**.
3. Type the host’s **LAN IP** (e.g. `192.168.1.42`), not the host’s name unless your network resolves it.
4. Click **Connect**.

When it works, both load the same yard: **Player 1** is the host, **Player 2** is the joiner. Drones are **simulated on the host**; the client sees **copies** of drone positions updated over the network.

## 6. If it fails

| Symptom | Things to try |
|--------|----------------|
| Connection timeout | Confirm IP, same Wi‑Fi, host is on waiting screen, firewall on **host** |
| Immediate disconnect | VPN off; try `127.0.0.1` only for **same-machine** test |
| Guest Wi‑Fi | Some routers block device-to-device; use main LAN or hotspot |

## 7. Modes in the menu

- **Single player** — original story + drones.
- **Practice range** — same map, **no drones**, shoot destructible crates.
- **LAN Host / Join** — two players, PvPvE–lite: you can shoot each other’s **buddy** avatars; drones chase **whichever player is closer** on the host.

## Limitations (this prototype)

- **No** dedicated server process; host must run the game.
- **No** prediction/rollback; LAN should still feel OK; long Wi‑Fi paths may jitter.
- **Restart the app** to return to the menu after a match (end banners mention this).

For source-level details, see `fps_network.py` (wire format) and `LanGameBridge` in `fps_world.py`.
