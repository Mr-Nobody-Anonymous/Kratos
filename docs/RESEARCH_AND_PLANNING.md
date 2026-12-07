# Research notes and Planning Lab 0.4

> This documents the offline 0.4 planning layer. For the newer persistent grid-fleet runtime, optional native driver code and explicit remaining gaps, see [Integration Lab 0.5](INTEGRATIONS.md). Offline scheduling claims below are unchanged.

Research and implementation review: **2026-12-06**. These notes distinguish upstream concepts from what Kratos actually implements. Bundled upstream trees were read but not modified. Research does not imply that those stacks were built or connected.

## Sources studied

1. Nav2's map server documentation describes the occupancy-image/metadata pairing, including image, resolution, origin, negate and thresholds. [2](https://github.com/ros-navigation/navigation2/blob/main/nav2_map_server/README.md)
   - Local evidence: `navigation2/nav2_map_server/README.md` and `navigation2/nav2_map_server/src/map_io.cpp`.
   - Actual reusable assets: `rbot/maps/*.pgm`, `rbot/maps/*.yaml`, and `linorobot2/linorobot2_navigation/maps/`.
2. Nav2's inflation layer increases traversal costs near obstacles and uses an inscribed radius for first-order collision checks. Kratos's simpler square clearance exclusion is **not** that cost-decay implementation or a validated footprint model. [1](https://docs.nav2.org/configuration/packages/costmap-plugins/inflation.html)
   - Local evidence: `navigation2/nav2_costmap_2d/` and `navigation2/nav2_smac_planner/README.md`.
3. The MAPF paper's problem formulation uses discrete shared time, vertex-conflict avoidance and opposite-direction edge-conflict avoidance. It also warns that planned grid time is not the same thing as real execution time. Kratos adopts the basic discrete conflict checks, **not** REMAP, ExecTimeNet, CBS, or the paper's reported performance. [2](https://arxiv.org/html/2511.21886v1)
4. The MAPF terminology/benchmark paper documents the importance of explicitly specifying collision and target-occupancy assumptions. [1](https://arxiv.org/pdf/1906.08291)
   - Kratos's choices: four-neighbor moves or waits; no shared-cell occupancy; no head-on swaps; following permitted; robots stay at their distinct goals.

Upstream documentation can change independently of the manifest's pinned source revisions. These references inform design, not a certification or a reproducible upstream build environment.

## Decisions translated into working features

| Finding | Implemented behavior | Deliberate limitation |
|---|---|---|
| There are usable occupancy maps already in bundled robot projects | Map catalog, bounded P2/P5 decoder, scalar/list metadata parser, saved-map import into reviewed drafts | Only allowlisted `rbot` and `linorobot2` map folders; no arbitrary filesystem or URL loading |
| Unknown cells should not silently become clear corridors | Any occupied **or unknown** source pixel blocks its pooled destination cell | Coarse pooling can close real narrow corridors; the importer fails rather than erasing obstacles |
| Image rows and grid coordinates use different vertical order | Top-first PGM raster is flipped into a bottom-origin grid | Grid geometry is rescaled to 1 m/cell; physical coordinates/resolution are retained as provenance only |
| Point-only planning can hug obstacles too closely | Optional `clearance_cells` inflates static obstacles and the outer grid boundary in planning, simulation return routes and replanning | Conservative square exclusion, 0–3 cells; no articulated footprint, dynamics or pairwise fleet-body clearance |
| Independent robot paths can collide | Space-time A* with cell/edge reservations, waits and stay-at-goal reservations | Offline schedules, not physical execution; bounded prioritized planning is neither complete nor globally optimal |
| Planner self-checks can repeat the same bug | Separate motion/conflict validator plus seeded randomized pairwise-oracle tests | Validation applies to the defined point-agent grid model only |
| Repeatable experiments need exportable evidence | Mission cloning, CSV movement telemetry, run metrics, actual paths and canonical event SHA-256 fingerprint | Fingerprints are not signatures; metrics are simulated and clearance uses the final map |

## New operations (CLI, HTTP and MCP)

All operations use the shared validation/allowlist layer. Existing operations and all 20 source tools remain available.

| Operation | Arguments | Result |
|---|---|---|
| `maps` | none | Map IDs, source provenance and supported metadata status |
| `load_map` | `map_id`, optional `max_side` (8–64, default 48) | Conservative rescaled grid draft plus original metadata; never starts a mission |
| `export_map` | `spec` | `kratos-map.pgm` and `kratos-map.yaml` text, raw obstacles, 1 m/cell |
| `fleet_demo` | none | Four-robot crossing experiment |
| `fleet_plan` | `spec` | Validated offline paths, makespan, moves, waits, search/priority statistics, or explicit failure with no partial paths |
| `fleet_validate` | `spec`, `paths` | Independent endpoint/move/obstacle/vertex/swap checks |
| `report` | `id` | Read-only consistent-snapshot metrics, actual path, telemetry CSV and event fingerprint |
| `clone` | `id` | New queued single-robot mission from an existing run's current spec; never auto-starts |

```bash
kratos op maps
kratos op load_map --args '{"map_id":"rbot:maps/small_warehouse.yaml","max_side":32}'
kratos op fleet_plan --file examples/fleet-crossing.json
kratos op report --args '{"id":"YOUR_RUN_ID"}'
kratos op clone --args '{"id":"YOUR_RUN_ID"}'
```

HTTP uses `POST /api/rpc` with an Authorization bearer token, for example:

```json
{"operation":"fleet_plan","arguments":{"spec":{"width":4,"height":4,"horizon":20,"agents":[{"id":"a","start":[0,0],"goal":[3,3]},{"id":"b","start":[3,3],"goal":[0,0]}]}}}
```

For MCP these names have the `kratos_` prefix. `fleet_validate.paths` takes the returned `fleet_plan.agents` array.

## Fleet model and bounds

- Grid sides: 2–32 cells, 1–8 agents, integer coordinates, unique IDs, unique starts and unique goals.
- Horizon: 1–256 ticks. Each agent may move one cardinal cell or wait each tick. Time is synchronized; no heterogeneous speed or battery model is applied to fleet schedules.
- The planner tries up to four deterministic priority orders with a shared 120,000-expanded-state budget. Failed searches return `ok: false`, a reason, and **no partial schedule**. A failed search is not proof that the instance is impossible.
- Successfully planned paths are checked independently before being returned. Validation checks illegal moves, obstacles/clearance, shared cells, head-on swaps and occupied goals after arrival.
- `clearance_cells` inflates **static** obstacles/boundaries only. Agent-to-agent separation remains point-cell collision avoidance; do not treat it as a robot-body separation certificate.
- The Planning Lab scrubber and playback animate an offline schedule in the browser. They do not start SQLite single-robot missions, call ROS, or coordinate vehicles.
- Single-robot missions remain separate worlds. Copying a mission map into Planning Lab creates a separate experiment with reviewable agent positions.

## Map format and safety boundaries

- P2 text and P5 binary PGM, 8-bit maximum sample values; at most 16 MB/image, at most 2048 pixels/side and 4,000,000 pixels total.
- PGM comments and CRLF header separators are supported. Binary whitespace-valued first pixels are preserved; the parser does not strip arbitrary raster bytes.
- Only a bounded flat YAML subset is accepted. There is no general YAML object constructor. Trinary mode only, local non-hidden PGM image filename only, finite ordered thresholds, positive resolution, zero yaw. PNG, scale/raw modes, arbitrary paths, symlinks, rotated origins and remote images are rejected.
- The catalog's `supported` flag means metadata and asset paths passed format probes, not that the image has been decoded or a usable connected grid exists. Loading performs those checks.
- Pooling is conservative. Start/goal proposals come from the largest connected free component and must be reviewed. The importer never clears obstacles to manufacture a usable route. Some maps are unusable at the allowed resolution; increase `max_side` or use another map.
- The source map's meters-per-pixel is **not used as the simulator's cell size**. The simulator always uses 1 m/cell; original origin/resolution and approximate scale are included as provenance. No GPS/ROS/world pose conversion is dispatched.
- Export writes raw obstacles, not inflated cells. Apply a suitable robot/costmap configuration separately if using the image in another application.

## Reports

`report` reads mission state and event records in one SQLite snapshot without changing a run. It reports simulated distance/time, battery use/minimum, turns, visited cells, replans, initial planned distance, actual traveled positions and movement CSV.

The clearance statistic is Euclidean distance between visited and obstacle **cell centers on the final map**. It is not continuous footprint clearance or a reconstruction of every previous map version. Reports are bounded to 20,000 events; larger logs remain available through paginated `events` calls.

CSV columns are fixed and numeric/controlled values; user mission names are not inserted into spreadsheet cells. The SHA-256 fingerprint hashes sorted compact JSON event records in sequence, each followed by a newline. A matching hash identifies the same recorded event stream, but does not authenticate the database, its author, or the simulation's physical accuracy.
