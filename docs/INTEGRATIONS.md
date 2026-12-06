# Integration Lab 0.5 — implementation, evidence and boundaries

The original 20 source trees remain unchanged. The dependency-free grid laboratory still works without ROS, a GPU, model downloads or an API key. This release extends it; it does **not** turn all bundled projects into a verified physical autonomy system.

## Capability/evidence matrix

| Requested area | Implemented in this release | Not delivered or not verified here |
|---|---|---|
| PX4 / ArduPilot SITL | Optional loopback MAVSDK / pymavlink telemetry-only drivers and authenticated sidecar transport | No autopilot arm/takeoff/navigation driver, no SITL/Gazebo launch or flight validation |
| ROS 2 / Nav2 | Optional Jazzy `NavigateThroughPoses` driver, goal acknowledgment/result/cancel handling, fresh clock/odometry checks, sim-time parameter gate | No installed ROS runtime tested; no TF lookup, map registration or hardware controller. Requires explicitly localized **map-frame** odometry; ordinary `odom`-frame data is rejected |
| Physics / sensors | Optional AirSim RPC multirotor path, state and collision driver | AirSim not installed/run here; Gazebo physics integration remains separate. Grid obstacles are not inserted into AirSim or Nav2 costmaps |
| Coordinated execution | Persistent shared-grid fleet runtime, synchronized ticks, independent schedule revalidation, delay/telemetry-loss pause, collision failure, paused whole-fleet replanning, events and restart recovery | Point agents only; no real transport latency/dynamics, cross-simulator shared world, physical collision guarantees or distributed robot coordination |
| LLM planning | Operator-configured local OpenAI-compatible JSON response → strict mission parser → reachable preview → review-only draft | No model bundled/run here. Protocol tested with a fake local model service, not evidence of language-model quality. No generated code execution or automatic dispatch |
| Perception | Fresh bounded 2D lidar rays in the grid frame; hit/free/unknown sets; paused mission obstacle ingestion through validated replanning | Not image recognition, probabilistic SLAM, sensor fusion or localization. Pose is supplied, not estimated. Unknown cells in results are **not** automatically made obstacles in an executable mission |
| Learned policies | Actual bounded synthetic A*-teacher dataset generation, softmax training, JSON checkpoints, held-out teacher agreement and legal one-step inference | Single-agent 10×10 teaching baseline, **not DroneSwarmGPT**, not a trained swarm/flight policy. No real dataset, rollout-success evaluation, confidence calibration or useful performance guarantee |
| Scenario engines | Opt-in, source-hash-pinned execution of the bundled `WargamesAI.GameRunner` with bounded civil inspection/aisle/delay turns and a deterministic umpire | Not full WargamesAI LLM execution; other scenario frameworks remain inspected source. No shared state between scenario engines and vehicle controllers |
| Distributed compute | Up to two local worker processes; optional existing loopback Ray cluster, bounded concurrent task batches, CPU reservations, timeout/cancellation | Ray branch not run here, no cluster provisioning, hard worker memory isolation or production scheduler. Tasks evaluate grid plans only |
| Safety | Local allowlists/bounds, isolated-profile opt-in, expiring digest-bound one-use proposals, fail-closed watchdog/abort requests, explicit unknown acknowledgments | No hardware-grade independent enforcement, certified geofence, physical E-stop, two-person identity separation, hazard analysis or physical testing. Software flags do not prove isolation |
| Deployment | Hashed service-principal tokens, viewer/operator/admin HTTP permissions, metrics, online SQLite backup/integrity/hash, non-root read-only container recipe and local TLS gateway recipe | Docker/TLS recipe not executed here. No SSO, interactive accounts, rate limiting, complete audit trail, HA, full-state backup, penetration test or production security certification |

**Test evidence:** 100 Python tests passed locally, including mock sidecar HTTP dispatch, one-use/expired approvals, lost acknowledgments, changed destination rejection, stale telemetry, scan validation, training/checkpoints, local process workers, fleet failure/replanning/recovery, role enforcement and backup integrity. The real-browser regression covers the five tabs, persistent fleet controls, readiness, roles, metrics, backup and training, plus all earlier workflows at desktop and 390px mobile widths. Optional native engines, a real LLM, Ray, Docker and TLS remain **unverified**.

## Dashboard and typed operations

The fifth **Integrations** tab lists the exact operation schemas, explains the selected operation and lets you submit reviewed JSON arguments. Errors do not create placeholder success states. Integration readiness means configuration/dependency presence, **not** a successful native build or connection. `bridge_probe` reports only an authenticated challenge-response handshake. Its simulation claim is supplied by the remote process, not attested.

