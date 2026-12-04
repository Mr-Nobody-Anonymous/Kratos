# Kratos: Autonomous Systems, Wargaming, and Tactical Control Stack

`Kratos` (`kratos-embodied`) organizes 20 open-source autopilot, ROS 2 robotics, 3D simulator, swarm coordination, and operational wargaming repositories into one installable command-and-control suite. Modeled conceptually on modern defense autonomy and operational decision platforms (such as Lattice-style multi-domain sensor-to-tasking coordination and Gotham-style mission wargaming and world modeling), `Kratos` routes high-level mission intent through simulation, threat-aware coalition planning, and strict human-in-the-loop safety gates before any flight or ground actuator receives a command.

Pairs with [All-in-One](https://github.com/Mr-Nobody-Anonymous/All-in-One) inside [kratos-all-in-one](https://github.com/Mr-Nobody-Anonymous/kratos-all-in-one), or installs and runs standalone.

## System architecture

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

## Safety defaults and honest hardware status

- **Simulation-first and HITL-gated**: `config/kratos.low_ram.json` ships with `simulation_only: true` and `require_hitl_for_kinetic: true`. When `simulation_only` is disabled, `SafetyGate` blocks kinetic actions (`arm`, `takeoff`, `land`, `fly_to`, `set_velocity`, `circle_a_point`, `follow_me`, `hardware_effect`) without explicit operator approval and clamps motion parameters (`max_velocity_mps: 2.0`, `max_altitude_delta_m: 3.0`, `max_position_step_m: 25.0`).
- **Scope of included clones**: `DroneSwarmGPT` contains an untrained PyTorch model skeleton (`MultiModalEncoder`, `DroneTransformer`, `DroneController`) that requires simulator training before live inference. `MSx` is documentation-only and links to external firmware repositories (`2K-GH/GDx` and `2K-GH/Jx`). `LLM-Based-mobile-robot-path-planning` targets legacy ROS 1 and is structured here to be adapted into ROS 2 `navigation2`. `generative_agents` contains `environment/` without `reverie/`, and `ray` is a partial clone (install `ray` via pip for cluster runs).

## Install and run standalone

```bash
git clone https://github.com/Mr-Nobody-Anonymous/Kratos.git
cd Kratos
pip install --no-deps -e .    # or ./install.sh / ./install.ps1

# Verify catalog, safety gate, and coalition planner (pure Python 3.10+ stdlib)
python -m unittest discover -s tests -v

# List all 20 repositories and callable tools
kratos catalog
kratos tools

# Inspect any repository tool or plan a bounded mission
kratos invoke --tool mavsdk_drone_agent --action inspect
kratos invoke --tool panopticon_blade_env --action inspect
kratos plan --mission "Recon northern ridge with low-battery RTB guard"

# Start the stdio MCP server (20 repo tools + kratos_plan_mission)
kratos mcp
```

For low-disk machines (~1.92 GB source trees), clone sparsely and check out only the stacks you need:

```bash
git clone --filter=blob:none --sparse https://github.com/Mr-Nobody-Anonymous/Kratos.git
cd Kratos
git sparse-checkout set src tests config scripts .github pyproject.toml README.md install.ps1 install.sh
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
