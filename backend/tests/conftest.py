from pathlib import Path
import sys


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

collect_ignore = [
    "test_fixtures.py",
    "test_gmail_filter.py",
    "test_gmail_oauth.py",
    "test_keys.py",
    "test_profile_reports.py",
]
