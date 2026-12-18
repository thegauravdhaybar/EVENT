"""
Batch 12 tests: customer-driven sequential supplier selection workflow.

Run from the project folder (where manage.py is):

    python scripts/test_batch_12.py

To run every batch one after another:   python scripts/test_all.py
"""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.test.runner import DiscoverRunner  # noqa: E402


def main():
    runner = DiscoverRunner(verbosity=2)
    old_config = runner.setup_databases()
    try:
        suite = runner.build_suite(["event_requests.tests"])
        result = runner.run_suite(suite)
    finally:
        runner.teardown_databases(old_config)

    total = result.testsRun
    failed = len(result.failures) + len(result.errors)
    passed = total - failed
    print(f"\nBATCH 12 RESULT: {passed}/{total} passed")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
