"""Diagnostics, lifecycle, and TF tools."""

from __future__ import annotations

import asyncio
from typing import Any

from ros2_mcp.ros_node import RosNode


async def get_diagnostics(
    ros: RosNode,
    timeout_seconds: float = 3.0,
    min_level: int = 1,
) -> dict[str, Any]:
    """
    Subscribe to /diagnostics_agg (or /diagnostics) and return status items.

    min_level filters by DiagnosticStatus level:
      0 = OK, 1 = WARN, 2 = ERROR, 3 = STALE
    """
    try:
        from diagnostic_msgs.msg import DiagnosticArray

        # Prefer aggregated diagnostics, fall back to raw
        topics = dict(ros.get_topic_names_and_types())
        topic = (
            "/diagnostics_agg"
            if "/diagnostics_agg" in topics
            else "/diagnostics"
        )

        msg = await ros.echo_topic(topic, "diagnostic_msgs/msg/DiagnosticArray", timeout_seconds)
        if msg is None:
            return {
                "ok": False,
                "error": f"No diagnostics received on '{topic}' within {timeout_seconds}s",
                "hint": "Is a diagnostics publisher running?",
            }

        statuses = msg.get("status", [])
        filtered = [
            {
                "name": s.get("name", ""),
                "level": s.get("level", 0),
                "level_name": ["OK", "WARN", "ERROR", "STALE"][min(s.get("level", 0), 3)],
                "message": s.get("message", ""),
                "hardware_id": s.get("hardware_id", ""),
                "values": s.get("values", []),
            }
            for s in statuses
            if s.get("level", 0) >= min_level
        ]
        filtered.sort(key=lambda s: (-s["level"], s["name"]))

        return {
            "ok": True,
            "source_topic": topic,
            "total_count": len(statuses),
            "filtered_count": len(filtered),
            "min_level": min_level,
            "statuses": filtered,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def get_lifecycle_state(
    ros: RosNode,
    node_name: str,
) -> dict[str, Any]:
    """Query the lifecycle state of a managed node."""
    try:
        from lifecycle_msgs.srv import GetState

        result = await ros.call_service(
            f"{node_name}/get_state",
            "lifecycle_msgs/srv/GetState",
            {},
            timeout_seconds=5.0,
        )

        state_names = {
            0: "unknown",
            1: "unconfigured",
            2: "inactive",
            3: "active",
            4: "finalized",
        }
        state_id = result.get("current_state", {}).get("id", -1)
        return {
            "ok": True,
            "node": node_name,
            "state_id": state_id,
            "state": state_names.get(state_id, f"unknown({state_id})"),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "node": node_name}


async def get_tf_frames(
    ros: RosNode,
    timeout_seconds: float = 3.0,
) -> dict[str, Any]:
    """Collect TF transforms from /tf_static and /tf; return edges (child→parent) and root frames."""
    try:
        edges: dict[str, str] = {}  # child_frame → parent_frame

        static_id = ros.create_buffered_subscription(
            "/tf_static", "tf2_msgs/msg/TFMessage", buffer_size=200
        )
        dynamic_id = ros.create_buffered_subscription(
            "/tf", "tf2_msgs/msg/TFMessage", buffer_size=200
        )

        await asyncio.sleep(timeout_seconds)

        static_msgs = ros.drain_subscription(static_id)
        dynamic_msgs = ros.drain_subscription(dynamic_id)
        ros.destroy_subscription(static_id)
        ros.destroy_subscription(dynamic_id)

        def _extract(msgs):
            for msg in msgs:
                for tf in msg.get("transforms", []):
                    header = tf.get("header", {})
                    child = tf.get("child_frame_id", "")
                    parent = header.get("frame_id", "")
                    if child and parent:
                        edges[child] = parent

        _extract(static_msgs)
        _extract(dynamic_msgs)

        roots = sorted(set(edges.values()) - set(edges.keys()))

        return {
            "ok": True,
            "frame_count": len(edges) + len(roots),
            "roots": roots,
            "edges": edges,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def register(mcp, ros: RosNode):
    @mcp.tool()
    async def ros2_get_diagnostics(
        min_level: int = 1,
        timeout_seconds: float = 3.0,
    ) -> dict:
        """Get diagnostics from /diagnostics_agg. min_level: 0=OK, 1=WARN, 2=ERROR, 3=STALE."""
        return await get_diagnostics(ros, timeout_seconds, min_level)

    @mcp.tool()
    async def ros2_get_lifecycle_state(node_name: str) -> dict:
        """Get lifecycle state of a managed node (full name with namespace)."""
        return await get_lifecycle_state(ros, node_name)

    @mcp.tool()
    async def ros2_get_tf_frames(timeout_seconds: float = 3.0) -> dict:
        """Collect TF frame edges (child→parent) from /tf and /tf_static."""
        return await get_tf_frames(ros, timeout_seconds)
