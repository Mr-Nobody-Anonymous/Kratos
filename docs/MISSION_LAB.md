# Kratos Mission Lab (grid and Planning Lab foundations)

A dependency-free Python 3.10+ source workbench and **isolated 2D mission simulator**. All 20 vendor trees are preserved. The default workbench reads vendor source artifacts without importing arbitrary vendor code. Integration Lab separately adds a hash-pinned opt-in civil runner and optional simulator drivers. It needs no API keys, ROS installation, GPU, or model download for its own simulation loop.

> **Current extension:** see [Integration Lab 0.5](INTEGRATIONS.md) for persistent shared-grid fleets, sidecars, roles, local AI, lidar, teaching policies, batch workers, backups and deployment recipes. That guide's capability/evidence matrix supersedes the historical remaining-work table below. Native runtimes and hardware safety remain unverified/unsupported.

## Planning Lab 0.4

See **[research notes and new feature reference](RESEARCH_AND_PLANNING.md)** for occupancy-map import/export, configurable obstacle clearance, shared-grid multi-robot scheduling, schedule validation/playback, run analytics, CSV/JSON downloads and mission cloning. The new Planning Lab is an offline point-agent experiment, not physical swarm coordination. All earlier features below remain available.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate               # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e .
kratos doctor
kratos serve --host 0.0.0.0 --port 8080
```

Open the printed URL including `#token=...`. For an Arena preview, open the preview URL and paste the printed token into the connection form, or append the same fragment to that HTTPS URL. Browser requests use relative URLs. Unless an operator supplies a bootstrap token, the token is generated per server process; treat it as access to your local workbench. It is kept in tab session storage, not sent to third parties, and removed from the URL after loading. Use HTTPS on remote networks; HTTP is appropriate only for trusted local development.

### Dashboard

- **Mission simulator:** edit obstacles, start position and waypoints; validate before queuing; inspect the full A* route and battery estimate; start, pause, resume and abort.
- **Dynamic replanning:** pause a running mission and click an obstacle cell. The API validates the revised map, checks a return route, and logs a new route without moving the robot. Invalid revisions leave the mission unchanged. Resume explicitly.
- **Compare speeds:** compare distance, simulated duration and battery estimates at 0.5, 1 and 2 m/s without creating runs.
- **Analyze all 20 projects:** build a dossier from every existing source inspector, the SMART-LLM capability catalog, MAVSDK function catalog and Panopticon scenario summary. This is source analysis, not execution of those frameworks.
- **Source workbench:** dependency-presence probes, source discovery, bounded excerpts with Python symbols, per-project source inspectors and manual setup guidance for every vendor project.
- **Runs & replay:** select a stored run, page through events, and load historical snapshots. Replay does not change a live mission.
- **Stop all simulations:** aborts all active/queued built-in runs. **Not a hardware emergency stop.**

The UI reports accelerated playback honestly: one grid cell is one meter; elapsed time follows requested velocity, while dashboard wall-clock playback advances approximately every 150 ms. The map uses ENU-style grid coordinates: x increases right, y increases up. All missions use `grid_enu_m`, never latitude/longitude.

## Historical 0.4 five-phase baseline (see 0.5 extension above)

| Area | Implemented | Still requires separate integration/validation |
|---|---|---|
| 1. Trustworthy status | `doctor`, dependency versions/presence, missing catalog paths, explicit unverified build/connection/compatibility fields, source-only execution labels | Complete per-project dependency/OS compatibility matrices and upstream build verification |
| 2. End-to-end simulation | Native isolated grid backend: validated mission → A* route → movement → telemetry → completion/return/failure → persistent events | PX4/Gazebo, ArduPilot, AirSim and ROS/Nav2 execution adapters; hardware access is intentionally unavailable |
| 3. Mission runtime | Typed mission model, queued/running/paused/completed/aborted/failed states, SQLite persistence, restart-to-paused recovery, bounded stepping, dynamic obstacle replanning, historical replay, independent runs | Real transport acknowledgments, external telemetry watchdogs, shared-world multi-robot collision avoidance |
| 4. Safety | Backend/action allowlists, bounds and finite-number checks, obstacle/geofence validation, battery reserve guard, explicit start/resume, API token, origin/host checks, read-only source boundary, no shell execution, simulation stop-all | Authenticated multi-operator hardware approvals, flight certification, external E-stop, physical safety testing |
| 5. Intelligence and UI | Editable map/dashboard, reviewed deterministic intent templates, plan benchmarks, all-project source dossier, existing heuristic capability team selection, CLI/HTTP/MCP access | General language understanding/LLM provider integration, perception/sensor fusion, trained neural controllers, distributed rollouts |

