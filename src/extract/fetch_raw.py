"""Download raw OpenLigaDB data and save it to data/raw/.

Each file is saved once. If a file already exists it is skipped,
so the API is never called twice for the same data.
"""
import json
import time
from pathlib import Path

import requests

BASE_URL = "https://api.openligadb.de"
RAW_DIR = Path("data/raw")
LEAGUES = ["bl1", "bl2"]
SEASONS = range(2010, 2026)  # 2010 means 2010/11, 2025 means 2025/26


def get_json(path):
    """Call one endpoint, retrying up to 3 times. Returns JSON or None."""
    url = f"{BASE_URL}/{path}"
    for attempt in range(1, 4):
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as error:
            print(f"  attempt {attempt} failed for {path}: {error}")
            time.sleep(2 * attempt)
    return None


def main():
    """Download matches and official tables for every league and season.
    Returns the number of files saved this run."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    saved = 0
    for league in LEAGUES:
        for season in SEASONS:
            jobs = {
                "matches": f"getmatchdata/{league}/{season}",
                "table": f"getbltable/{league}/{season}",
            }
            for kind, path in jobs.items():
                target = RAW_DIR / f"{league}_{season}_{kind}.json"
                if target.exists():
                    continue  # already saved, so skip
                data = get_json(path)
                time.sleep(1)  # be polite to a volunteer-run API
                if data is None:
                    print(f"SKIPPED {target.name}")
                    continue
                target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                saved += 1
                print(f"saved {target.name}")
    return saved


if __name__ == "__main__":
    main()