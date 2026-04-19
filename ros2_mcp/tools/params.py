"""Parameter tools: list_params, get_params, set_param."""

from __future__ import annotations

from typing import Any

from ros2_mcp.ros_node import RosNode


def register(mcp, ros: RosNode):
    @mcp.tool()
    async def ros2_get_params(
        node_name: str,
        param_names: list[str] | None = None,
    ) -> dict:
        """Get node parameters. Omit param_names for all. node_name includes namespace (e.g. '/ns/my_node')."""
        try:
            return await ros.get_parameters(node_name, param_names)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    async def ros2_set_param(
        node_name: str,
        param_name: str,
        value: Any,
    ) -> dict:
        """Set a node parameter at runtime. value: bool/int/float/str. node_name includes namespace."""
        try:
            return await ros.set_parameter(node_name, param_name, value)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
