"""Repeat only unavailable downloads within one strict source-check job."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urldefrag

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "build/bibliography-remediation/page-source-checks.json"
DELAYS = (15, 45, 90)
RETRY_HTTP = {408, 429, 500, 502, 503, 504}
MATCH = {"pdf_page": "matched_page_excerpt", "html_section": "matched_section_excerpt",
         "jats_table": "matched_table_excerpt"}


def require(condition):
    if not condition:
        raise ValueError("Incomplete or inconsistent source-check attempt")


def inspect(report, code, prior):
    rows = report["results"]
    require(report["schema"] == "keum.page-source-checks.v1" and report["mode"] == "online"
            and report["ledger_modified"] is False and not report["scientific_claims_approved"]
            and not report["new_passage_reviews"] and len(rows) == report["checked_reviews"] > 0)
    counts = Counter(row["status"] for row in rows)
    require(counts == report["status_counts"] and counts["blocked"] == report["blocked_count"]
            and report["matched_count"] == len(rows) - counts["blocked"]
            and code == (2 if counts["blocked"] else 0))
    current = {}
    failed, downloaded = set(), {}
    for row in rows:
        key = tuple(row[name] for name in ("review_id", "reference_id", "concept_id",
                                           "locator_kind", "source_url", "source_version_pinned"))
        source = (urldefrag(row["source_url"])[0], row["locator_kind"])
        previous = prior.get(key)
        require(not row["ledger_modified"] and not row["scientific_support_established"]
                and not row["whole_work_reviewed"])
        if row["status"] == "blocked":
            error = row["error"]
            require(previous is None and (error in {"source_network_error", "source_timeout"}
                    or (error == "source_http_error" and row.get("http_status") in RETRY_HTTP)))
            failed.add(source)
            current[key] = None
        else:
            digest = row["observed_sha256"]
            require(row["status"] == MATCH[row["locator_kind"]] and not row.get("error")
                    and re.fullmatch("[0-9a-f]{64}", digest)
                    and (not row["source_version_pinned"] or row["digest_match"] is True)
                    and row["source_origin"] == ("local_cache" if previous else "https_download")
                    and (previous is None or previous == digest)
                    and downloaded.setdefault(source, digest) == digest)
            current[key] = digest
    require(len({key[0] for key in current}) == len(rows) and (not prior or current.keys() == prior.keys())
            and not failed.intersection(downloaded)
            and len(failed) == report["failed_source_representations"]
            and len(failed) + len(downloaded) == report["unique_source_representations"])
    return current


def run(output, *, invoke, sleep):
    """Keep the original evidence for each call and require a complete final report."""
    previous = {}
    attempts = output.parent / "source-attempts"
    try:
        if output.exists() or output.is_symlink():
            return 1
        attempts.mkdir(parents=True, exist_ok=False)
        with tempfile.TemporaryDirectory(prefix="keum-sources-") as work:
            for index in range(len(DELAYS) + 1):
                path = attempts / f"attempt-{index + 1}.json"
                code = invoke(path, Path(work))
                if code not in (0, 2):
                    return 1
                raw = path.read_bytes()
                report = json.loads(raw)
                previous = inspect(report, code, previous)
                output.write_bytes(raw)
                if code == 0:
                    return 0
                if index < len(DELAYS):
                    print(f"Unavailable sources: {report['failed_source_representations']}. "
                          f"Retry in {DELAYS[index]} s.", flush=True)
                    sleep(DELAYS[index])
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Source recheck stopped: {error}", file=sys.stderr)
        return 1
    return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", required=True)
    parser.add_argument("--fail-on-error", action="store_true", required=True)
    parser.add_argument("--timeout", type=int, choices=range(1, 121), default=60)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() != OUTPUT or OUTPUT.parent.resolve() != OUTPUT.parent:
        parser.error("Use the job's bibliography remediation directory")

    def invoke(path, cache):
        cmd = [sys.executable, "concept_engine/check_page_sources.py", "--online", "--fail-on-error",
               "--timeout", str(args.timeout), "--cache", str(cache), "--output", str(path)]
        return subprocess.run(cmd, cwd=ROOT, check=False).returncode

    return run(OUTPUT, invoke=invoke, sleep=time.sleep)


if __name__ == "__main__":
    sys.exit(main())
