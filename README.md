# Kratos

Embodied robotics, autopilot, swarm control, and tactical wargaming repository index. Designed to pair with `All-in-One` via `kratos-all-in-one`.

All 20 upstream repositories are pinned as Git submodules by exact commit SHA so cloning this index stays lightweight and reproducible.

## Repositories (20)

| Repository | Category | Footprint | Local clone state | Purpose |
|---|---|---|---|---|
| `AirSim` | `simulation_3d` | `heavy` | `complete` | Unreal/Unity drone and car simulator with MAVLink, PythonClient, and ROS/ROS2 bridges |
| `ardupilot` | `autopilot` | `heavy` | `complete` | ArduCopter, ArduPlane, Rover, ArduSub, and SITL autopilot firmware |
| `ardupilot_gazebo` | `simulation_3d` | `medium` | `complete` | Gazebo Garden/Harmonic/Ionic/Jetty plugin for ArduPilot SITL |
| `DroneSwarmGPT` | `embodied_llm` | `medium` | `untrained_skeleton` | PyTorch MultiModalEncoder, DroneTransformer, and DroneController skeleton (untrained weights, no MAVLink bridge) |
| `embodied-drone-agents` | `embodied_llm` | `light` | `complete` | AutoGen DroneControlAgent with MAVSDK skills for PX4 Gazebo SITL |
| `generative_agents` | `social_sim` | `medium` | `incomplete_clone` | Smallville generative agents repo (local clone missing reverie/ backend; environment/ present) |
| `linorobot2` | `ros2_robotics` | `medium` | `complete` | ROS 2 Jazzy mobile robot stack (2WD, 4WD, Mecanum) with SLAM Toolbox and Nav2 |
| `LLM-Based-mobile-robot-path-planning` | `embodied_llm` | `light` | `legacy_ros1` | ROS 1 TurtleBot3 Gazebo waypoint planner using Ollama and voice commands |
| `MSx` | `hardware_docs` | `tiny` | `docs_only` | Mobile Suppression Experimental 2.4GHz ECM platform docs (firmware lives in external 2K-GH/GDx and 2K-GH/Jx) |
| `multi-agentic-drone` | `swarm_sim` | `light` | `complete` | 2D grid drone swarm sim with GPT-4o CentralStrategist, DroneAgent, fog-of-war, battery, and HSS threats |
| `navigation2` | `ros2_robotics` | `heavy` | `complete` | ROS 2 Nav2 autonomous navigation stack (costmaps, planners, behavior trees, collision monitor) |
| `panopticon` | `wargame_sim` | `light` | `complete` | BLADE web military simulation platform with Gymnasium environment, scenarios, and missions |
| `PX4-Autopilot` | `autopilot` | `heavy` | `complete` | PX4 autopilot stack with uORB/DDS middleware and Gazebo SITL |
| `ray` | `distributed_compute` | `heavy` | `incomplete_clone` | Ray Core/Train/Tune/RLlib/Serve framework (local clone is partial; prefer pip install ray) |
| `rbot` | `ros2_robotics` | `medium` | `complete` | ROS 2 Jazzy and Gazebo Harmonic AMR simulation stack combining ros2_control, SLAM, and Nav2 |
| `ros2_control` | `ros2_robotics` | `medium` | `complete` | ROS 2 real-time hardware abstraction and controller manager |
| `SMART-LLM` | `embodied_llm` | `light` | `complete` | Multi-robot LLM task decomposition, coalition formation, and task allocation for AI2-THOR |
| `snowglobe` | `wargame_sim` | `light` | `complete` | IQT Labs LLM open-ended text wargame engine with Control, Player, and RAG tools |
| `WarAgent` | `wargame_sim` | `light` | `working_tree_deleted` | Historical conflict multi-agent simulation (local working tree deleted; restore with git checkout -- .) |
| `WargamesAI` | `wargame_sim` | `light` | `complete` | LLM wargaming toolkit with GameRunner, Umpire, PDF persona extraction, and dice/card rules |

## Selective checkout (low disk and RAM)

Avoid initializing every heavy submodule at once on constrained machines:

```bash
# Clone the index only (tiny download)
git clone https://github.com/Mr-Nobody-Anonymous/Kratos.git
cd Kratos

# Initialize only the modules you need
git submodule update --init --depth 1 <repo-name>
```

Check `repos.manifest.json` for upstream URLs, pinned commits, resource footprints, and notes on incomplete or docs-only repositories.
