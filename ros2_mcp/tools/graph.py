"""Graph tools: list_nodes, list_topics, list_services, list_actions, node_info."""

from __future__ import annotations

from typing import Any

from ros2_mcp.ros_node import RosNode


def _qos_info(endpoint_info) -> str:
    qos = endpoint_info.qos_profile
    return f"{qos.reliability.name}/{qos.durability.name}/{qos.history.name}({qos.depth})"


async def list_nodes(ros: RosNode) -> dict[str, Any]:
    """Return all active ROS2 nodes."""
    try:
        pairs = ros.get_node_names_and_namespaces()
        nodes = [
            {"name": name, "namespace": ns, "full_name": f"{ns}/{name}".replace("//", "/")}
            for name, ns in pairs
        ]
        return {"ok": True, "count": len(nodes), "nodes": nodes}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def list_topics(ros: RosNode) -> dict[str, Any]:
    """Return all active topics with their message types and pub/sub counts."""
    try:
        topics = []
        for topic, types in ros.get_topic_names_and_types():
            pubs = ros.get_publishers_info_by_topic(topic)
            subs = ros.get_subscriptions_info_by_topic(topic)
            topics.append({
                "topic": topic,
                "types": types,
                "publisher_count": len(pubs),
                "subscription_count": len(subs),
            })
        topics.sort(key=lambda t: t["topic"])
        return {"ok": True, "count": len(topics), "topics": topics}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def topic_info(ros: RosNode, topic_name: str) -> dict[str, Any]:
    """Return detailed info for a single topic including QoS and all pub/sub node names."""
    try:
        all_topics = dict(ros.get_topic_names_and_types())
        if topic_name not in all_topics:
            return {"ok": False, "error": f"Topic '{topic_name}' not found"}

        pubs = ros.get_publishers_info_by_topic(topic_name)
        subs = ros.get_subscriptions_info_by_topic(topic_name)

        return {
            "ok": True,
            "topic": topic_name,
            "types": all_topics[topic_name],
            "publishers": [
                {
                    "node_name": p.node_name,
                    "node_namespace": p.node_namespace,
                    "qos": _qos_info(p),
                }
                for p in pubs
            ],
            "subscriptions": [
                {
                    "node_name": s.node_name,
                    "node_namespace": s.node_namespace,
                    "qos": _qos_info(s),
                }
                for s in subs
            ],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def list_services(ros: RosNode) -> dict[str, Any]:
    """Return all active services with their types."""
    try:
        services = [
            {"service": name, "types": types}
            for name, types in ros.get_service_names_and_types()
        ]
        services.sort(key=lambda s: s["service"])
        return {"ok": True, "count": len(services), "services": services}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def list_actions(ros: RosNode) -> dict[str, Any]:
    """Return all active actions with their types."""
    try:
        actions = [
            {"action": name, "types": types}
            for name, types in ros.get_action_names_and_types()
        ]
        actions.sort(key=lambda a: a["action"])
        return {"ok": True, "count": len(actions), "actions": actions}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def node_info(ros: RosNode, node_name: str, node_namespace: str = "/") -> dict[str, Any]:
    """
    Return a node's publishers, subscriptions, and services.

    node_name should be just the name without namespace (e.g. 'my_node').
    node_namespace defaults to '/' for root-level nodes.
    """
    try:
        # Try to find the node if not found at the given namespace
        all_nodes = ros.get_node_names_and_namespaces()
        matches = [(n, ns) for n, ns in all_nodes if n == node_name]
        if not matches:
            return {"ok": False, "error": f"Node '{node_name}' not found"}
        if len(matches) == 1:
            node_name, node_namespace = matches[0]
        elif node_namespace == "/" and len(matches) > 1:
            # Ambiguous — return all matches
            return {
                "ok": False,
                "error": f"Ambiguous node name '{node_name}'. Found in namespaces: {[ns for _, ns in matches]}. Specify node_namespace.",
            }

        pubs = ros.node.get_publisher_names_and_types_by_node(node_name, node_namespace)
        subs = ros.node.get_subscriber_names_and_types_by_node(node_name, node_namespace)
        svcs = ros.node.get_service_names_and_types_by_node(node_name, node_namespace)

        return {
            "ok": True,
            "node_name": node_name,
            "node_namespace": node_namespace,
            "publishers": [{"topic": t, "type": ty[0] if ty else "?"} for t, ty in pubs],
            "subscriptions": [{"topic": t, "type": ty[0] if ty else "?"} for t, ty in subs],
            "services": [{"service": t, "type": ty[0] if ty else "?"} for t, ty in svcs],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def register(mcp, ros: RosNode):
    @mcp.tool()
    async def ros2_list_nodes() -> dict:
        """List all active ROS2 nodes. Start here."""
        return await list_nodes(ros)

    @mcp.tool()
    async def ros2_list_topics() -> dict:
        """List all active topics with types and pub/sub counts."""
        return await list_topics(ros)

    @mcp.tool()
    async def ros2_topic_info(topic_name: str) -> dict:
        """Detailed topic info: publishers/subscribers and QoS strings. Use to diagnose QoS mismatches."""
        return await topic_info(ros, topic_name)

    @mcp.tool()
    async def ros2_list_services() -> dict:
        """List all active ROS2 services."""
        return await list_services(ros)

    @mcp.tool()
    async def ros2_list_actions() -> dict:
        """List all active ROS2 actions."""
        return await list_actions(ros)

    @mcp.tool()
    async def ros2_node_info(node_name: str, node_namespace: str = "/") -> dict:
        """Get node publishers, subscriptions, and services. node_name excludes namespace."""
        return await node_info(ros, node_name, node_namespace)
