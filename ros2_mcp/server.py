"""
ROS2 MCP Server entry point.

Run from a sourced ROS2 workspace:
    ros2_mcp_server                          # SSE on port 8000
    ros2 launch ros2_mcp mcp_server.launch.py

Then connect any MCP client (e.g. Claude Desktop) to:
    http://localhost:8000/sse
"""

import asyncio
import logging
import signal

from mcp.server.fastmcp import FastMCP

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.WARNING)


def main():
    # Import here so rclpy.init() is called inside main() after arg parsing
    from ros2_mcp.ros_node import RosNode
    from ros2_mcp.tools import graph, topics, services, params, diagnostics, logs

    ros = RosNode("ros2_mcp_server")

    mcp = FastMCP(
        "ros2-debugger",
        instructions=(
            "ROS2 diagnostic tools. "
            "Start: ros2_list_nodes → ros2_list_topics → ros2_echo_topic. "
            "Health: ros2_get_diagnostics. "
            "Logs: ros2_start_log_capture, then ros2_get_logs with level/node/search filters. "
            "TF frames: ros2_get_tf_frames."
        ),
    )

    graph.register(mcp, ros)
    topics.register(mcp, ros)
    services.register(mcp, ros)
    params.register(mcp, ros)
    diagnostics.register(mcp, ros)
    logs.register(mcp, ros)

    # ── Resources ────────────────────────────────────────────────────────────

    @mcp.resource("ros2://system/overview")
    async def system_overview() -> str:
        """Quick overview: node count, topic count, service count."""
        import json
        nodes = await graph.list_nodes(ros)
        tpcs = await graph.list_topics(ros)
        svcs = await graph.list_services(ros)
        return json.dumps({
            "node_count": nodes.get("count", 0),
            "topic_count": tpcs.get("count", 0),
            "service_count": svcs.get("count", 0),
            "nodes": [n["full_name"] for n in nodes.get("nodes", [])],
        }, indent=2)

    @mcp.resource("ros2://topics/list")
    async def topic_list() -> str:
        """All active topics — name, type, publisher count, subscriber count."""
        import json
        return json.dumps(await graph.list_topics(ros), indent=2)

    # ── Shutdown handling ────────────────────────────────────────────────────

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    ros.set_event_loop(loop)

    def _shutdown(*_):
        log.info("Shutting down ROS2 MCP server…")
        ros.shutdown()
        loop.stop()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        mcp.run(transport="sse")
    finally:
        ros.shutdown()


if __name__ == "__main__":
    main()
