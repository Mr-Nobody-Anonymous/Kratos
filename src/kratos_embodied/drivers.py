"""Optional simulator drivers. Imports are lazy; native transports require separate validation."""

from __future__ import annotations

import importlib
import math
import os
import threading
import time
from pathlib import Path

from .missions import MissionStore, preview


class MockDriver:
    name = "mock_grid"
    features = ["navigate", "status", "abort"]

    def __init__(self, directory: Path):
        self.store = MissionStore(directory / "mock.sqlite3")

    def start(self, spec: dict) -> str:
        state = self.store.create(spec)
        self.store.control(state["id"], "start")
        return state["id"]

    def poll(self, job: str) -> dict:
        state = self.store.step(job)
        return {
            "status": state["status"],
            "telemetry": {
                "position": state["position"],
                "frame": "grid_enu_m",
                "battery_percent": state["battery"],
                "timestamp": time.time(),
            },
            "outcome": state["outcome"],
        }

    def abort(self, job: str) -> None:
        if self.store.get(job)["status"] not in {"completed", "aborted", "failed"}:
            self.store.control(job, "abort")


class AirSimDriver:
    """AirSim multirotor RPC only, relative local-NED paths; never MAVLink or serial."""

    name = "airsim_native_unverified"
    features = ["navigate", "status", "abort"]

    def __init__(self):
        self.module = importlib.import_module("airsim")
        self.client = self.module.MultirotorClient(
            ip="127.0.0.1", port=41451, timeout_value=5
        )
        self.client.confirmConnection()
        self.jobs = {}
        self.lock = threading.RLock()

    def start(self, spec: dict) -> str:
        plan = preview(spec)
        spec = plan["spec"]
        if any(j["status"] == "running" for j in self.jobs.values()):
            raise ValueError("Only one vehicle job at a time")
        import uuid

        job = uuid.uuid4().hex
        self.jobs[job] = {"status": "running", "aborted": False}

        def run():
            try:
                with self.lock:
                    if self.jobs[job]["aborted"]:
                        return
                    self.client.enableApiControl(True)
                    self.client.armDisarm(True)
                    taking_off = self.client.takeoffAsync(timeout_sec=10)
                taking_off.join()
                if self.jobs[job]["aborted"]:
                    return
                state = self.client.getMultirotorState()
                origin = state.kinematics_estimated.position
                z = origin.z_val  # Keep simulator takeoff altitude; no GPS/world coordinate conversion.
                sx, sy = spec["start"]
                path = [
                    self.module.Vector3r(
                        origin.x_val + (p[1] - sy), origin.y_val + (p[0] - sx), z
                    )
                    for p in plan["route"]
                ]
                with self.lock:
                    if self.jobs[job]["aborted"]:
                        return
                    moving = self.client.moveOnPathAsync(
                        path,
                        spec["velocity_mps"],
                        timeout_sec=min(300, plan["duration_s"] + 30),
                    )
                moving.join()
                if not self.jobs[job]["aborted"]:
                    self.client.hoverAsync().join()
                    position = (
                        self.client.getMultirotorState().kinematics_estimated.position
                    )
                    final = path[-1]
                    reached = (
                        math.sqrt(
                            (position.x_val - final.x_val) ** 2
                            + (position.y_val - final.y_val) ** 2
                            + (position.z_val - final.z_val) ** 2
                        )
                        < 1
                    )
                    self.jobs[job]["status"] = "completed" if reached else "failed"
            except Exception:
                try:
                    self.abort(job)
                finally:
                    self.jobs[job]["status"] = "failed"

        threading.Thread(target=run, daemon=True).start()
        return job

    def poll(self, job: str) -> dict:
        state = self.client.getMultirotorState()
        p = state.kinematics_estimated.position
        collision = self.client.simGetCollisionInfo().has_collided
        if collision and self.jobs[job]["status"] == "running":
            self.abort(job)
            self.jobs[job]["status"] = "failed"
        return {
            "status": self.jobs[job]["status"],
            "telemetry": {
                "position": [p.x_val, p.y_val, p.z_val],
                "frame": "local_ned_m",
                "collision": bool(collision),
                "timestamp": time.time(),
            },
            "warning": "AirSim RPC driver code is not a physically certified controller",
        }

    def abort(self, job: str) -> None:
        with self.lock:
            self.jobs[job].update(aborted=True, status="aborted")
            self.client.cancelLastTask()
            self.client.hoverAsync()


