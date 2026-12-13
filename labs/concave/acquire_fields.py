"""Public USGS BOU series for the exact UTC dates of the archived TBL files."""
from pathlib import Path
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

CACHE = Path("build/observations")
DATA = Path("data/concavity_2026-12-12")


def requests():
    for path in (DATA, DATA / "holdout"):
        for record in json.loads((path / "design.json").read_bytes())["sources"].values():
            if record["site"] != "tbl":
                continue
            date = record["date"]
            for name, start, end, channels, cadence, level in (
                ("b", "00:00:00", "23:59:00", "F", 60, "adjusted"),
                ("e", "00:00:00", "03:59:59", "E-E,E-N", 1, "variation"),
                ("late", "23:00:00", "23:59:59", "E-E,E-N", 1, "variation"),
            ):
                if name == 'late' and date == '2025-06-15':
                    end = '23:59:58'
                yield (CACHE / f"{date}-{name}.txt",
                       f"https://geomag.usgs.gov/ws/data/?id=BOU&starttime={date}T{start}Z&endtime={date}T{end}Z"
                       f"&elements={channels}&sampling_period={cadence}&type={level}&format=iaga2002")


def download(task):
    path, url = task
    if not path.exists():
        subprocess.run(["curl", "-fLsS", "--max-time", "65", "--retry", "2", url, "-o", str(path)], check=True)
    valid = sum(line.startswith("20") and abs(float(line.split()[3])) < 99990
                for line in path.read_text().splitlines())
    print(path.name, valid, flush=True)


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(download, requests()))
