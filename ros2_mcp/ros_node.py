"""
ROS2 node wrapper.

Spins rclpy in a background daemon thread so FastMCP can run in the main
asyncio event loop. All rclpy operations are thread-safe: subscriptions are
created/destroyed on the rclpy thread; results are returned to asyncio callers
via asyncio.Future objects resolved from threading callbacks.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable

import rclpy
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node

log = logging.getLogger(__name__)


class RosNode:
    """Singleton wrapper around a rclpy Node, spinning in a daemon thread."""

    def __init__(self, node_name: str = "ros2_mcp_server"):
        rclpy.init()
        self._node = rclpy.create_node(node_name)
        self._executor = MultiThreadedExecutor()
        self._executor.add_node(self._node)
        self._spin_thread = threading.Thread(
            target=self._spin, daemon=True, name="rclpy-spin"
        )
        self._spin_thread.start()
        self._subscriptions: dict[str, _BufferedSub] = {}
        self._log_captures: dict[str, _LogBuffer] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop

    def _spin(self):
        try:
            self._executor.spin()
        except Exception as exc:
            log.error("rclpy executor exited: %s", exc)

    @property
    def node(self) -> Node:
        return self._node

    def shutdown(self):
        try:
            self._executor.shutdown(timeout_sec=1.0)
        except Exception:
            pass
        try:
            rclpy.try_shutdown()
        except Exception:
            pass

    # ── Graph introspection (thread-safe, no async needed) ──────────────────

    def get_topic_names_and_types(self) -> list[tuple[str, list[str]]]:
        return self._node.get_topic_names_and_types()

    def get_service_names_and_types(self) -> list[tuple[str, list[str]]]:
        return self._node.get_service_names_and_types()

    def get_node_names_and_namespaces(self) -> list[tuple[str, str]]:
        return self._node.get_node_names_and_namespaces()

    def get_action_names_and_types(self) -> list[tuple[str, list[str]]]:
        try:
            from rclpy.action import get_action_names_and_types
            return get_action_names_and_types(self._node)
        except Exception:
            return []

    def get_publishers_info_by_topic(self, topic: str):
        return self._node.get_publishers_info_by_topic(topic)

    def get_subscriptions_info_by_topic(self, topic: str):
        return self._node.get_subscriptions_info_by_topic(topic)

    def get_node_info(self, node_name: str, node_namespace: str = "/"):
        return {
            "publishers": [
                {"topic": p.topic_name, "type": p.topic_type}
                for p in self._node.get_publisher_names_and_types_by_node(
                    node_name, node_namespace
                )
            ],
            "subscriptions": [
                {"topic": s.topic_name, "type": s.topic_type}
                for s in self._node.get_subscriber_names_and_types_by_node(
                    node_name, node_namespace
                )
            ],
            "services": [
                {"service": s[0], "type": s[1]}
                for s in self._node.get_service_names_and_types_by_node(
                    node_name, node_namespace
                )
            ],
        }

    # ── Subscriptions ────────────────────────────────────────────────────────

    def create_buffered_subscription(
        self,
        topic: str,
        msg_type_str: str,
        buffer_size: int = 100,
        qos_depth: int = 10,
    ) -> str:
        """Create a buffered subscription; return a subscription ID."""
        from ros2_mcp.message_utils import load_message_type
        msg_type = load_message_type(msg_type_str)
        sub_id = str(uuid.uuid4())[:8]
        buf_sub = _BufferedSub(sub_id, topic, buffer_size)

        from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            history=HistoryPolicy.KEEP_LAST,
            depth=qos_depth,
        )

        ros_sub = self._node.create_subscription(
            msg_type,
            topic,
            buf_sub.callback,
            qos,
        )
        buf_sub._ros_sub = ros_sub
        self._subscriptions[sub_id] = buf_sub
        return sub_id

    def drain_subscription(self, sub_id: str) -> list[dict]:
        buf = self._subscriptions.get(sub_id)
        if buf is None:
            return []
        return buf.drain()

    def destroy_subscription(self, sub_id: str):
        buf = self._subscriptions.pop(sub_id, None)
        if buf and buf._ros_sub:
            self._node.destroy_subscription(buf._ros_sub)

    # ── One-shot topic echo (wait for next message) ──────────────────────────

    async def echo_topic(
        self, topic: str, msg_type_str: str, timeout_seconds: float = 5.0
    ) -> dict | None:
        """Wait for the next message on *topic* and return it as a dict."""
        from ros2_mcp.message_utils import load_message_type, message_to_dict
        from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy

        loop = asyncio.get_event_loop()
        future: asyncio.Future = loop.create_future()

        msg_type = load_message_type(msg_type_str)
        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
        )

        def _cb(msg):
            if not future.done():
                result = message_to_dict(msg)
                loop.call_soon_threadsafe(future.set_result, result)

        sub = self._node.create_subscription(msg_type, topic, _cb, qos)
        try:
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        except asyncio.TimeoutError:
            return None
        finally:
            self._node.destroy_subscription(sub)

    # ── Service call ─────────────────────────────────────────────────────────

    async def call_service(
        self,
        service_name: str,
        srv_type_str: str,
        request_dict: dict,
        timeout_seconds: float = 10.0,
    ) -> dict:
        from ros2_mcp.message_utils import load_service_type, message_to_dict, dict_to_message

        srv_type = load_service_type(srv_type_str)
        loop = asyncio.get_event_loop()
        future: asyncio.Future = loop.create_future()

        client = self._node.create_client(srv_type, service_name)
        try:
            if not client.wait_for_service(timeout_sec=3.0):
                return {"ok": False, "error": f"Service '{service_name}' not available"}

            request = srv_type.Request()
            dict_to_message(request_dict, request)

            ros_future = client.call_async(request)

            def _done_cb(f):
                try:
                    resp = f.result()
                    loop.call_soon_threadsafe(
                        future.set_result, message_to_dict(resp)
                    )
                except Exception as exc:
                    loop.call_soon_threadsafe(
                        future.set_exception, exc
                    )

            ros_future.add_done_callback(_done_cb)
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        finally:
            self._node.destroy_client(client)

    # ── Parameter access ─────────────────────────────────────────────────────

    async def get_parameters(
        self, remote_node: str, param_names: list[str] | None = None
    ) -> dict:
        from rcl_interfaces.srv import ListParameters, GetParameters
        from rcl_interfaces.msg import ParameterType

        loop = asyncio.get_event_loop()

        # List parameters if names not given
        if param_names is None:
            list_client = self._node.create_client(
                ListParameters, f"{remote_node}/list_parameters"
            )
            try:
                if not list_client.wait_for_service(timeout_sec=3.0):
                    return {"ok": False, "error": f"Node '{remote_node}' not available"}
                req = ListParameters.Request()
                req.depth = 0
                fut = loop.create_future()
                ros_fut = list_client.call_async(req)
                ros_fut.add_done_callback(
                    lambda f: loop.call_soon_threadsafe(
                        fut.set_result, [n for n in f.result().result.names]
                    )
                )
                param_names = await asyncio.wait_for(fut, timeout=5.0)
            finally:
                self._node.destroy_client(list_client)

        # Get parameter values
        get_client = self._node.create_client(
            GetParameters, f"{remote_node}/get_parameters"
        )
        try:
            if not get_client.wait_for_service(timeout_sec=3.0):
                return {"ok": False, "error": f"Node '{remote_node}' not available"}
            req = GetParameters.Request()
            req.names = param_names
            fut = loop.create_future()
            ros_fut = get_client.call_async(req)

            def _extract(f):
                params = {}
                for name, pval in zip(param_names, f.result().values):
                    t = pval.type
                    if t == ParameterType.PARAMETER_BOOL:
                        params[name] = pval.bool_value
                    elif t == ParameterType.PARAMETER_INTEGER:
                        params[name] = pval.integer_value
                    elif t == ParameterType.PARAMETER_DOUBLE:
                        params[name] = pval.double_value
                    elif t == ParameterType.PARAMETER_STRING:
                        params[name] = pval.string_value
                    elif t == ParameterType.PARAMETER_BYTE_ARRAY:
                        params[name] = list(pval.byte_array_value)
                    elif t == ParameterType.PARAMETER_BOOL_ARRAY:
                        params[name] = list(pval.bool_array_value)
                    elif t == ParameterType.PARAMETER_INTEGER_ARRAY:
                        params[name] = list(pval.integer_array_value)
                    elif t == ParameterType.PARAMETER_DOUBLE_ARRAY:
                        params[name] = list(pval.double_array_value)
                    elif t == ParameterType.PARAMETER_STRING_ARRAY:
                        params[name] = list(pval.string_array_value)
                    else:
                        params[name] = None
                loop.call_soon_threadsafe(fut.set_result, params)

            ros_fut.add_done_callback(_extract)
            result = await asyncio.wait_for(fut, timeout=5.0)
            return {"ok": True, "node": remote_node, "parameters": result}
        finally:
            self._node.destroy_client(get_client)

    # ── Log capture (/rosout) ────────────────────────────────────────────────

    def start_log_capture(self, buffer_size: int = 1000) -> str:
        """Subscribe to /rosout and buffer log entries; return a capture ID."""
        from rcl_interfaces.msg import Log
        from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy

        capture_id = str(uuid.uuid4())[:8]
        buf = _LogBuffer(capture_id, buffer_size)
        qos = QoSProfile(
            reliability=ReliabilityPolicy.RELIABLE,
            history=HistoryPolicy.KEEP_LAST,
            depth=100,
        )
        ros_sub = self._node.create_subscription(Log, "/rosout", buf.callback, qos)
        buf._ros_sub = ros_sub
        self._log_captures[capture_id] = buf
        return capture_id

    def query_logs(
        self,
        capture_id: str,
        level_min: int | None = None,
        level_exact: int | None = None,
        node_filter: str | None = None,
        search: str | None = None,
        limit: int = 100,
    ) -> tuple[int | None, list[dict] | None]:
        buf = self._log_captures.get(capture_id)
        if buf is None:
            return None, None
        return buf.query(level_min, level_exact, node_filter, search, limit)

    def clear_log_buffer(self, capture_id: str) -> int | None:
        buf = self._log_captures.get(capture_id)
        if buf is None:
            return None
        return buf.clear()

    def stop_log_capture(self, capture_id: str):
        buf = self._log_captures.pop(capture_id, None)
        if buf and buf._ros_sub:
            self._node.destroy_subscription(buf._ros_sub)

    async def set_parameter(
        self, remote_node: str, param_name: str, value: Any
    ) -> dict:
        from rcl_interfaces.srv import SetParameters
        from rcl_interfaces.msg import Parameter, ParameterValue, ParameterType

        loop = asyncio.get_event_loop()
        client = self._node.create_client(
            SetParameters, f"{remote_node}/set_parameters"
        )
        try:
            if not client.wait_for_service(timeout_sec=3.0):
                return {"ok": False, "error": f"Node '{remote_node}' not available"}

            pval = ParameterValue()
            if isinstance(value, bool):
                pval.type = ParameterType.PARAMETER_BOOL
                pval.bool_value = value
            elif isinstance(value, int):
                pval.type = ParameterType.PARAMETER_INTEGER
                pval.integer_value = value
            elif isinstance(value, float):
                pval.type = ParameterType.PARAMETER_DOUBLE
                pval.double_value = value
            elif isinstance(value, str):
                pval.type = ParameterType.PARAMETER_STRING
                pval.string_value = value
            else:
                return {"ok": False, "error": f"Unsupported value type: {type(value).__name__}"}

            req = SetParameters.Request()
            p = Parameter()
            p.name = param_name
            p.value = pval
            req.parameters = [p]

            fut = loop.create_future()
            ros_fut = client.call_async(req)
            ros_fut.add_done_callback(
                lambda f: loop.call_soon_threadsafe(
                    fut.set_result, f.result().results[0]
                )
            )
            result = await asyncio.wait_for(fut, timeout=5.0)
            return {
                "ok": result.successful,
                "node": remote_node,
                "param": param_name,
                "reason": result.reason,
            }
        finally:
            self._node.destroy_client(client)


class _LogBuffer:
    """Thread-safe ring buffer for /rosout log entries with non-destructive query."""

    _LEVELS: dict[int, str] = {10: "DEBUG", 20: "INFO", 30: "WARN", 40: "ERROR", 50: "FATAL"}

    def __init__(self, capture_id: str, maxlen: int):
        self.capture_id = capture_id
        self._buf: deque[dict] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._ros_sub = None
        self._total = 0

    def callback(self, msg):
        from ros2_mcp.message_utils import message_to_dict
        try:
            raw = message_to_dict(msg)
            level_int = raw.get("level", 20)
            stamp = raw.get("stamp", {})
            t = round(stamp.get("sec", 0) + stamp.get("nanosec", 0) / 1e9, 3)
            entry = {
                "t": t,
                "lvl": self._LEVELS.get(level_int, str(level_int)),
                "_lvl_int": level_int,
                "node": raw.get("name", ""),
                "msg": raw.get("msg", ""),
                "file": raw.get("file", ""),
                "line": raw.get("line", 0),
            }
            with self._lock:
                self._buf.append(entry)
                self._total += 1
        except Exception as exc:
            log.debug("Log buffer error: %s", exc)

    def query(
        self,
        level_min: int | None,
        level_exact: int | None,
        node_filter: str | None,
        search: str | None,
        limit: int,
    ) -> tuple[int, list[dict]]:
        with self._lock:
            items = list(self._buf)
            total = self._total
        if level_exact is not None:
            items = [e for e in items if e["_lvl_int"] == level_exact]
        elif level_min is not None:
            items = [e for e in items if e["_lvl_int"] >= level_min]
        if node_filter:
            items = [e for e in items if node_filter in e["node"]]
        if search:
            items = [e for e in items if search in e["msg"]]
        items = items[-limit:]
        return total, [{k: v for k, v in e.items() if k != "_lvl_int"} for e in items]

    def clear(self) -> int:
        with self._lock:
            count = len(self._buf)
            self._buf.clear()
            self._total = 0
        return count


class _BufferedSub:
    """Thread-safe ring buffer for incoming ROS2 messages."""

    def __init__(self, sub_id: str, topic: str, maxlen: int):
        self.sub_id = sub_id
        self.topic = topic
        self._buf: deque[dict] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._ros_sub = None

    def callback(self, msg):
        from ros2_mcp.message_utils import message_to_dict
        try:
            d = message_to_dict(msg)
            with self._lock:
                self._buf.append(d)
        except Exception as exc:
            log.debug("Buffered sub error on %s: %s", self.topic, exc)

    def drain(self) -> list[dict]:
        with self._lock:
            items = list(self._buf)
            self._buf.clear()
        return items