All operations are shared with CLI and local stdio MCP:

```bash
kratos op operation_catalog
kratos op integrations
kratos op metrics
kratos op train_policy --args '{"samples":256,"epochs":10,"seed":1}'
kratos op model_suggest --args '{"model_id":"COPY_MODEL_ID","spec":{"width":10,"height":10,"start":[1,1],"waypoints":[[8,8]]}}'
kratos op batch_evaluate --args '{"specs":[{"width":8,"height":8,"waypoints":[[6,6]]}],"backend":"local","workers":2}'
```

The original `intent` operation remains a deterministic template. Use `llm_draft` explicitly for the separately configured language service. Returned model suggestions and LLM drafts never start missions.

## Mock sidecar round trip (no native simulator required)

Use two terminals with the same virtual environment. This verifies the supplied transport and built-in grid driver, **not AirSim**:

```bash
# Both terminals: generate a random value once and share it locally, not in Git.
export KRATOS_BRIDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"

# Terminal 1 (keep running). The mock driver uses the label 'airsim' only to
# exercise the AirSim bridge profile; handshake output says mock_grid.
python -m kratos_embodied.sidecar --engine airsim --driver mock \
  --port 8091 --data-dir .cache/mock-bridge --allow-simulation-commands
```

Copy `config/services.example.json` to ignored `config/services.local.json`. Remove unused entries, set the AirSim entry's `allow_commands` to `true`, and independently verify the environment described by `isolation`. The string `container_internal_no_devices` is an operator declaration, **not** a sandbox created or attested by Kratos. Keep commands disabled if isolation has not actually been established.

```bash
# Terminal 2: use the SAME KRATOS_BRIDGE_TOKEN value as terminal 1.
export KRATOS_SERVICES_FILE="$PWD/config/services.local.json"
kratos op bridge_probe --args '{"engine":"airsim"}'
kratos op bridge_propose --args '{"engine":"airsim","spec":{"width":8,"height":8,"start":[1,1],"waypoints":[[6,6]]}}'
# Inspect the complete preview. Copy the exact proposal id and digest.
kratos op bridge_approve --args '{"id":"COPY_ID","digest":"COPY_REVIEWED_DIGEST"}'
# Approval is secret, bound to this proposal, expires in five minutes and is one-use.
kratos op bridge_dispatch --args '{"id":"COPY_ID","approval":"COPY_ONE_USE_APPROVAL"}'
kratos op bridge_status --args '{"id":"COPY_ID"}'
kratos op bridge_abort --args '{"id":"COPY_ID"}'
```

### Protocol and failure semantics

- Only offline operator-configured literal loopback IP + explicit port destinations; no request-provided URLs, credentials-in-URLs, DNS hostnames, redirects or environment proxies. Requests ≤128KB, responses ≤256KB, bounded network timeouts. Native bridge tokens must be present in the configured `KRATOS_*` environment variable.
- `kratos.sim.v1` provides challenge/hello, navigate, status, abort and optional telemetry. Request ids are 32 lowercase hex characters. Sidecar accepts at most one active navigation job and 128 jobs per process.
- Routes are strictly parsed grid missions, ≤200m at dispatch. Grid velocity is 0.1–2m/s. Sidecar deadlines are capped at 300 wall-clock seconds. The deadline bounds the attempt, not guaranteed successful completion.
- Proposals persist in `services.sqlite3`. Engine, normalized mission, destination/configuration binding, expiry and hashed approval are checked. A changed service configuration cannot reuse the previous review. Approval is consumed **before** network I/O. At most one dispatch attempt is made by the proposal service; this is **not** an exactly-once physical execution guarantee.
- A lost acknowledgment yields `status: unknown`, even if the remote process might have started. Do not create a new proposal just to retry an uncertain command. Query status and inspect the simulator. There is no automatic retry/reconciliation daemon.
- Sidecar's watchdog checks job deadlines and stale reported telemetry. Driver errors attempt abort and mark failure. An abort result means a cancellation/hover request was made, **not** measured proof that a vehicle stopped. There is no independent process supervising a killed sidecar.
- Sidecar job lookup/idempotency is **in-memory** and is lost on process restart. Proposal consumption survives dashboard/CLI restart. Do not automatically restart native sidecars or replay old request ids. Operator reconciliation is required after any crash.
- Built-in **Stop all simulations** stops grid and shared-grid fleet runs only. External jobs require individual `bridge_abort` requests and operator confirmation. Physical emergency stopping is not implemented.

