"""Log capture tools: capture /rosout messages with level/node/text filtering."""

from __future__ import annotations

from ros2_mcp.ros_node import RosNode

_LEVEL_MAP = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40, "FATAL": 50}


def _parse_level(v) -> int | None:
    if v is None:
        return None
    if isinstance(v, int):
        return v
    return _LEVEL_MAP.get(str(v).upper())


def register(mcp, ros: RosNode):
    @mcp.tool()
    async def ros2_start_log_capture(buffer_size: int = 1000) -> dict:
        """Subscribe to /rosout and buffer log messages. Returns capture_id."""
        try:
            capture_id = ros.start_log_capture(buffer_size)
            return {"ok": True, "capture_id": capture_id, "buffer_size": buffer_size}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    async def ros2_get_logs(
        capture_id: str,
        level: str | None = None,
        level_min: str | None = None,
        node: str | None = None,
        search: str | None = None,
        limit: int = 100,
    ) -> dict:
        """
        Query buffered /rosout logs (non-destructive). Filters:
          level: exact level name (DEBUG/INFO/WARN/ERROR/FATAL)
          level_min: minimum level (e.g. WARN returns WARN+ERROR+FATAL)
          node: substring match on node name
          search: substring match on log message text
          limit: max entries returned (most recent)
        """
        try:
            level_exact = _parse_level(level)
            level_min_int = _parse_level(level_min)
            total, entries = ros.query_logs(
                capture_id, level_min_int, level_exact, node, search, limit
            )
            if total is None:
                return {"ok": False, "error": f"Unknown capture_id '{capture_id}'"}
            return {
                "ok": True,
                "capture_id": capture_id,
                "total_received": total,
                "returned": len(entries),
                "logs": entries,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @mcp.tool()
    async def ros2_clear_logs(capture_id: str) -> dict:
        """Clear all buffered log entries for a capture."""
        cleared = ros.clear_log_buffer(capture_id)
        if cleared is None:
            return {"ok": False, "error": f"Unknown capture_id '{capture_id}'"}
        return {"ok": True, "capture_id": capture_id, "cleared": cleared}

    @mcp.tool()
    async def ros2_stop_log_capture(capture_id: str) -> dict:
        """Stop log capture and free /rosout subscription."""
        if capture_id not in ros._log_captures:
            return {"ok": False, "error": f"Unknown capture_id '{capture_id}'"}
        ros.stop_log_capture(capture_id)
        return {"ok": True, "capture_id": capture_id}
