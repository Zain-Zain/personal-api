"""Save what a visitor would see into site/, then upload it to Cloudflare.

    python publish.py           build site/ and upload it
    python publish.py --build   build only, to check it first

Run it after sync.py. The database, keys and tokens never leave this computer.
"""

import os
import shutil
import subprocess
import sys
import warnings
from datetime import datetime
from pathlib import Path

warnings.filterwarnings("ignore", message="Using `httpx`")  # noise from the import below

from fastapi.testclient import TestClient  # asks the app for pages without starting a server

from app import PUBLIC_HOST, app

ROOT = Path(__file__).parent
PERIODS = [7, 30, 90, 365, 3650]  # the same as the buttons in index.html


def requests_the_page_makes():
    yield "summary"
    yield "integrations"
    yield "history?days=371"  # the year grid
    for name in ["history", "steam", "music", "github"]:
        for days in PERIODS:
            yield f"{name}?days={days}"


def build(site):
    """Write the page and every API answer into the `site` folder."""
    # Asking as the public address means the app hides whatever visitors mustn't see.
    visitor = TestClient(app, base_url=f"https://{PUBLIC_HOST}")
    shutil.rmtree(site, ignore_errors=True)
    (site / "api").mkdir(parents=True)

    for request in requests_the_page_makes():
        answer = visitor.get(f"/api/{request}")
        answer.raise_for_status()  # never upload a half-built site
        # history?days=30 is saved as history-30.json (cloudflare/worker.js undoes this)
        name = request.replace("?days=", "-")
        (site / "api" / f"{name}.json").write_bytes(answer.content)

    page = (ROOT / "static" / "index.html").read_text()
    stamp = datetime.now().strftime("Updated %d %b %Y, %H:%M")
    marker = 'id="updated"></p>'
    if marker not in page:
        raise RuntimeError("index.html has lost its 'updated' line")
    (site / "index.html").write_text(page.replace(marker, f'id="updated">{stamp}</p>'))


def main(args):
    os.environ.pop("TELEMETRY_DEMO", None)  # never publish mock data
    build(ROOT / "site")
    print("Built site/")
    if "--build" not in args:
        folder = ROOT / "cloudflare"
        subprocess.run([folder / "node_modules" / ".bin" / "wrangler", "deploy"], cwd=folder, check=True)


if __name__ == "__main__":
    main(sys.argv[1:])