## Native integrations: opt-in, unverified code

No native simulator binaries are downloaded or started by dashboard operations. Keep native bridges in a separately provisioned isolated environment: no device mounts, no host network, no serial/USB interfaces, no route to physical flight controllers, least-privilege OS user, verified simulator-only endpoints. Loopback alone is not hardware isolation. Native startup also requires `KRATOS_SIM_ISOLATED=1`; setting that variable does not establish isolation.

- **AirSim:** manually install its compatible Python RPC client (`.[airsim]` declares optional packages; compatibility not verified here) and a separately running multirotor simulator on loopback port 41451. Start the sidecar with `--engine airsim --driver native`. Maps grid x/y into relative NED east/north at takeoff altitude, requests takeoff, follows the route, then hovers. It has collision/final-position checks but does not load grid obstacles into the simulator, enforce a 3D geofence, land/disarm at completion, or validate real physics/controller behavior. AirSim RPC client threading/timeout compatibility also needs integration testing.
- **Nav2:** source a compatible ROS 2 **Jazzy** environment with rclpy, nav2_msgs, geometry_msgs, nav_msgs, rosgraph_msgs and rcl_interfaces. Start `--engine nav2 --driver native`. Requires recent `/clock`, recent map-frame odometry (`KRATOS_NAV2_ODOM_TOPIC`, default `/odom`) and navigator `use_sim_time=true`. Fails closed instead of guessing a TF transform. Routes are relative offsets from the reported pose, **not registered occupancy-map coordinates**. No map upload or TF/covariance validation is performed. Other ROS distributions may have a different action schema.
- **Autopilots:** `.[embodied]` declares MAVSDK/pymavlink. Native `px4_sitl` sidecar reads loopback UDP 14540; `ardupilot_sitl` reads heartbeat on 14551. `bridge_telemetry` accepts `{"engine":"px4_sitl"}` or `ardupilot_sitl`. No arm/takeoff/waypoint action is exposed. Telemetry says `simulation_verified:false`. Do not connect it to physical endpoints.

Source references checked during implementation:

