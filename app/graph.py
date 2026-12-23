"""
Graph: Planner -> [SQL Agent | Python Agent] -> Validator -> [retry SQL Agent | Chart Agent | Interpreter].

The branching decisions live in app/routers.py. Ablation flags travel in state["flags"]
(see app/config.py), so one compiled graph serves every arm.
"""

from langgraph.graph import StateGraph, START, END

from app.agents.chart_agent import chart_agent_node
from app.agents.interpreter import interpreter_node
from app.agents.planner import planner_node
from app.agents.python_agent import python_agent_node
from app.agents.sql_agent import sql_agent_node
from app.agents.validator import validator_node
from app.routers import route_after_planning, route_after_validation
from app.state import GraphState
from app.runtime import measured, rewrite
from app import facts


def summary(state):
    if state.get("interactive"):
        from app.narration import check_narration

        draft = facts.interpreter_node(state)
        checked = facts.fact_checker({**state, **draft})
        if state.get("validated"):
            checked["narration_check"] = check_narration(
                checked["final_answer"], state["sql_result"]
            ).to_dict()
        return {**draft, **checked}
    return interpreter_node(state)


def build_graph():
    graph = StateGraph(GraphState)
    graph.add_node("planner", measured(planner_node))
    graph.add_node("sql_agent", measured(sql_agent_node))
    graph.add_node("python_agent", measured(python_agent_node))
    graph.add_node("validator", measured(validator_node))
    graph.add_node("chart_agent", measured(chart_agent_node))
    graph.add_node("interpreter", measured(summary))

    graph.add_node("rewrite", measured(rewrite))
    graph.add_edge(START, "rewrite")
    graph.add_edge("rewrite", "planner")
    graph.add_conditional_edges(
        "planner", route_after_planning, {"sql": "sql_agent", "python": "python_agent"}
    )
    graph.add_edge("sql_agent", "validator")
    graph.add_edge("python_agent", "validator")
    graph.add_conditional_edges(
        "validator",
        route_after_validation,
        {"retry": "sql_agent", "chart": "chart_agent", "interpret": "interpreter"},
    )
    graph.add_edge("chart_agent", "interpreter")
    graph.add_edge("interpreter", END)
    return graph.compile()
