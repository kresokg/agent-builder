"""A tiny MCP server used by the examples and tests. Run: python clock_server.py"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from mcp.server import MCPServer

server = MCPServer("clock")


@server.tool(description="Current date and time in an IANA time zone such as 'Europe/Zagreb'.")
def now(timezone_name: str = "UTC") -> str:
    tz = timezone.utc if timezone_name.upper() == "UTC" else ZoneInfo(timezone_name)
    return datetime.now(tz).isoformat(timespec="seconds")


@server.tool(description="Add two numbers.")
def add(a: float, b: float) -> float:
    return a + b


if __name__ == "__main__":
    server.run("stdio")
