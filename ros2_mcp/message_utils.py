"""
Dynamic ROS2 message type loading and serialization.

load_message_type('std_msgs/msg/String')  → std_msgs.msg.String class
message_to_dict(msg)                       → JSON-serializable dict
dict_to_message(d, msg_instance)           → populates msg fields from dict
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

log = logging.getLogger(__name__)


def load_message_type(type_str: str):
    """
    Load a ROS2 message class from a type string.

    Accepts:
      'std_msgs/msg/String'   (full form)
      'std_msgs/String'       (short form — msg assumed)
    """
    parts = type_str.strip().split("/")
    if len(parts) == 3:
        pkg, interface_dir, name = parts
    elif len(parts) == 2:
        pkg, name = parts
        interface_dir = "msg"
    else:
        raise ValueError(f"Cannot parse message type: '{type_str}'")

    module_path = f"{pkg}.{interface_dir}"
    try:
        module = importlib.import_module(module_path)
        return getattr(module, name)
    except (ImportError, AttributeError) as exc:
        raise ImportError(
            f"Could not load '{type_str}'. "
            f"Ensure the package is built and the workspace is sourced. ({exc})"
        ) from exc


def load_service_type(type_str: str):
    """Load a ROS2 service class (srv) from a type string."""
    parts = type_str.strip().split("/")
    if len(parts) == 3:
        pkg, interface_dir, name = parts
    elif len(parts) == 2:
        pkg, name = parts
        interface_dir = "srv"
    else:
        raise ValueError(f"Cannot parse service type: '{type_str}'")

    module_path = f"{pkg}.{interface_dir}"
    try:
        module = importlib.import_module(module_path)
        return getattr(module, name)
    except (ImportError, AttributeError) as exc:
        raise ImportError(
            f"Could not load service '{type_str}'. "
            f"Ensure the package is built and the workspace is sourced. ({exc})"
        ) from exc


def message_to_dict(msg) -> dict[str, Any]:
    """
    Convert a ROS2 message to a JSON-serializable dict.

    Uses rosidl_runtime_py.convert for standard messages.
    Falls back to __slots__ iteration for unrecognized types.
    """
    try:
        from rosidl_runtime_py import convert
        from collections import OrderedDict
        d = convert.message_to_ordereddict(msg)
        return _sanitize(dict(d))
    except Exception:
        pass

    # Fallback: manual slot extraction
    result: dict[str, Any] = {}
    slots = getattr(msg, "__slots__", [])
    for slot in slots:
        name = slot.lstrip("_")
        try:
            val = getattr(msg, name)
            result[name] = _sanitize(val)
        except Exception:
            result[name] = "<unreadable>"
    return result


def dict_to_message(d: dict, msg) -> None:
    """
    Populate a ROS2 message instance from a dict (shallow, best-effort).

    Only sets top-level scalar fields; nested messages are skipped with a
    warning. Use this for simple service requests.
    """
    for key, val in d.items():
        try:
            if hasattr(msg, key):
                setattr(msg, key, val)
        except Exception as exc:
            log.debug("dict_to_message: could not set %s=%r: %s", key, val, exc)


def _sanitize(val: Any) -> Any:
    """Recursively make a value JSON-serializable."""
    if val is None:
        return None
    if isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, (bytes, bytearray)):
        return list(val)
    if isinstance(val, (list, tuple)):
        return [_sanitize(v) for v in val]
    if isinstance(val, dict):
        return {k: _sanitize(v) for k, v in val.items()}
    # OrderedDict from rosidl
    try:
        from collections import OrderedDict
        if isinstance(val, OrderedDict):
            return {k: _sanitize(v) for k, v in val.items()}
    except ImportError:
        pass
    # numpy arrays (common in sensor_msgs)
    try:
        import numpy as np
        if isinstance(val, np.ndarray):
            return val.tolist()
    except ImportError:
        pass
    # ROS2 message objects
    if hasattr(val, "__slots__"):
        return message_to_dict(val)
    # Last resort
    try:
        import json
        json.dumps(val)
        return val
    except (TypeError, ValueError):
        return str(val)
