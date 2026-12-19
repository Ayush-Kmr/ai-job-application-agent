"""Where every handled job is logged: a Google Sheet (CI) or CSV files (local runs).

The Google side uses only the `drive.file` scope: the agent can see and edit only the spreadsheet and folders it
created itself, nothing else in the Drive. Because that scope is non-sensitive, the OAuth app can be set to
"In production" without Google's review, so the refresh token does not expire after 7 days.
The sheet doubles as the run state: a job ID or apply URL already in any tab is never handled again.
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

IST = timezone(timedelta(hours=5, minutes=30))
TABS = ("Applied", "Dry_Run", "Manual_Pending", "Rejected")
COLUMNS = ("Job_ID", "Logged_At", "Company", "Title", "Location", "Posted_At", "ATS", "Fit_Score", "AI_Score",
           "Status", "Reason", "Apply_URL", "Resume_PDF", "Screenshot", "Missing_Must_Haves", "Resume_Notes",
           "Compat_Before", "Compat_After", "Compat_Rating", "Keywords_Not_Claimed", "Compat_Report")
_URL_COL = "L"  # Apply_URL
SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def now_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")


def today_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


class Tracker(Protocol):
    def seen(self) -> tuple[set[str], set[str]]: ...
    def count_today(self, tab: str) -> int: ...
    def record(self, tab: str, row: dict) -> None: ...
    def upload(self, path: Path, kind: str) -> str: ...


class LocalTracker:
    def __init__(self, out_dir: Path):
        self.dir = out_dir / "tracker"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _rows(self, tab: str) -> list[dict]:
        path = self.dir / f"{tab}.csv"
        if not path.exists():
            return []
        with path.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def seen(self) -> tuple[set[str], set[str]]:
        rows = [r for tab in TABS for r in self._rows(tab)]
        return {r["Job_ID"] for r in rows}, {r["Apply_URL"] for r in rows}

    def count_today(self, tab: str) -> int:
        return sum(1 for r in self._rows(tab) if r["Logged_At"].startswith(today_ist()))

    def record(self, tab: str, row: dict) -> None:
        path = self.dir / f"{tab}.csv"
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            if new:
                writer.writeheader()
            writer.writerow({c: row.get(c, "") for c in COLUMNS})

    def upload(self, path: Path, kind: str) -> str:
        return str(path)


class SheetsTracker:
    def __init__(self, title: str, folder_name: str):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        info = json.loads(os.environ["GOOGLE_OAUTH_JSON"])
        creds = Credentials(None, refresh_token=info["refresh_token"], client_id=info["client_id"],
                            client_secret=info["client_secret"], token_uri="https://oauth2.googleapis.com/token",
                            scopes=SCOPES)
        self.drive = build("drive", "v3", credentials=creds, cache_discovery=False)
        self.sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
        self.folder = self._find_or_create_folder(folder_name, None)
        self.subfolders = {k: self._find_or_create_folder(k, self.folder) for k in ("Resumes", "Screenshots")}
        self.sheet_id = self._find_or_create_sheet(title)
        self._rows_cache: dict[str, list[list[str]]] = {}

    # --- Drive helpers -------------------------------------------------------------------------------------------
    def _find(self, name: str, mime: str, parent: str | None) -> str | None:
        q = f"name = '{name.replace(chr(39), chr(92) + chr(39))}' and mimeType = '{mime}' and trashed = false"
        if parent:
            q += f" and '{parent}' in parents"
        files = self.drive.files().list(q=q, spaces="drive", fields="files(id)", pageSize=1).execute().get("files")
        return files[0]["id"] if files else None

    def _find_or_create_folder(self, name: str, parent: str | None) -> str:
        mime = "application/vnd.google-apps.folder"
        found = self._find(name, mime, parent)
        if found:
            return found
        body = {"name": name, "mimeType": mime, **({"parents": [parent]} if parent else {})}
        return self.drive.files().create(body=body, fields="id").execute()["id"]

    def _find_or_create_sheet(self, title: str) -> str:
        found = self._find(title, "application/vnd.google-apps.spreadsheet", self.folder)
        if not found:
            body = {"properties": {"title": title}, "sheets": [{"properties": {"title": t}} for t in TABS]}
            found = self.sheets.spreadsheets().create(body=body, fields="spreadsheetId").execute()["spreadsheetId"]
            self.drive.files().update(fileId=found, addParents=self.folder, fields="id").execute()
        meta = self.sheets.spreadsheets().get(spreadsheetId=found, fields="sheets.properties.title").execute()
        have = {s["properties"]["title"] for s in meta.get("sheets", [])}
        missing = [t for t in TABS if t not in have]
        if missing:
            self.sheets.spreadsheets().batchUpdate(spreadsheetId=found, body={
                "requests": [{"addSheet": {"properties": {"title": t}}} for t in missing]}).execute()
        headers = self.sheets.spreadsheets().values().batchGet(
            spreadsheetId=found, ranges=[f"{t}!A1:A1" for t in TABS]).execute().get("valueRanges", [])
        for tab, vr in zip(TABS, headers):
            if not vr.get("values"):
                self.sheets.spreadsheets().values().update(
                    spreadsheetId=found, range=f"{tab}!A1", valueInputOption="RAW",
                    body={"values": [list(COLUMNS)]}).execute()
        return found

    # --- Tracker API ---------------------------------------------------------------------------------------------
    def seen(self) -> tuple[set[str], set[str]]:
        ranges = [f"{t}!A2:A" for t in TABS] + [f"{t}!{_URL_COL}2:{_URL_COL}" for t in TABS]
        vrs = self.sheets.spreadsheets().values().batchGet(spreadsheetId=self.sheet_id, ranges=ranges).execute()
        cols = [[r[0] for r in vr.get("values", []) if r] for vr in vrs.get("valueRanges", [])]
        half = len(TABS)
        return {v for c in cols[:half] for v in c}, {v for c in cols[half:] for v in c}

    def count_today(self, tab: str) -> int:
        vr = self.sheets.spreadsheets().values().get(spreadsheetId=self.sheet_id, range=f"{tab}!B2:B").execute()
        return sum(1 for r in vr.get("values", []) if r and r[0].startswith(today_ist()))

    def record(self, tab: str, row: dict) -> None:
        # RAW, never USER_ENTERED: a job title like "=IMPORTXML(...)" from the web must stay plain text
        self.sheets.spreadsheets().values().append(
            spreadsheetId=self.sheet_id, range=f"{tab}!A1", valueInputOption="RAW", insertDataOption="INSERT_ROWS",
            body={"values": [[str(row.get(c, "")) for c in COLUMNS]]}).execute()

    def upload(self, path: Path, kind: str) -> str:
        from googleapiclient.http import MediaFileUpload

        mime = {".pdf": "application/pdf", ".md": "text/plain"}.get(path.suffix, "image/png")
        folder = self.subfolders["Screenshots" if kind == "screenshot" else "Resumes"]
        meta = self.drive.files().create(body={"name": path.name, "parents": [folder]},
                                         media_body=MediaFileUpload(str(path), mimetype=mime),
                                         fields="webViewLink").execute()
        return meta["webViewLink"]


def make_tracker(kind: str, out_dir: Path, profile: dict) -> Tracker:
    if kind == "sheets":
        return SheetsTracker(profile.get("tracker_title", "AI Job Application Tracker"),
                             profile.get("drive_folder", "AI Job Applications"))
    return LocalTracker(out_dir)
