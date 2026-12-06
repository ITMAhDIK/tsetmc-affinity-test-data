from __future__ import annotations
import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER = "ITMAhDIK"
REPO = "tsetmc-affinity-test-data"
REF = "main"

def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Tloomberg-Investor-Affinity-Validation"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))

def download(url, target):
    request = urllib.request.Request(url, headers={"User-Agent": "Tloomberg-Investor-Affinity-Validation"})
    with urllib.request.urlopen(request, timeout=180) as response:
        target.write_bytes(response.read())

def main():
    tree_url = f"https://api.github.com/repos/{OWNER}/{REPO}/git/trees/{REF}?recursive=1"
    tree = fetch_json(tree_url)
    files = [
        item for item in tree.get("tree", [])
        if item.get("type") == "blob"
        and item.get("path", "").lower().endswith(".xlsx")
        and item.get("path") != "instrument_classification.xlsx"
    ]
    files.sort(key=lambda item: (item.get("size", 0), item["path"]))
    selected = files[:47]
    if len(selected) != 47:
        raise SystemExit(f"Expected 47 workbooks, found {len(selected)}")
    for item in selected:
        path = item["path"]
        url = "https://raw.githubusercontent.com/" + OWNER + "/" + REPO + "/" + REF + "/" + urllib.parse.quote(path)
        download(url, ROOT / Path(path).name)
        print(f"Downloaded {path} ({item.get('size', 0)} bytes)")
    classification = next((x for x in tree.get("tree", []) if x.get("path") == "instrument_classification.xlsx"), None)
    if classification:
        url = "https://raw.githubusercontent.com/" + OWNER + "/" + REPO + "/" + REF + "/instrument_classification.xlsx"
        download(url, ROOT / "instrument_classification.xlsx")
        print("Downloaded instrument_classification.xlsx as auxiliary reference")
    # Official sector registry used by Tloomberg; no sector names are inferred from symbols.
    sector_url = "https://raw.githubusercontent.com/ITMAhDIK/tsetmc_site/main/data/instrument_sectors.json"
    download(sector_url, ROOT / "instrument_sectors.json")
    print("Downloaded Tloomberg official instrument-sector registry")
    print(f"SELECTED_WORKBOOKS={len(selected)}")

if __name__ == "__main__":
    main()
