from pathlib import Path

import pytest

from cs_eval_kit.generator import generate_tickets
from cs_eval_kit.harness import MockBackend, run_eval
from cs_eval_kit.prompts import load_prompts

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"


@pytest.fixture(scope="session")
def tickets():
    return generate_tickets()


@pytest.fixture(scope="session")
def prompts():
    return load_prompts(PROMPTS)


@pytest.fixture()
def run(tmp_path, tickets, prompts):
    """A fresh mock run in a temp runs directory: (results, run_dir, log_path)."""
    runs = tmp_path / "runs"
    results = run_eval(tickets, prompts, MockBackend(), runs)
    return results, runs / results["run_id"], runs / "decision-log.jsonl"