- [AirSim API guide](https://github.com/microsoft/AirSim/blob/main/docs/apis.md): explicit API control/arming and asynchronous task joins. Those API calls are simulator requests, not a safety certification.
- [Nav2 Jazzy NavigateThroughPoses action](https://github.com/ros-navigation/navigation2/blob/jazzy/nav2_msgs/action/NavigateThroughPoses.action): PoseStamped array, result error code/message and navigation feedback. This pins the implementation's target schema; it does not verify a running ROS deployment.
- The bundled Ray task/resource documentation and source were consulted for optional remote execution. Remote tasks reserve one CPU; the wrapper submits no more than the configured one/two concurrent tasks. This is not hard OS/container isolation.

## Persistent fleet execution and replanning

```bash
kratos op fleet_create --file examples/fleet-crossing.json
kratos op fleet_control --args '{"id":"COPY_FLEET_ID","action":"start"}'
# CLI-only runs advance explicitly; dashboard advances running fleets every ~150ms.
kratos op fleet_step --args '{"id":"COPY_FLEET_ID","count":2}'
kratos op fleet_fault --args '{"id":"COPY_FLEET_ID","kind":"delay"}'
kratos op fleet_replan --args '{"id":"COPY_FLEET_ID","obstacles":[[4,4]]}'
kratos op fleet_control --args '{"id":"COPY_FLEET_ID","action":"resume"}'
kratos op fleet_events --args '{"id":"COPY_FLEET_ID","after":0}'
```

Each tick moves all robots atomically along an independently revalidated schedule. Delay/telemetry loss freezes the entire model, preventing a partial schedule from invalidating reservations. You must explicitly acknowledge the fault (`action: acknowledge`) or successfully replan, then explicitly resume. A collision is terminal failure. Replanning uses every current position as a new start and preserves original goals; it does not move robots, remains paused, records a snapshot, resets segment tick and preserves cumulative `executed_ticks`. Invalid replans leave stored state unchanged. Up to eight active fleet runs, each ≤8 agents. Different runs are separate worlds.

## Sensors, learning and civil scenarios

`perceive_scan` takes `spec` plus exactly these `scan` fields:

```json
{"timestamp": 0, "frame": "grid_enu_m", "pose": [1,1,0], "angle_min": 0,
 "angle_increment": 0.5, "range_max": 8, "ranges": [3,4,null]}
```

Replace timestamp with current Unix seconds: samples must be no older than two seconds or more than 0.25 seconds in the future. Pose is integer grid x/y plus yaw radians. 1–720 rays, maximum range 0.1–64m, finite numeric hits; `null` means no detected hit within range. Grid geometry is sampled at quarter-cell increments, not an exact lidar simulator. Rays stop at known blocked cells. Existing obstacles are never automatically cleared. `apply_scan` requires a **paused** built-in single-robot mission, matching current grid pose, and a successful validated replan around detected hits. It does not estimate pose, fuse maps, or establish that unknown space is traversable.

Training uses 64–2048 generated examples, 1–40 epochs and a bounded integer seed. Checkpoints are size/shape/finite-value-checked JSON, not pickle. Validation measures single-step agreement on 128 synthetic held-out examples; it is not a flight/swarm benchmark. Model ids are generated hex ids, not arbitrary paths. Checkpoints live under the data directory's `models/` folder.

`vendor_rounds` requires `KRATOS_ENABLE_VENDOR_RUNNERS=1`. Only an exact SHA-256-pinned `WargamesAI/coordination/game_runner.py` is imported; no upstream package initializer, remote provider, generated script, shell or user-chosen path is imported. Inputs are ≤16 rounds ×8 turns; activities: `inspect`, `close_aisle`, `delay`, bounded `CELL`. Results are tabletop observations/review requirements, **not** executed robot actions. Duplicate activities within a round follow upstream dictionary overwrite semantics; use one of each activity if all outputs must be retained. Other bundled scenario projects are not executed.

Ray is optional: install `.[distributed]`, independently start a trusted existing cluster and set `KRATOS_RAY_ADDRESS=127.0.0.1:PORT`; choose `backend: ray`. Ray grants code-execution privileges inside its trust boundary; never point it at an untrusted cluster or expose its control plane. No Ray cluster was run for this release.

## HTTP roles, tokens and operational deployment

```bash
# Commands print each new plaintext token once. Save securely; never commit the output.
kratos token-create --file .secrets/principals.json --subject observer --role viewer
kratos token-create --file .secrets/principals.json --subject operator --role operator
export KRATOS_AUTH_FILE="$PWD/.secrets/principals.json"
export KRATOS_BOOTSTRAP_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
kratos serve --host 0.0.0.0 --port 8080
```

Only SHA-256 token digests are stored in the mode-0600 principal file; identifiers are service principals, not interactive human accounts. An optional `expires_at` Unix timestamp can be set offline. Reload/revoke by editing offline and restarting the server. Viewer: read-only allowlisted operations. Operator: mutation except `bridge_approve`, `backup_create` and `vendor_rounds`. Admin: all. Bootstrap token is admin; when operator-supplied it is not printed by the server. CLI/MCP run as a trusted local OS process and **do not** inherit HTTP role restrictions. Do not give an untrusted local agent admin/OS access expecting HTTP roles to contain it. No two-person approval guarantee is made.

`metrics` returns redacted local counters, not external health. `backup_create` uses SQLite online backup, integrity checking and SHA-256; at most 128 backups before offline archiving. **Only the mission/fleet SQLite database is backed up**, not proposals, tokens, models, native simulator state or vendor data. `backups` lists metadata. Restoring requires a reviewed offline procedure with all controllers stopped; there is no destructive restore API.

### Container/TLS recipe (not run here)

```bash
export KRATOS_BOOTSTRAP_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose -f deploy/compose.yaml config
docker compose -f deploy/compose.yaml up --build
# https://localhost:8443 — trust the local Caddy CA explicitly on your development machine.
```

The lab container is non-root, read-only, capability-dropped, bounded by CPU/memory/pid limits, with a persistent data volume, no devices and an internal network. Only individual vendor trees and config are mounted read-only, **not the repository root or .git/.secrets**. The example injects the bootstrap token from the shell environment rather than a committed file; Docker operators can inspect container environments, so use a reviewed secrets-manager workflow for deployment. Gateway is bound to local 8443 and uses Caddy's local development CA. Configure a real hostname, public-origin setting, certificates, proxy limits and secrets workflow before any remote deployment. Do not bypass browser certificate warnings as a substitute for CA verification. Review/pin container image digests for deployment. The optional TLS image and container builds were not available for validation in this workspace.

This example intentionally has no model/native simulator or Ray network access. Provision separate isolated environments for those; simply mounting devices or enabling host networking defeats the safety assumptions. Production use still needs identity integration, rate limits, complete durable audit/reconciliation, backup/restore drills, dependency/image review, threat modeling and an independent security review. Physical use additionally needs hardware safety engineering and testing; it is not supported by this release.
