"""Service tools: call_service, service_info."""

from __future__ import annotations

from typing import Any

from ros2_mcp.ros_node import RosNode


async def call_service(
    ros: RosNode,
    service_name: str,
    srv_type_str: str,
    request_dict: dict | None = None,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Call a ROS2 service and return the response as a dict."""
    try:
        result = await ros.call_service(
            service_name, srv_type_str, request_dict or {}, timeout_seconds
        )
        return {"ok": True, "service": service_name, "response": result}
    except ImportError as exc:
        return {"ok": False, "error": str(exc)}
    except TimeoutError:
        return {"ok": False, "error": f"Service call timed out after {timeout_seconds}s"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def register(mcp, ros: RosNode):
    @mcp.tool()
    async def ros2_call_service(
        service_name: str,
        srv_type_str: str,
        request_dict: dict | None = None,
        timeout_seconds: float = 10.0,
    ) -> dict:
        """Call a ROS2 service. srv_type_str: 'pkg/srv/Type'. request_dict optional for empty requests."""
        return await call_service(ros, service_name, srv_type_str, request_dict, timeout_seconds)
