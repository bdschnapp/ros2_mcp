"""
ROS2 launch file for the MCP server.

Usage:
    ros2 launch ros2_mcp mcp_server.launch.py
    ros2 launch ros2_mcp mcp_server.launch.py port:=8080
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    port_arg = DeclareLaunchArgument(
        "port",
        default_value="8000",
        description="Port to run the MCP SSE server on",
    )

    server = ExecuteProcess(
        cmd=["ros2_mcp_server"],
        additional_env={"MCP_PORT": LaunchConfiguration("port")},
        output="screen",
    )

    return LaunchDescription([port_arg, server])
