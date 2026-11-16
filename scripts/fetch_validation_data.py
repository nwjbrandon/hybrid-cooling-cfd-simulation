"""Download the open measured datasets the validation cases use, into references/data/.

Usage: `uv run python scripts/fetch_validation_data.py`. Files are checked against
their published MD5 where the host gives one, and are kept out of git. They are
data only: read them, never run them.
"""

import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "references" / "data"
AGENT = {"User-Agent": "Mozilla/5.0 (validation data fetch)"}


def fetch(url: str) -> bytes:
    """Return the bytes at a URL."""
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def buckle_2026() -> None:
    """Six ceiling fans in a Singapore office, averaged hot-wire grid [Buckle26]."""
    folder = DATA / "buckle-2026-fan-array"
    folder.mkdir(parents=True, exist_ok=True)
    article = json.loads(fetch("https://api.figshare.com/v2/articles/32354610"))
    for item in article["files"]:
        if item["name"] != "airflow_data_averaged.csv":
            continue
        body = fetch(item["download_url"])
        if hashlib.md5(body).hexdigest() != item["computed_md5"]:
            raise SystemExit(f"{item['name']}: MD5 doesn't match")
        (folder / item["name"]).write_bytes(body)
        print(f"wrote {folder / item['name']}")


def liu_2018() -> None:
    """Single and double ceiling fans, air speed field [Liu18] (Dryad, CC0).

    Dryad's download routes now ask for a login (401, checked 2026-11-17): download
    Single_Fan.csv and Two_Fan.csv from https://doi.org/10.6078/D1V67R by hand into
    references/data/liu-2018-ceiling-fan/.
    """
    folder = DATA / "liu-2018-ceiling-fan"
    folder.mkdir(parents=True, exist_ok=True)
    body = fetch(
        "https://datadryad.org/api/v2/datasets/doi%3A10.6078%2FD1V67R/download"
    )
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        for name in archive.namelist():
            target = folder / Path(name).name
            if not target.name or name.endswith("/"):
                continue
            target.write_bytes(archive.read(name))
            print(f"wrote {target}")


if __name__ == "__main__":
    for fetcher in (buckle_2026, liu_2018):
        try:
            fetcher()
        except Exception as error:  # report and carry on with the next dataset
            print(f"{fetcher.__name__}: {error}", file=sys.stderr)
