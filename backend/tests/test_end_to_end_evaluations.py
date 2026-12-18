import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
TESTS_DIR = BACKEND_DIR / "tests"


@pytest.mark.parametrize(
    "script",
    [
        "test_fixtures.py",
        "test_gmail_filter.py",
        "test_gmail_oauth.py",
        "test_profile_reports.py",
    ],
)
def test_backend_evaluation_script(script):
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(BACKEND_DIR) + (
        os.pathsep + existing_pythonpath if existing_pythonpath else ""
    )
    subprocess.run(
        [sys.executable, str(TESTS_DIR / script)],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
    )


def test_frontend_report_and_stream_state():
    subprocess.run(
        ["node", "--test", str(TESTS_DIR / "frontend_state.test.cjs")],
        cwd=ROOT_DIR,
        check=True,
    )
