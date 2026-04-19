"""Topic tools: echo_topic, subscribe_topic, get_topic_updates, unsubscribe_topic, publish_topic."""

from __future__ import annotations

from typing import Any

from ros2_mcp.ros_node import RosNode


async def echo_topic(
    ros: RosNode,
    topic_name: str,
    msg_type_str: str,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """Wait for the next message on a topic and return it as a dict."""
    try:
        msg = await ros.echo_topic(topic_name, msg_type_str, timeout_seconds)
        if msg is None:
            return {
                "ok": False,
                "error": f"No message received on '{topic_name}' within {timeout_seconds}s. "
                         "Check that a publisher exists and the topic name/type is correct.",
            }
        return {"ok": True, "topic": topic_name, "type": msg_type_str, "message": msg}
    except ImportError as exc:
        return {"ok": False, "error": str(exc), "hint": "Ensure the message package is installed and workspace sourced."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def subscribe_topic(
    ros: RosNode,
    topic_name: str,
    msg_type_str: str,
    buffer_size: int = 100,
) -> dict[str, Any]:
    """Create a buffered subscription and return a subscription_id."""
    try:
        sub_id = ros.create_buffered_subscription(topic_name, msg_type_str, buffer_size)
        return {
            "ok": True,
            "subscription_id": sub_id,
            "topic": topic_name,
            "type": msg_type_str,
            "buffer_size": buffer_size,
        }
    except ImportError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def get_topic_updates(ros: RosNode, subscription_id: str) -> dict[str, Any]:
    """Drain buffered messages from an active subscription."""
    msgs = ros.drain_subscription(subscription_id)
    if msgs is None:
        return {"ok": False, "error": f"Unknown subscription_id '{subscription_id}'"}
    return {
        "ok": True,
        "subscription_id": subscription_id,
        "message_count": len(msgs),
        "messages": msgs,
    }


async def unsubscribe_topic(ros: RosNode, subscription_id: str) -> dict[str, Any]:
    """Cancel an active topic subscription."""
    if subscription_id not in ros._subscriptions:
        return {"ok": False, "error": f"Unknown subscription_id '{subscription_id}'"}
    ros.destroy_subscription(subscription_id)
    return {"ok": True, "subscription_id": subscription_id, "message": "Unsubscribed"}


async def publish_topic(
    ros: RosNode,
    topic_name: str,
    msg_type_str: str,
    message_dict: dict,
) -> dict[str, Any]:
    """Publish a single message to a topic."""
    try:
        from ros2_mcp.message_utils import load_message_type, dict_to_message
        from rclpy.qos import QoSProfile

        msg_type = load_message_type(msg_type_str)
        msg = msg_type()
        dict_to_message(message_dict, msg)

        pub = ros.node.create_publisher(msg_type, topic_name, QoSProfile(depth=1))
        pub.publish(msg)
        ros.node.destroy_publisher(pub)
        return {"ok": True, "topic": topic_name, "type": msg_type_str, "published": message_dict}
    except ImportError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def register(mcp, ros: RosNode):
    @mcp.tool()
    async def ros2_echo_topic(
        topic_name: str,
        msg_type_str: str,
        timeout_seconds: float = 5.0,
    ) -> dict:
        """Wait for next message on a topic. msg_type_str: 'pkg/msg/Type'."""
        return await echo_topic(ros, topic_name, msg_type_str, timeout_seconds)

    @mcp.tool()
    async def ros2_subscribe_topic(
        topic_name: str,
        msg_type_str: str,
        buffer_size: int = 100,
    ) -> dict:
        """Create buffered subscription; returns subscription_id. Use ros2_get_topic_updates to read."""
        return await subscribe_topic(ros, topic_name, msg_type_str, buffer_size)

    @mcp.tool()
    async def ros2_get_topic_updates(subscription_id: str) -> dict:
        """Drain and return buffered messages from a subscription. Messages consumed on return."""
        return await get_topic_updates(ros, subscription_id)

    @mcp.tool()
    async def ros2_unsubscribe_topic(subscription_id: str) -> dict:
        """Cancel a topic subscription and free its resources."""
        return await unsubscribe_topic(ros, subscription_id)

    @mcp.tool()
    async def ros2_publish_topic(
        topic_name: str,
        msg_type_str: str,
        message_dict: dict,
    ) -> dict:
        """Publish a single message to a topic. message_dict maps field names to values."""
        return await publish_topic(ros, topic_name, msg_type_str, message_dict)
