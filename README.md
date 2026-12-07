# Kratos: Autonomous Systems, Wargaming, and Tactical Control Stack

`Kratos` (`kratos-embodied`) preserves 20 open-source autopilot, ROS robotics, simulator, AI-agent, and scenario-modeling source trees. **Integration Lab 0.5 adds persistent shared-grid fleet execution, optional simulator/service bridges, sensors, training and operational controls—not a verified physical autonomy system.** The dependency-free grid lab and all-project source workbench still run locally. Native integrations are opt-in/unverified; physical autopilot motion remains unsupported.

## New in 0.5: Integration Lab

- **Persistent fleet execution:** synchronized shared-grid ticks, pause/resume/abort, injected delays/telemetry loss/collisions, paused whole-fleet replanning and restart-to-paused recovery.
- **Reviewed simulation bridges:** authenticated loopback sidecar, strict mission bounds, expiring digest-bound one-use approvals, consumed-before-network dispatch, watchdogs and explicit unknown outcomes. Mock protocol tested; optional AirSim RPC and ROS 2 Jazzy Nav2 drivers remain unverified. PX4/ArduPilot are **telemetry-only**, not flight control.
- **Optional local AI and sensors:** structured local LLM → validated review-only draft; fresh 2D lidar hit/free/unknown integration and paused mission obstacle replanning. No automatic execution, vision classifier, SLAM or localization claims.
- **Runnable teaching experiments:** actual synthetic single-agent policy training/checkpoints/evaluation/inference, two-process batch planning, optional Ray task scheduling and a hash-pinned civil WargamesAI runner. **Not trained DroneSwarmGPT, real swarm intelligence or full scenario-stack integration.**
- **Access and maintenance:** HTTP viewer/operator/admin service-principal tokens, metrics, online mission/fleet SQLite backups, integration console and non-root container/local TLS deployment recipes. Not production-certified; Docker/TLS and native engines were not run here.

**[Setup, operation recipes, test evidence and complete remaining-gaps matrix](docs/INTEGRATIONS.md)**

> **Verification boundary:** 100 Python tests and real-browser desktop/mobile regression pass locally. External simulator/ROS/SITL, real LLM, Ray and Docker/TLS execution are not verified. Hardware-grade independent enforcement, physical safety tests and production security remain separate engineering work—not features that can be certified by adding wrapper code.

![Integration Lab console displaying a locally trained synthetic teaching policy and its limitations](docs/assets/integration-lab.png)

*Actual 0.5 dashboard. This is a software screenshot, not a native-simulator or hardware verification.*

## Planning Lab foundations (0.4)

- **Cooperative warehouse planning:** up to eight point robots on one shared grid, space-time reservations, waits, distinct occupied goals, and an independent validator for shared-cell collisions and head-on swaps. Inspect, scrub, animate and download offline schedules.
- **Real bundled map assets:** import saved PGM/YAML occupancy maps from `rbot` and `linorobot2` into reviewed grid drafts. Unknown space remains blocked; conservative pooling never erases an obstacle to make a route work.
- **Obstacle clearance:** optional 0–3-cell static obstacle/boundary exclusion applied consistently to planning, return routes and paused-map replanning.
- **Portable experiments:** import/export mission JSON, export raw occupancy PGM + Nav2-style YAML, and queue fresh copies of existing missions.
- **Run analytics:** actual simulated paths, turns, battery use, visited cells, replan counts, downloadable JSON/CSV, and a reproducible SHA-256 event fingerprint—not a cryptographic signature.
- **Research and tests:** design grounded in bundled Nav2 code, upstream map/inflation documentation and MAPF literature, with explicit limitations and randomized conflict checks.

**[Research notes, new operation reference, models and bounds](docs/RESEARCH_AND_PLANNING.md)** · **[Full Mission Lab guide](docs/MISSION_LAB.md)**

> **Execution boundary:** offline fleet playback and persistent `builtin_fleet` execution are separate point-agent grid experiments, not ROS or physical fleet control. Single-robot mission worlds remain independent. Map geometry is rescaled to 1 m/cell; original map resolution/origin is retained as provenance, not silently used for real-world dispatch. Prioritized fleet planning is bounded, not complete or globally optimal.