**Do not interpret coverage of these areas as completion of all upstream integrations.** A source-present or dependency-present result is not a claim that the upstream application builds or runs. In the 0.4 baseline only `builtin_grid` executed missions. The separate 0.5 extension adds `builtin_fleet` and reviewed optional sidecar dispatch; legacy `approved=True` still cannot enable hardware. Vendor programs launched independently are outside the wrapper's safety boundary.

## CLI recipes

All stateful operations share `~/.kratos/missions.sqlite3` by default. Set `KRATOS_DATA_DIR` or use `--data-dir PATH` **before** the subcommand. Data is not committed. Use one dashboard/controller per data directory; event updates detect and reject conflicting writes, but multiple controllers are not a supported deployment.

```bash
kratos --version
kratos catalog
kratos tools
kratos doctor

# Every bundled repo gets these read-only actions:
kratos invoke --tool mavsdk_drone_agent --action inspect
kratos invoke --tool mavsdk_drone_agent --action health
kratos invoke --tool mavsdk_drone_agent --action recipe
kratos invoke --tool mavsdk_drone_agent --action files --args '{"query":"takeoff"}'
kratos invoke --tool droneswarm_neural_head --action source \
  --args '{"path":"drone_swarm_gpt/main.py","start":1,"lines":80}'

# All-project source dossier; this consults all 20 inspectors without launching them.
kratos op dossier --args '{"text":"Inspect a warehouse and return to base"}'

# Explicitly labeled language template for review; does not queue or start anything.
kratos op intent --args '{"text":"Survey the warehouse perimeter"}'

# Validate and queue the checked-in example. --file contains OPERATION arguments.
kratos op preview --file examples/warehouse-mission.json
kratos op create --file examples/warehouse-mission.json
# Copy the returned id into subsequent commands:
kratos op control --args '{"id":"YOUR_MISSION_ID","action":"start"}'
kratos op step --args '{"id":"YOUR_MISSION_ID","count":100}'
kratos op mission --args '{"id":"YOUR_MISSION_ID"}'
kratos op events --args '{"id":"YOUR_MISSION_ID","after":0,"limit":100}'
kratos op replay --args '{"id":"YOUR_MISSION_ID","sequence":3}'
kratos op emergency_stop

# Replan a paused mission with a revised list of blocked cells:
kratos op control --args '{"id":"YOUR_MISSION_ID","action":"pause"}'
kratos op replan --args '{"id":"YOUR_MISSION_ID","obstacles":[[5,5],[5,6]]}'
kratos op control --args '{"id":"YOUR_MISSION_ID","action":"resume"}'
```

Without the dashboard worker, CLI/MCP missions advance **only** when `step` is called. The dashboard automatically advances running missions. On dashboard startup, previously running missions are paused, never automatically restarted. `start` is valid only from queued; `resume` only from paused; terminal missions cannot resume. Create a new run to repeat a mission.

### Mission schema and limits

```json
{
  "spec": {
    "name": "Warehouse inspection",
    "backend": "builtin_grid",
    "frame": "grid_enu_m",
    "width": 20,
    "height": 16,
    "start": [1, 1],
    "waypoints": [[16, 12], [1, 1]],
    "obstacles": [[9, 3], [9, 4], [9, 5]],
    "battery": 100,
    "reserve": 15,
    "velocity_mps": 1
  }
}
```

- Optional `clearance_cells`: integer 0–3 (default 0); square static-obstacle inflation and boundary exclusion. Start, route and goals must remain outside these zones. This is not a robot footprint or Nav2 cost-decay model.
- Dimensions: integer 2–64; coordinates must be integer, in-bounds and outside obstacles.
- One to 32 ordered waypoints, at most 4096 obstacle entries and 4096 movement steps per route.
- Battery: 1–100%; configured reserve: 5–50%; velocity: 0.1–2 m/s.
- At most 16 active/queued/paused missions per data directory. These are **independent simulation worlds**, not a coordinated physical swarm.
- Battery consumption is a deliberately simple **0.35 percentage points/meter**, not a flight energy model. The return guard includes the shortest return path and reserve. If initial battery is already below reserve, the robot can stay home and finish with `returned_to_base`.
- Four-neighbor A* minimizes grid distance and respects every blocked cell; it does not model robot footprint, acceleration, wind, terrain, dynamic external actors, or 3D physics.
- HTTP/MCP requests are bounded to 128 KB. Source excerpts: 1 MB maximum file, 200 lines maximum. File discovery is bounded; narrow the query if truncated.
- Events have monotonically increasing sequence numbers. `events` returns bounded pages; routine snapshots omit repeated static map/route data. `replay` hydrates a complete snapshot using the latest preceding route revision.
- Local SQLite data and the token are **not** a multi-tenant identity/authorization or tamper-proof audit system. There is no automatic retention policy; monitor disk usage and archive old databases when the service is stopped.

