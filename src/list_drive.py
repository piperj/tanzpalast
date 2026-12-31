#!/usr/bin/env python3
"""Scan a Drive folder tree and write data/drive-index.json.

Usage:
    TANZPALAST_DRIVE_ROOT=<folder-id> uv run python src/list_drive.py
"""
import json
import os
import sys
import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

ROOT = Path(__file__).parent.parent
TOKEN_PATH = ROOT / "token.json"
INDEX_PATH = ROOT / "data" / "drive-index.json"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]

DEFAULT_SYNC_TIMEOUT = 300  # seconds to wait for Drive to converge after a write
SYNC_POLL_INTERVAL = 10


def get_root_id() -> str | None:
    root_id = os.environ.get("TANZPALAST_DRIVE_ROOT")
    if not root_id:
        print("ERROR: set TANZPALAST_DRIVE_ROOT to your Drive folder ID", file=sys.stderr)
    return root_id


def get_drive_service(token_path=TOKEN_PATH):
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    return build("drive", "v3", credentials=creds)


def list_videos(service, folder_id, path=""):
    results = []
    page_token = None
    while True:
        response = service.files().list(
            q=f"'{folder_id}' in parents and trashed=false",
            fields="nextPageToken, files(id, name, mimeType)",
            pageSize=1000,
            pageToken=page_token,
        ).execute()
        for item in response.get("files", []):
            item_path = f"{path}/{item['name']}" if path else item["name"]
            if item["mimeType"] == "application/vnd.google-apps.folder":
                results.extend(list_videos(service, item["id"], item_path))
            elif item["mimeType"].startswith("video/"):
                results.append({
                    "name": item["name"],
                    "id": item["id"],
                    "drive_path": item_path,
                })
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return results


def write_index(items, path=INDEX_PATH):
    index = {}
    for item in items:
        name = item["name"]
        if name in index:
            print(f"ERROR: duplicate filename '{name}':", file=sys.stderr)
            print(f"  {index[name]['drive_path']}", file=sys.stderr)
            print(f"  {item['drive_path']}", file=sys.stderr)
            sys.exit(1)
        index[name] = {
            "id": item["id"],
            "drive_path": item["drive_path"],
        }
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    with path.open("w") as f:
        json.dump(index, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"Wrote {len(index)} videos → {path}")
    return index


def wait_for_sync(names: set[str], timeout: int = DEFAULT_SYNC_TIMEOUT,
                   poll_interval: int = SYNC_POLL_INTERVAL) -> bool:
    """Poll Drive until every filename in `names` appears in a fresh listing,
    writing data/drive-index.json on each pass. Useful right after a write
    that changes a file's Drive ID (e.g. replacing a file's content in place
    gets treated as delete+recreate, not an in-place edit, so the new ID
    isn't visible until the upload finishes). Returns False on timeout — the
    caller still ends up with whatever's freshest; a subsequent build will
    just name exactly what's still missing.

    Also keeps waiting while any `*.compact.*` temp file is still listed:
    a name showing up isn't proof Drive has settled if a leftover temp
    upload is still there to be deleted.
    """
    root_id = get_root_id()
    if not root_id:
        return False

    service = get_drive_service()
    deadline = time.monotonic() + timeout
    waited = 0
    while True:
        index = write_index(list_videos(service, root_id))
        pending = (names - index.keys()) | {n for n in index if ".compact." in n}
        if not pending:
            return True
        if time.monotonic() >= deadline:
            print(f"  ! Drive still hasn't synced {len(pending)} file(s) after {timeout}s: "
                  f"{', '.join(sorted(pending))}", file=sys.stderr)
            return False
        print(f"  waiting for Drive to finish syncing {len(pending)} file(s)... ({waited}s)")
        time.sleep(poll_interval)
        waited += poll_interval


def main():
    root_id = get_root_id()
    if not root_id:
        sys.exit(1)
    service = get_drive_service()
    print("Scanning Drive...")
    items = list_videos(service, root_id)
    write_index(items)


if __name__ == "__main__":
    main()