![Planning Lab dashboard showing four offline point-robot schedules](docs/assets/planning-lab.png)

*Actual Mission Lab 0.4 interface: independently checked offline schedules, editable shared-grid experiments, and tick-by-tick playback.*

## Mission Lab foundations

- **Web dashboard:** editable obstacle map, waypoint planning, simulated telemetry, mission controls and historical replay.
- **End-to-end isolated simulation:** four-neighbor A*, bounded typed missions, battery-aware return, pause/resume/abort, and obstacle-map replanning while paused.
- **Persistent mission runtime:** SQLite event log, read-only snapshots, restart-to-paused recovery and explicit failure/completion states.
- **All 20 source projects accessible:** asset inspection, dependency-presence diagnostics, bounded code excerpts, Python symbol discovery and manual setup recipes. An all-project dossier consults every repository inspector without running vendor code.
- **Reviewed intent templates and plan benchmarks:** deterministic, explicitly not an LLM or trained swarm policy.
- **CLI / authenticated HTTP / MCP:** shared allowlisted operations; no arbitrary shell/code execution and no live hardware adapter.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e .
kratos doctor
kratos serve --host 0.0.0.0 --port 8080
# Open the printed URL including #token=..., or paste the token into the preview.
```

**[Mission Lab guide: commands, schema, architecture, safety boundaries, five-phase implementation status and tests](docs/MISSION_LAB.md)**

### Capability status

| Capability | Current status |
|---|---|
| Single-robot mission loop, telemetry, pause/resume/abort, replay | Working isolated `builtin_grid` backend |
| Shared-grid multi-robot planning and execution | Offline schedules + persistent synchronized point-agent runtime/faults/replans; no physical fleet dispatcher |
| Saved robot-project maps | Read-only import from allowlisted PGM/YAML assets |
| All 20 upstream repositories | Preserved source inspectors, browsing, dependency probes and manual setup recipes |
| AirSim / ROS 2 Nav2 | Optional native driver code + mock-tested sidecar protocol; native execution unverified |
| PX4 / ArduPilot | Optional loopback telemetry only; no motion driver |
| AI / perception / training / Ray | Local LLM draft protocol, 2D lidar geometry, synthetic teaching policy, local batch workers + unverified optional Ray; see scope matrix |
| Accounts / backups / deployment | HTTP service-principal roles, mission/fleet DB backups, unverified container/TLS recipe; not production certification |
| Physical safety certification / live hardware | Not provided or enabled |

### Try the new operations

```bash
kratos op maps
kratos op load_map --args '{"map_id":"rbot:maps/small_warehouse.yaml","max_side":32}'
kratos op fleet_plan --file examples/fleet-crossing.json
kratos op preview --file examples/warehouse-mission.json
kratos op report --args '{"id":"YOUR_RUN_ID"}'
kratos op clone --args '{"id":"YOUR_RUN_ID"}'
python -m unittest discover -s tests -v
```

### Wrapper layout

```text
src/kratos_embodied/
  missions.py     # typed missions, pathfinding, clearance, persistent simulation
  fleet.py        # bounded space-time fleet planner and independent validator
  fleet_runtime.py # persistent shared-grid ticks, faults, replan and recovery
  services.py      # loopback clients, proposals, approvals and reviewed LLM drafts
  sidecar.py       # authenticated simulation bridge, deadlines and mock driver host
  drivers.py       # optional AirSim/Nav2 + autopilot telemetry-only connectors
  perception.py    # bounded 2D lidar rays, not SLAM or trained vision
  experiments.py   # teaching policy, local/Ray batches and pinned civil scenario runner
  security.py      # hashed HTTP principals and role checks
  maintenance.py   # mission/fleet DB backup and redacted counters
  maps.py         # read-only PGM/YAML map bridge and occupancy export
  reports.py      # read-only analytics, CSV and event fingerprints
  workbench.py    # all-project source exploration and dependency probes
  runtime.py      # existing source inspectors, planning reports and legacy gate
  operations.py   # shared CLI / HTTP / MCP operation allowlist
  server.py       # token-protected dashboard API and simulation worker
  web/            # mission map, source explorer, replay and Planning Lab