## HTTP and MCP

The public GET endpoints are `/`, `/app.js`, `/style.css`, and `/health`. All data access uses authenticated `POST /api/rpc`:

```http
Authorization: Bearer SERVER_TOKEN
Content-Type: application/json

{"operation":"preview","arguments":{"spec":{"waypoints":[[5,5]]}}}
```

The UI never invokes a shell or dynamically imports source files. API calls are dispatched through a fixed operation allowlist. Cross-origin requests are rejected and CORS is not enabled. Hostnames are restricted to local bindings and Arena's `*.e2b.app` preview hosts. Do not publish this development server as a public multi-user service without a production reverse proxy and appropriate access controls.

`kratos mcp` exposes the 20 original repository tools, the existing `kratos_plan_mission` / `kratos_build_cop` reports, and all workbench/runtime operations as `kratos_OPERATION`. Send line-delimited JSON-RPC 2.0 over stdin/stdout. Malformed requests and unknown tools receive JSON-RPC errors without killing the server; notifications do not generate responses. It supports the existing MCP `2024-11-05` initialization, tool listing/calling and ping. This is not a complete implementation of every MCP transport or extension. Keep simulation state in a dedicated data directory when connecting an agent client.

## Source preservation and provenance

`dossier` invokes every cataloged project's **source inspector**, not its upstream executable. Specialized inspectors read real source/scenario data from Panopticon, SMART-LLM, MAVSDK skills, autopilot airframes and launch files, Nav2 launch files, wargaming modules, and the other bundled trees. AST inspection does not execute Python. Source excerpts reject traversal, hidden paths, symlinks and unsupported/binary extensions.

No bundled project has been removed, rewritten, initialized, updated, trained or built by Mission Lab. Existing source-tree caveats and per-project licenses still apply. The manifest contains historical recorded clone statuses; `doctor` probes the actual checkout instead of blindly trusting those labels. If installing the wrapper wheel outside the checkout, set `KRATOS_ROOT` to the source collection root so inspectors can locate the trees. The wheel intentionally contains only the wrapper and UI, not the 2.3 GB vendor collection.

## Extending to real simulator transports

A future transport must be an explicit adapter—not a shell command supplied by an agent. Before registering one, add:

1. Pinned OS/ROS/simulator versions, build recipe and license review.
2. Typed coordinate/units conversion and verified simulator identity. A loopback address alone is **not** proof of simulation.
3. Connection handshake, command acknowledgment, idempotency, timeouts, telemetry freshness and fail-safe abort/return behavior.
4. Simulation-only isolation with no fallback to physical serial/UDP devices.
5. Integration tests for completion, collisions, connection loss, invalid commands, restart and stop behavior.
6. Clearly reported readiness (`source_present` → `build_verified` → `connected` → `integration_tested`) supported by evidence, never inferred from a directory check.

Natural-language intelligence should emit only the validated mission schema and require review; it must never emit Python/shell execution or unrestricted actuator commands. Multi-robot worlds need shared reservations/collision handling before claiming swarm coordination. Ray, neural inference, and external wargame execution remain future adapters, not silently enabled capabilities.

## Verification

```bash
python -m unittest discover -s tests -v
node --check src/kratos_embodied/web/app.js
```

The Python tests cover routes against randomized BFS references, input/safety boundaries, full simulation completion, battery return, pause/resume/abort, dynamic replanning, invalid transition atomicity, persistence/restart, optimistic write conflicts, pagination/replay, all 20 inspectors, source traversal/symlink rejection, CLI/MCP recovery, HTTP authentication/origin/host checks, and API mission execution.

Optional real-browser regression (not needed to run the app):

```bash
npm install --prefix .cache/browser-tools --no-save playwright-core @sparticuz/chromium
# Start kratos serve separately, then copy its token into this environment variable:
export KRATOS_DASHBOARD_TOKEN='TOKEN_FROM_YOUR_SERVER'
# Either supply your installed Chromium executable, or use @sparticuz/chromium:
export KRATOS_BROWSER_EXECUTABLE='/path/to/chromium'
node scripts/browser_smoke.mjs
```

The browser script tests queue/start/pause/replan/resume/completion, benchmarks, all-project dossiers, 20-project browsing, symbol extraction, replay, obstacle clearance, saved-map import/PGM export, reviewed JSON import, report/CSV downloads, mission cloning, fleet planning/validation/playback/export, and all four tabs at a 390 px mobile width. Screenshots go into ignored `.cache/`. Chromium requires its normal system libraries; the optional serverless binary package is not part of Kratos's runtime dependencies. Browser test tools and tokens are never committed.
