"""Helpers shared by the CLI, the Streamlit app and the eval harness."""

from app.config import ARMS, PipelineFlags


def initial_state(question: str, dataset: str = "sales", flags: PipelineFlags | None = None, run_token: str | None = None) -> dict:
    return {
        "run_token": run_token,
        "raw_query": question,
        "dataset_name": dataset,
        "flags": (flags or ARMS["full"]).to_dict(),
        "trace": [],
        "attempts": [],
        "iteration_count": 0,
        "sql_retry_count": 0,
        "status": "pending",
    }


def run_question(graph, question: str, dataset: str = "sales", flags: PipelineFlags | None = None, run_token: str | None = None) -> dict:
    return graph.invoke(initial_state(question, dataset, flags, run_token))