class Nav2Driver:
    """ROS 2 Jazzy NavigateThroughPoses; rejects absent clock, non-map odometry and non-sim navigator."""

    name = "nav2_jazzy_native_unverified"
    features = ["navigate", "status", "abort"]

    def __init__(self):
        self.rclpy = importlib.import_module("rclpy")
        from geometry_msgs.msg import PoseStamped
        from nav2_msgs.action import NavigateThroughPoses
        from nav_msgs.msg import Odometry
        from rcl_interfaces.srv import GetParameters
        from rclpy.action import ActionClient
        from rclpy.parameter import Parameter
        from rosgraph_msgs.msg import Clock

        self.PoseStamped = PoseStamped
        self.Goal = NavigateThroughPoses.Goal
        self.rclpy.init()
        self.node = self.rclpy.create_node(
            "kratos_simulation_bridge",
            parameter_overrides=[Parameter("use_sim_time", value=True)],
        )
        self.odom = None
        self.odom_at = 0
        self.clock_at = 0
        self.jobs = {}
        self.node.create_subscription(
            Odometry, os.environ.get("KRATOS_NAV2_ODOM_TOPIC", "/odom"), self._odom, 10
        )
        self.node.create_subscription(Clock, "/clock", self._clock, 10)
        self.action = ActionClient(
            self.node, NavigateThroughPoses, "/navigate_through_poses"
        )
        self.params = self.node.create_client(
            GetParameters, "/bt_navigator/get_parameters"
        )
        self.GetParameters = GetParameters
        threading.Thread(target=self.rclpy.spin, args=(self.node,), daemon=True).start()

    def _odom(self, message):
        self.odom = message
        self.odom_at = time.monotonic()

    def _clock(self, message):
        self.clock_at = time.monotonic()

    def start(self, spec):
        if (
            self.odom is None
            or time.monotonic() - self.odom_at > 2
            or time.monotonic() - self.clock_at > 2
            or self.odom.header.frame_id != "map"
        ):
            raise ValueError(
                "Fresh /clock and map-frame odometry required; configure a localized map-frame topic"
            )
        if any(
            not j["aborted"] and (j["result"] is None or not j["result"].done())
            for j in self.jobs.values()
        ):
            raise ValueError("Another navigation job is active")
        if not self.params.wait_for_service(timeout_sec=2):
            raise ValueError("Navigator parameters unavailable")
        req = self.GetParameters.Request()
        req.names = ["use_sim_time"]
        future = self.params.call_async(req)
        deadline = time.monotonic() + 3
        while not future.done() and time.monotonic() < deadline:
            time.sleep(0.01)
        if (
            not future.done()
            or not future.result().values
            or future.result().values[0].bool_value is not True
        ):
            raise ValueError("Navigator must explicitly use simulation time")
        if not self.action.wait_for_server(timeout_sec=2):
            raise ValueError("Nav2 action server absent")
        plan = preview(spec)
        goal = self.Goal()
        origin = self.odom.pose.pose.position
        sx, sy = spec["start"]
        for x, y in plan["route"][1:]:
            pose = self.PoseStamped()
            pose.header.frame_id = "map"
            pose.header.stamp = self.node.get_clock().now().to_msg()
            pose.pose.position.x = origin.x + x - sx
            pose.pose.position.y = origin.y + y - sy
            pose.pose.orientation.w = 1.0
            goal.poses.append(pose)
        if not goal.poses:
            raise ValueError("A navigation route needs movement")
        import uuid

        job = uuid.uuid4().hex
        self.jobs[job] = {
            "future": self.action.send_goal_async(goal),
            "handle": None,
            "result": None,
            "aborted": False,
        }
        return job

    def poll(self, job):
        item = self.jobs[job]
        if time.monotonic() - self.odom_at > 2 or time.monotonic() - self.clock_at > 2:
            self.abort(job)
            return {"status": "failed", "reason": "stale telemetry or simulation clock"}
        if item["future"].done() and item["handle"] is None:
            item["handle"] = item["future"].result()
            if not item["handle"].accepted:
                return {"status": "failed", "reason": "goal rejected"}
            item["result"] = item["handle"].get_result_async()
            if item["aborted"]:
                item["handle"].cancel_goal_async()
        if item["handle"] is not None and not item["handle"].accepted:
            return {"status": "failed", "reason": "goal rejected"}
        status = "aborted" if item["aborted"] else "running"
        if item["result"] and item["result"].done() and not item["aborted"]:
            status = "completed" if item["result"].result().status == 4 else "failed"
        p = self.odom.pose.pose.position
        return {
            "status": status,
            "telemetry": {
                "position": [p.x, p.y, p.z],
                "frame": "map_enu_m",
                "timestamp": time.time(),
            },
        }

    def abort(self, job):
        item = self.jobs[job]
        item["aborted"] = True
        if item["handle"] is not None and item["handle"].accepted:
            item["handle"].cancel_goal_async()
        else:

            def cancel_when_acknowledged(future):
                handle = future.result()
                if handle and handle.accepted:
                    handle.cancel_goal_async()

            item["future"].add_done_callback(cancel_when_acknowledged)


class TelemetryOnlyDriver:
    """No arm/takeoff/control methods are available for autopilots in this release."""

    name = "autopilot_telemetry_only"
    features = ["telemetry"]

    def __init__(self, engine):
        self.engine = engine

    def start(self, spec):
        raise ValueError("Autopilot motion commands are intentionally unsupported")

    def telemetry(self):
        if self.engine == "ardupilot_sitl":
            from pymavlink import mavutil

            connection = mavutil.mavlink_connection("udpin:127.0.0.1:14551")
            try:
                heartbeat = connection.wait_heartbeat(timeout=3)
                if heartbeat is None:
                    raise ValueError("No heartbeat received")
                return {
                    "heartbeat": True,
                    "system_id": connection.target_system,
                    "timestamp": time.time(),
                    "simulation_verified": False,
                }
            finally:
                connection.close()
        import asyncio

        async def read():
            from mavsdk import System

            drone = System()
            await drone.connect(system_address="udpin://127.0.0.1:14540")
            try:
                sample = await asyncio.wait_for(
                    anext(drone.telemetry.position_velocity_ned()), timeout=3
                )
                p = sample.position
                return {
                    "position": [p.north_m, p.east_m, p.down_m],
                    "frame": "local_ned_m",
                    "timestamp": time.time(),
                    "simulation_verified": False,
                }
            finally:
                # MAVSDK versions vary; no vehicle command is sent on cleanup.
                stop = getattr(drone, "_stop_mavsdk_server", None)
                if callable(stop):
                    stop()

        async def bounded_read():
            return await asyncio.wait_for(read(), timeout=8)

        return asyncio.run(bounded_read())
