"""
Integration tests for ros2_mcp tools.

Run from a sourced ROS2 workspace:
    source /opt/ros/humble/setup.bash
    pytest test/test_ros2_mcp.py -v
"""

import asyncio
import pytest

# Shared node across all tests
@pytest.fixture(scope="module")
def ros():
    from ros2_mcp.ros_node import RosNode
    node = RosNode("ros2_mcp_test_node")
    asyncio.get_event_loop().run_until_complete(asyncio.sleep(0.5))
    yield node
    node.shutdown()


# ── message_utils ────────────────────────────────────────────────────────────

def test_load_message_type_full():
    from ros2_mcp.message_utils import load_message_type
    t = load_message_type("std_msgs/msg/String")
    msg = t()
    msg.data = "hello"
    assert msg.data == "hello"


def test_load_message_type_short():
    from ros2_mcp.message_utils import load_message_type
    t = load_message_type("std_msgs/String")
    assert t is not None


def test_load_message_type_invalid():
    from ros2_mcp.message_utils import load_message_type
    with pytest.raises(ImportError):
        load_message_type("nonexistent_pkg/msg/Foo")


def test_message_to_dict():
    from ros2_mcp.message_utils import load_message_type, message_to_dict
    t = load_message_type("std_msgs/msg/String")
    msg = t()
    msg.data = "world"
    d = message_to_dict(msg)
    assert d == {"data": "world"}


def test_load_service_type():
    from ros2_mcp.message_utils import load_service_type
    t = load_service_type("rcl_interfaces/srv/ListParameters")
    assert hasattr(t, "Request")
    assert hasattr(t, "Response")


# ── Graph tools ──────────────────────────────────────────────────────────────

def test_list_nodes(ros):
    result = asyncio.get_event_loop().run_until_complete(
        __import__("ros2_mcp.tools.graph", fromlist=["list_nodes"]).list_nodes(ros)
    )
    assert result["ok"]
    assert result["count"] >= 1
    names = [n["name"] for n in result["nodes"]]
    assert "ros2_mcp_test_node" in names


def test_list_topics(ros):
    from ros2_mcp.tools.graph import list_topics
    result = asyncio.get_event_loop().run_until_complete(list_topics(ros))
    assert result["ok"]
    assert result["count"] >= 2  # /rosout and /parameter_events always present
    topic_names = [t["topic"] for t in result["topics"]]
    assert "/rosout" in topic_names


def test_list_services(ros):
    from ros2_mcp.tools.graph import list_services
    result = asyncio.get_event_loop().run_until_complete(list_services(ros))
    assert result["ok"]
    assert result["count"] >= 1


def test_list_actions(ros):
    from ros2_mcp.tools.graph import list_actions
    result = asyncio.get_event_loop().run_until_complete(list_actions(ros))
    assert result["ok"]


def test_topic_info_rosout(ros):
    from ros2_mcp.tools.graph import topic_info
    result = asyncio.get_event_loop().run_until_complete(topic_info(ros, "/rosout"))
    assert result["ok"]
    assert result["topic"] == "/rosout"
    assert len(result["publishers"]) >= 1
    pub = result["publishers"][0]
    assert "qos" in pub
    assert "reliability" in pub["qos"]


def test_topic_info_missing(ros):
    from ros2_mcp.tools.graph import topic_info
    result = asyncio.get_event_loop().run_until_complete(
        topic_info(ros, "/this_topic_does_not_exist")
    )
    assert not result["ok"]
    assert "error" in result


def test_node_info(ros):
    from ros2_mcp.tools.graph import node_info
    result = asyncio.get_event_loop().run_until_complete(
        node_info(ros, "ros2_mcp_test_node")
    )
    assert result["ok"]
    assert result["node_name"] == "ros2_mcp_test_node"
    assert "publishers" in result
    assert "subscriptions" in result
    assert "services" in result


def test_node_info_missing(ros):
    from ros2_mcp.tools.graph import node_info
    result = asyncio.get_event_loop().run_until_complete(
        node_info(ros, "definitely_not_running_42")
    )
    assert not result["ok"]


# ── Topic tools ───────────────────────────────────────────────────────────────

def test_subscribe_drain_unsubscribe(ros):
    from ros2_mcp.tools.topics import subscribe_topic, get_topic_updates, unsubscribe_topic
    loop = asyncio.get_event_loop()

    sub = loop.run_until_complete(
        subscribe_topic(ros, "/rosout", "rcl_interfaces/msg/Log")
    )
    assert sub["ok"]
    sub_id = sub["subscription_id"]

    loop.run_until_complete(asyncio.sleep(0.3))

    updates = loop.run_until_complete(get_topic_updates(ros, sub_id))
    assert updates["ok"]
    assert "messages" in updates

    cancel = loop.run_until_complete(unsubscribe_topic(ros, sub_id))
    assert cancel["ok"]


def test_echo_topic_timeout(ros):
    from ros2_mcp.tools.topics import echo_topic
    result = asyncio.get_event_loop().run_until_complete(
        echo_topic(ros, "/rosout", "rcl_interfaces/msg/Log", timeout_seconds=0.5)
    )
    # May or may not receive a message — either way should not crash
    assert "ok" in result


def test_subscribe_bad_type(ros):
    from ros2_mcp.tools.topics import subscribe_topic
    result = asyncio.get_event_loop().run_until_complete(
        subscribe_topic(ros, "/rosout", "nonexistent_pkg/msg/BadType")
    )
    assert not result["ok"]
    assert "error" in result


# ── Params tools ──────────────────────────────────────────────────────────────

def test_get_params(ros):
    from ros2_mcp.tools.params import register
    from mcp.server.fastmcp import FastMCP

    loop = asyncio.get_event_loop()
    result = loop.run_until_complete(
        ros.get_parameters("/ros2_mcp_test_node")
    )
    assert result["ok"]
    assert "parameters" in result


def test_get_params_missing_node(ros):
    loop = asyncio.get_event_loop()
    result = loop.run_until_complete(
        ros.get_parameters("/nonexistent_node_42")
    )
    assert not result["ok"]
