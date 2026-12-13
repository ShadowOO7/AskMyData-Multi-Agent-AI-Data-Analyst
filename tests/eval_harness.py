"""Backward-compatible entry point: `python -m tests.eval_harness` now runs the full eval set.
The real implementation moved to evals/run_eval.py (77 questions, 2 datasets, repeats, ablation)."""

from evals.run_eval import main

if __name__ == "__main__":
    main()
