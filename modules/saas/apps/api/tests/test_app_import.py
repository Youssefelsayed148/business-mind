"""The API must import in a fresh process, whatever module Python loads first.

Other tests import modules in an order that hides circular imports. This one starts a clean
interpreter and loads `app.main` and each channel module first, the way uvicorn does.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "module",
    [
        "app.main",
        "app.channels.router",
        "app.channels.outbound",
        "app.assistant.automations",
    ],
)
def test_module_imports_first_in_a_fresh_process(module: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(API_ROOT), "ENVIRONMENT": "test"},
    )
    assert result.returncode == 0, result.stderr[-800:]