examples/         # reproducible single-robot and four-robot experiments
tests/            # simulation, planning, map, API, source and protocol regressions
```

The default executable backends are `builtin_grid` and synchronized `builtin_fleet`. The 20 original repository-tool interfaces still perform **source analysis**, not generic vendor execution. Separate allowlisted operations provide optional reviewed sidecar dispatch and the opt-in pinned civil runner. `source_present`, `ok: true`, package presence and discovered skills do not prove a working simulator, useful trained policy or hardware connection. Legacy approval flags do not enable hardware; only the separately configured simulation proposal flow can dispatch to a sidecar. All bundled source trees remain unchanged.

Pairs with [All-in-One](https://github.com/Mr-Nobody-Anonymous/All-in-One) inside [kratos-all-in-one](https://github.com/Mr-Nobody-Anonymous/kratos-all-in-one), or installs and runs standalone.

## Source collection architecture (conceptual integration target)

```
+-------------------------------------------------------------------+
| COMMAND, WARGAMING & MISSION MODELING                             |
| panopticon (BLADE Gym) | snowglobe | WargamesAI | WarAgent        |
| generative_agents | ray (distributed scenario rollouts)           |
+---------------------------------^---------------------------------+
                                  | Scenario evals & coalition tasks
+---------------------------------v---------------------------------+
| SWARM TASKING & HUMAN-GATED SAFETY (SafetyGate)                   |
| SMART-LLM (coalitions) | multi-agentic-drone (HSS/battery risk)   |
| DroneSwarmGPT (neural head) | embodied-drone-agents (MAVSDK)      |
| -> Clamps velocity, altitude delta, step distance & blocks live   |
|    kinetic actions unless explicitly approved                     |
+---------------------------------^---------------------------------+
                                  | MAVLink / DDS / ROS 2 topics
+---------------------------------v---------------------------------+
| DETERMINISTIC AUTOPILOTS, SIMULATORS & GROUND ROBOTICS            |
| PX4-Autopilot | ardupilot | ardupilot_gazebo | AirSim             |
| navigation2 | ros2_control | linorobot2 | rbot | MSx (hardware)   |
+-------------------------------------------------------------------+
```

## Legacy planning gate and source-tree caveats

- **Legacy planning checks, not a hardware safety controller**: External dispatch is not implemented and cannot be enabled by changing these flags. Separately launched vendor programs are outside this gate.  `config/kratos.low_ram.json` ships with `simulation_only: true` and `require_hitl_for_kinetic: true`. When `simulation_only` is disabled, `SafetyGate` blocks kinetic actions (`arm`, `takeoff`, `land`, `fly_to`, `set_velocity`, `circle_a_point`, `follow_me`, `hardware_effect`) without explicit operator approval and clamps motion parameters (`max_velocity_mps: 2.0`, `max_altitude_delta_m: 3.0`, `max_position_step_m: 25.0`).
- **Scope of included clones**: `DroneSwarmGPT` contains an untrained PyTorch model skeleton (`MultiModalEncoder`, `DroneTransformer`, `DroneController`) that requires simulator training before live inference. `MSx` is documentation-only and links to external firmware repositories (`2K-GH/GDx` and `2K-GH/Jx`). `LLM-Based-mobile-robot-path-planning` targets legacy ROS 1 and is structured here to be adapted into ROS 2 `navigation2`. `generative_agents` contains `environment/` without `reverie/`, and `ray` is a partial clone (install `ray` via pip for cluster runs).

## Install and run standalone

```bash
git clone https://github.com/Mr-Nobody-Anonymous/Kratos.git
cd Kratos
pip install --no-deps -e .    # or ./install.sh / ./install.ps1

# Verify catalog, safety gate, and coalition planner (pure Python 3.10+ stdlib)
python -m unittest discover -s tests -v

# List all 20 repositories and callable workbench/simulation tools
kratos catalog
kratos tools

# Inspect any repository tool or plan a bounded mission
kratos invoke --tool mavsdk_drone_agent --action inspect
kratos invoke --tool panopticon_blade_env --action inspect
kratos plan --mission "Recon northern ridge with low-battery RTB guard"

