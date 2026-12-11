"""
One-off: add the starter venue types through the admin API (batch 11).
Safe to run again: names that already exist are skipped.

    python add_venue_types.py --url http://127.0.0.1:8000 --email admin@you.com

It asks for the admin password. Uses only the Python standard library.
"""
import argparse
import getpass
import json
import urllib.error
import urllib.request
from pathlib import Path


def call(url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    request.add_header("Content-Type", "application/json")
    request.add_header("ngrok-skip-browser-warning", "1")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    api = args.url.rstrip("/") + "/api/v1"

    status, data = call(f"{api}/auth/login/", {"email": args.email, "password": getpass.getpass("Admin password: ")})
    if status != 200:
        raise SystemExit(f"Login failed ({status}): {data}")
    token = data["access"]

    _, existing = call(f"{api}/admin/catalog/venue-types/", token=token)
    existing_names = {row["name"].lower() for row in existing or []}

    rows = json.loads((Path(__file__).parent / "venue_types.json").read_text(encoding="utf-8"))
    for row in rows:
        if row["name"].lower() in existing_names:
            print(f"skip   {row['name']} (already there)")
            continue
        status, data = call(f"{api}/admin/catalog/venue-types/create/", row, token=token)
        print(f"{'added ' if status == 201 else f'FAILED {status}'} {row['name']}" + ("" if status == 201 else f" {data}"))


if __name__ == "__main__":
    main()
