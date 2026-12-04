"""Catalog of all 20 Kratos embodied, autopilot, robotics, and simulation repositories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class KratosRepo:
    name: str
    tool_name: str
    domain: Literal["autopilot", "ros2_robotics", "simulation_3d", "embodied_llm", "swarm_sim", "wargame_sim", "social_sim", "distributed_compute", "hardware_docs"]
    upstream_url: str
    source_modules: tuple[str, ...]
    entrypoint_hint: str
    footprint: Literal["tiny", "light", "medium", "heavy"]
    os_target: Literal["cross-platform", "linux-wsl2"]
    hitl_gated: bool = False
    caveat: str = ""


KRATOS_REPOS: tuple[KratosRepo, ...] = (
    KratosRepo("PX4-Autopilot", "px4_autopilot", "autopilot", "https://github.com/PX4/PX4-Autopilot", ("src", "msg", "srv", "boards", "launch", "Tools"), "make px4_sitl gz_x500", "heavy", "linux-wsl2", hitl_gated=True),
    KratosRepo("ardupilot", "ardupilot_sitl", "autopilot", "https://github.com/ArduPilot/ardupilot", ("ArduCopter", "ArduPlane", "Rover", "ArduSub", "libraries", "Tools"), "Tools/autotest/sim_vehicle.py -v ArduCopter", "heavy", "linux-wsl2", hitl_gated=True),
    KratosRepo("ardupilot_gazebo", "ardupilot_gazebo_sim", "simulation_3d", "https://github.com/ArduPilot/ardupilot_gazebo", ("src", "include", "models", "worlds", "config"), "gz sim -v4 -r iris_runway.sdf", "medium", "linux-wsl2"),
    KratosRepo("AirSim", "airsim_sim", "simulation_3d", "https://github.com/microsoft/AirSim", ("AirLib", "MavLinkCom", "PythonClient", "DroneServer", "ros", "ros2", "Unreal", "Unity"), "PythonClient/multirotor/hello_drone.py", "heavy", "cross-platform", hitl_gated=True),
    KratosRepo("ros2_control", "ros2_control_hw", "ros2_robotics", "https://github.com/ros-controls/ros2_control", ("controller_manager", "hardware_interface", "controller_interface", "joint_limits", "ros2controlcli"), "ros2 control list_controllers", "medium", "linux-wsl2", hitl_gated=True),
    KratosRepo("navigation2", "nav2_stack", "ros2_robotics", "https://github.com/ros-navigation/navigation2", ("nav2_bt_navigator", "nav2_planner", "nav2_mppi_controller", "nav2_costmap_2d", "nav2_collision_monitor", "nav2_simple_commander"), "ros2 launch nav2_bringup navigation_launch.py", "heavy", "linux-wsl2", hitl_gated=True),
    KratosRepo("linorobot2", "linorobot2_amr", "ros2_robotics", "https://github.com/linorobot/linorobot2", ("linorobot2_base", "linorobot2_bringup", "linorobot2_description", "linorobot2_gazebo", "linorobot2_navigation"), "ros2 launch linorobot2_gazebo gazebo.launch.py", "medium", "linux-wsl2", hitl_gated=True),
    KratosRepo("rbot", "rbot_amr_sim", "ros2_robotics", "https://github.com/rlxai/rbot", ("src", "maps", "scripts", "docker", "tests"), "ros2 launch rbot simulation.launch.py", "medium", "linux-wsl2", hitl_gated=True),
    KratosRepo("embodied-drone-agents", "mavsdk_drone_agent", "embodied_llm", "https://github.com/EmergenceAI/embodied-drone-agents", ("Agent-Drone/main.py", "Agent-Drone/agent_d/drone_control_agent.py", "Agent-Drone/agent_d/skills", "InitialAgent-D"), "python Agent-Drone/main.py", "light", "linux-wsl2", hitl_gated=True),
    KratosRepo("LLM-Based-mobile-robot-path-planning", "llm_mobile_waypoint_planner", "embodied_llm", "https://github.com/DC1one/LLM-Based-mobile-robot-path-planning", ("turtlebot3_description", "turtlebot3_simulations/turtlebot3_gazebo/scripts", "turtlebot3_simulations/turtlebot3_gazebo/launch"), "roslaunch turtlebot3_gazebo corridor_01.launch", "light", "linux-wsl2", hitl_gated=True, caveat="Legacy ROS 1 code; adapt into ROS 2 Nav2."),
    KratosRepo("multi-agentic-drone", "swarm_strategist_sim", "swarm_sim", "https://github.com/yunyus/multi-agentic-drone", ("main.py", "central_strategist.py", "drone_agent.py", "simulation_engine.py", "grid.py", "missile_system.py"), "python main.py", "light", "cross-platform"),
    KratosRepo("SMART-LLM", "smart_llm_coalition", "embodied_llm", "https://github.com/SMARTlab-Purdue/SMART-LLM", ("scripts/run_llm.py", "scripts/execute_plan.py", "resources/robots.py", "data"), "python scripts/run_llm.py --floor-plan 1", "light", "cross-platform"),
    KratosRepo("DroneSwarmGPT", "droneswarm_neural_head", "embodied_llm", "https://github.com/The-Swarm-Corporation/DroneSwarmGPT", ("drone_swarm_gpt/main.py", "drone_swarm_gpt/multi_stream_encoder.py", "example.py"), "python example.py", "medium", "cross-platform", caveat="Untrained PyTorch model skeleton; train before live use."),
    KratosRepo("MSx", "msx_hardware_bridge", "hardware_docs", "https://github.com/2K-GH/MSx", ("README.md", "pictures"), "docs-only (clone 2K-GH/GDx and 2K-GH/Jx)", "tiny", "cross-platform", hitl_gated=True, caveat="Docs-only repo; firmware lives in 2K-GH/GDx and 2K-GH/Jx."),
    KratosRepo("panopticon", "panopticon_blade_env", "wargame_sim", "https://github.com/Panopticon-AI-team/panopticon", ("gym/blade/envs/blade.py", "gym/blade/Game.py", "gym/blade/mission", "gym/blade/units", "client"), "python gym/scripts/simple_demo/demo.py", "light", "cross-platform"),
    KratosRepo("snowglobe", "snowglobe_wargame", "wargame_sim", "https://github.com/IQTLabs/snowglobe", ("src/llm_snowglobe/core/control.py", "src/llm_snowglobe/core/player.py", "src/llm_snowglobe/tools/rag.py", "examples"), "python examples/haiwire.py", "light", "cross-platform"),
    KratosRepo("WargamesAI", "wargames_ai_umpire", "wargame_sim", "https://github.com/user1342/WargamesAI", ("WargamesAI/agents/agent.py", "WargamesAI/coordination/game_runner.py", "WargamesAI/coordination/umpire.py", "WargamesAI/utils/easyRAG.py"), "python -m WargamesAI", "light", "cross-platform"),
    KratosRepo("WarAgent", "waragent_conflict_sim", "wargame_sim", "https://github.com/agiresearch/WarAgent", ("src/main.py", "src/building_blocks", "src/history_setting", "src/prompt"), "python src/main.py", "light", "cross-platform"),
    KratosRepo("generative_agents", "generative_agents_sim", "social_sim", "https://github.com/joonspk-research/generative_agents", ("environment/frontend_server/manage.py", "environment/frontend_server/static_dirs", "environment/frontend_server/storage"), "python environment/frontend_server/manage.py runserver", "medium", "cross-platform", caveat="environment/ present; reverie/ backend omitted in Desktop clone."),
    KratosRepo("ray", "ray_cluster", "distributed_compute", "https://github.com/ray-project/ray", ("python/ray", "cpp", "doc", "docker"), "ray start --head", "heavy", "cross-platform"),
)


def by_tool() -> dict[str, KratosRepo]:
    return {r.tool_name: r for r in KRATOS_REPOS}