# Start the stdio MCP server (20 repo workbenches + mission/report operations)
kratos mcp
```

For low-disk machines (~2.3 GB source trees in this checkout), clone sparsely and check out only the stacks you need:

```bash
git clone --filter=blob:none --sparse https://github.com/Mr-Nobody-Anonymous/Kratos.git
cd Kratos
git sparse-checkout set src tests config scripts docs examples .github
python scripts/init_selected.py wargame_sim
```

## Included source repositories (20)

| Cloned repository | Tool name | AI plane | Source directories and modules | Role and notes |
|---|---|---|---|---|
| [PX4-Autopilot](https://github.com/PX4/PX4-Autopilot) | `px4_autopilot` | `plane_0_control` | `src`, `msg`, `srv`, `boards`, `launch`, `Tools` | uORB/DDS autopilot stack, flight controllers, and Gazebo SITL |
| [ardupilot](https://github.com/ArduPilot/ardupilot) | `ardupilot_sitl` | `plane_0_control` | `ArduCopter`, `ArduPlane`, `Rover`, `ArduSub`, `libraries`, `Tools` | ArduCopter, ArduPlane, Rover, ArduSub, AntennaTracker, and Blimp autopilot firmware/SITL |
| [ardupilot_gazebo](https://github.com/ArduPilot/ardupilot_gazebo) | `ardupilot_gazebo_sim` | `plane_1_simulation` | `src`, `include`, `models`, `worlds`, `config` | Gazebo Garden/Harmonic/Ionic/Jetty plugin, worlds, and vehicle models for ArduPilot SITL |
| [AirSim](https://github.com/microsoft/AirSim) | `airsim_sim` | `plane_1_simulation` | `AirLib`, `MavLinkCom`, `PythonClient`, `DroneServer`, `ros`, `ros2`, `Unreal`, `Unity` | Unreal/Unity simulator with AirLib, MavLinkCom, PythonClient, and ROS/ROS2 bridges |
| [ros2_control](https://github.com/ros-controls/ros2_control) | `ros2_control_hw` | `plane_0_control` | `controller_manager`, `hardware_interface`, `controller_interface`, `joint_limits`, `ros2controlcli` | ROS 2 hardware_interface, controller_manager, joint_limits, and transmission_interface |
| [navigation2](https://github.com/ros-navigation/navigation2) | `nav2_stack` | `plane_0_control` | `nav2_bt_navigator`, `nav2_planner`, `nav2_mppi_controller`, `nav2_costmap_2d`, `nav2_collision_monitor`, `nav2_simple_commander` | ROS 2 Nav2 planners, MPPI/DWB/RPP controllers, costmap_2d, BT navigator, and collision_monitor |
| [linorobot2](https://github.com/linorobot/linorobot2) | `linorobot2_amr` | `plane_0_control` | `linorobot2_base`, `linorobot2_bringup`, `linorobot2_description`, `linorobot2_gazebo`, `linorobot2_navigation` | ROS 2 Jazzy 2WD/4WD/Mecanum robot description, bringup, Gazebo, and Nav2 SLAM stack |
| [rbot](https://github.com/rlxai/rbot) | `rbot_amr_sim` | `plane_1_simulation` | `src`, `maps`, `scripts`, `docker`, `tests` | ROS 2 Jazzy and Gazebo Harmonic AMR simulation stack with maps and ros2_control |
| [embodied-drone-agents](https://github.com/EmergenceAI/embodied-drone-agents) | `mavsdk_drone_agent` | `plane_3_runtime_embodied` | `Agent-Drone/main.py`, `Agent-Drone/agent_d/drone_control_agent.py`, `Agent-Drone/agent_d/skills`, `InitialAgent-D` | AutoGen DroneControlAgent with MAVSDK skills (takeoff, fly_to, circle, follow_me, RTL) |
| [LLM-Based-mobile-robot-path-planning](https://github.com/DC1one/LLM-Based-mobile-robot-path-planning) | `llm_mobile_waypoint_planner` | `plane_3_runtime_embodied` | `turtlebot3_description`, `turtlebot3_simulations/turtlebot3_gazebo/scripts`, `turtlebot3_simulations/turtlebot3_gazebo/launch` | Ollama + voice-command waypoint planner (llm_path_planner.py, waypoint_executor.py) for TurtleBot3 (Legacy ROS 1 code; adapt llm_path_planner.py prompt/waypoint logic into ROS 2 Nav2.) |
| [multi-agentic-drone](https://github.com/yunyus/multi-agentic-drone) | `swarm_strategist_sim` | `plane_3_runtime_embodied` | `main.py`, `central_strategist.py`, `drone_agent.py`, `simulation_engine.py`, `grid.py`, `missile_system.py` | CentralStrategist + DroneAgent 2D grid sim with fog-of-war, battery, missiles, and HSS threats |
| [SMART-LLM](https://github.com/SMARTlab-Purdue/SMART-LLM) | `smart_llm_coalition` | `plane_3_runtime_embodied` | `scripts/run_llm.py`, `scripts/execute_plan.py`, `resources/robots.py`, `data` | Multi-robot LLM task decomposition, coalition formation, and task allocation in AI2-THOR |
| [DroneSwarmGPT](https://github.com/The-Swarm-Corporation/DroneSwarmGPT) | `droneswarm_neural_head` | `plane_3_runtime_embodied` | `drone_swarm_gpt/main.py`, `drone_swarm_gpt/multi_stream_encoder.py`, `example.py` | PyTorch MultiModalEncoder, DroneTransformer, and DroneController formation/clamp module (Untrained PyTorch model skeleton; train in sim before live use.) |
| [MSx](https://github.com/2K-GH/MSx) | `msx_hardware_bridge` | `plane_0_control` | `README.md`, `pictures` | 2.4GHz ECM hardware architecture overview referencing external ESP32-CAM/Arduino/nRF24L01+ repos (Docs-only repo; actual firmware lives in external 2K-GH/GDx and 2K-GH/Jx.) |
| [panopticon](https://github.com/Panopticon-AI-team/panopticon) | `panopticon_blade_env` | `plane_1_simulation` | `gym/blade/envs/blade.py`, `gym/blade/Game.py`, `gym/blade/mission`, `gym/blade/units`, `client` | BLADE OpenAI Gymnasium military sim (Game, Scenario, Doctrine, PatrolMission, StrikeMission) |
| [snowglobe](https://github.com/IQTLabs/snowglobe) | `snowglobe_wargame` | `plane_1_simulation` | `src/llm_snowglobe/core/control.py`, `src/llm_snowglobe/core/player.py`, `src/llm_snowglobe/tools/rag.py`, `examples` | IQT Labs LLM open-ended text wargame engine (Control, Player, Intelligent, RAG, terminal UI) |
| [WargamesAI](https://github.com/user1342/WargamesAI) | `wargames_ai_umpire` | `plane_1_simulation` | `WargamesAI/agents/agent.py`, `WargamesAI/coordination/game_runner.py`, `WargamesAI/coordination/umpire.py`, `WargamesAI/utils/easyRAG.py` | LLM wargaming toolkit (GameRunner, Umpire, StoryTeller, Agent, easyRAG, PDF persona tools) |
| [WarAgent](https://github.com/agiresearch/WarAgent) | `waragent_conflict_sim` | `plane_1_simulation` | `src/main.py`, `src/building_blocks`, `src/history_setting`, `src/prompt` | Historical multi-agent conflict simulation (WWI, WWII, Warring States profiles and board/stick) (Local Desktop clone working tree deleted; restore with git checkout -- .) |
| [generative_agents](https://github.com/joonspk-research/generative_agents) | `generative_agents_sim` | `plane_5_evolution_memory` | `environment/frontend_server/manage.py`, `environment/frontend_server/static_dirs`, `environment/frontend_server/storage` | Smallville town simulation frontend and memory/reflection/planning architecture (Local Desktop clone missing reverie/ backend; environment/ present.) |
| [ray](https://github.com/ray-project/ray) | `ray_cluster` | `plane_4_orchestration` | `python/ray`, `cpp`, `doc`, `docker` | Distributed Core, Data, Train, Tune, RLlib, and Serve compute runtime (Local Desktop clone partial; install ray wheel or re-clone cleanly.) |
