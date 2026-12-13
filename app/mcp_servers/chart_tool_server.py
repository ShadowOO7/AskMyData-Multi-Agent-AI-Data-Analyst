"""
MCP server: chart generation, exposed over stdio.

One fixed, parameterized chart function, not arbitrary LLM-generated
plotting code. Bar charts only.
"""

import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # headless - no display server needed
import matplotlib.pyplot as plt

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("chart-tool-server")

_OUTPUT_DIR = Path(__file__).parent.parent.parent / "outputs"


@mcp.tool()
def generate_bar_chart(data: list, x_field: str, y_field: str, title: str, kind: str = "bar") -> dict:
    """Generate a bar (default) or line chart PNG from a list of {x_field: ..., y_field: ...} rows.

    Args:
        data: list of row dicts (e.g. SQL/Python tool result rows).
        x_field: key to use for the category axis.
        y_field: key to use for the value axis (must be numeric).
        title: chart title.
        kind: "bar" (default) or "line" (use for dates / ordered categories).
    """
    if not data:
        return {"error": "[CHART_ERROR] No data provided.", "path": None}
    if x_field not in data[0] or y_field not in data[0]:
        return {"error": f"[CHART_ERROR] Fields not found in data. Have: {list(data[0].keys())}", "path": None}

    try:
        x_values = [str(row[x_field]) for row in data]
        y_values = [float(row[y_field]) for row in data]
    except (TypeError, ValueError) as e:
        return {"error": f"[CHART_ERROR] y_field values aren't numeric: {e}", "path": None}

    _OUTPUT_DIR.mkdir(exist_ok=True)
    filename = f"chart_{int(time.time() * 1000)}.png"
    path = _OUTPUT_DIR / filename

    ink, orange, card = "#2A2118", "#E8590C", "#FFFDF6"
    fig, ax = plt.subplots(figsize=(8, 4.6), facecolor=card)
    ax.set_facecolor(card)
    if kind == "line":
        pairs = sorted(zip(x_values, y_values))                    # ISO dates and months sort correctly as text
        x_values, y_values = [p[0] for p in pairs], [p[1] for p in pairs]
        ax.plot(x_values, y_values, color=orange, linewidth=2.2, marker="o", markersize=6, markeredgecolor=ink, markeredgewidth=1.1)
    else:
        ax.bar(x_values, y_values, color=orange, edgecolor=ink, linewidth=1.2)
    ax.set_xlabel(x_field, color=ink)
    ax.set_ylabel(y_field, color=ink)
    ax.set_title(title, color=ink, fontsize=11, loc="left", pad=10)
    ax.tick_params(colors=ink, labelsize=9)
    ax.yaxis.grid(True, color="#CDBFA3", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(ink)
    if len(x_values) > 6:
        plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)

    return {"error": None, "path": str(path)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
