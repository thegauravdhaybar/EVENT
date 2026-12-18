"""
Run every batch test script one after another and print one summary.

    python scripts/test_all.py

Each script makes and deletes its own test database, so this takes a few minutes.
"""
import re
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
BATCHES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]


def main():
    results = []
    for number in BATCHES:
        script = SCRIPTS / f"test_batch_{number}.py"
        print(f"\n>>> Running {script.name} ...", flush=True)
        process = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
        output = process.stdout + process.stderr
        match = re.search(r"BATCH \d+ RESULT: (\d+)/(\d+) passed", output)
        passed, total = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
        ok = process.returncode == 0 and match is not None
        results.append((number, passed, total, ok))
        print(f"    BATCH {number}: {passed}/{total} {'OK' if ok else 'FAILED'}")
        if not ok:
            print(output[-4000:])  # the end of the failing run, to paste back

    print("\n" + "=" * 60)
    total_passed = sum(row[1] for row in results)
    total_tests = sum(row[2] for row in results)
    for number, passed, total, ok in results:
        print(f"BATCH {number}: {passed}/{total} {'passed' if ok else 'FAILED'}")
    print(f"ALL BATCHES: {total_passed}/{total_tests} passed")
    print("=" * 60)
    sys.exit(0 if all(row[3] for row in results) else 1)


if __name__ == "__main__":
    main()
