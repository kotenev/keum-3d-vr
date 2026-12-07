"""Retain exact API response strings from GitHub connector results.

No network operations occur here. Wrapper serialization is staging only; package
metadata bytes are copied from structuredContent.content without reformatting.
Only configured run IDs, head SHA and checkout SHA may enter the package.
"""
import argparse
import json
from pathlib import Path

import collect_ci_v10 as collector


def load_one(spec):
    wrapper = collector.read(Path(spec["input"]))
    collector.require(isinstance(wrapper, dict) and not wrapper.get("isError"), "Failed connector response")
    text = wrapper.get("structuredContent", {}).get("content")
    collector.require(isinstance(text, str), "Exact structuredContent.content response text is required")
    raw = text.encode("utf-8")
    collector.require(len(raw) <= 16 * 1024 * 1024, "Oversized API response")
    value = json.loads(raw)
    relative = Path(spec["destination"])
    collector.require(not relative.is_absolute() and ".." not in relative.parts,
                      "Metadata destination must stay inside the package")
    if relative.as_posix() == "metadata/checkout-commit.json":
        collector.require(value.get("sha") == collector.CHECKOUT,
                          "Checkout response does not match the configured immutable commit")
    else:
        collector.require(len(relative.parts) == 2 and relative.parts[0] in collector.RUNS,
                          "Metadata destination is not a configured source")
        group, filename = relative.parts
        if filename == "github-run.json":
            collector.require(value.get("id") == collector.RUNS[group] and value.get("head_sha") == collector.HEAD,
                              "Run response does not match the configured source identity")
        elif filename == "github-jobs.json":
            jobs = value.get("jobs")
            collector.require(isinstance(jobs, list) and len(jobs) == value.get("total_count"),
                              "Complete unmodified jobs API response is required; pagination cannot be synthesized")
            collector.require(all(job.get("run_id") == collector.RUNS[group] and
                                  job.get("head_sha") == collector.HEAD for job in jobs),
                              "Job belongs to a different source run or head")
        elif filename == "github-artifacts.json":
            artifacts = value.get("artifacts")
            collector.require(isinstance(artifacts, list) and len(artifacts) == value.get("total_count"),
                              "Complete unmodified artifact API response is required; pagination cannot be synthesized")
            collector.require(all(item.get("workflow_run", {}).get("id") == collector.RUNS[group] and
                                  item.get("workflow_run", {}).get("head_sha") == collector.HEAD for item in artifacts),
                              "Artifact belongs to a different source run or head")
        else:
            raise ValueError("Unrecognized metadata destination: " + relative.as_posix())
    destination = collector.PACKAGE / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.read_bytes() != raw:
        collector.require(not (collector.PACKAGE / "bundle.json").exists(), "Assembled evidence is immutable")
        old = destination.read_bytes()
        collector.retain(destination.parent / "observations" /
                         (destination.stem + "." + collector.sha(old) + ".json"), old)
        temporary = destination.with_suffix(".json.tmp")
        temporary.write_bytes(raw)
        temporary.replace(destination)
    else:
        collector.retain(destination, raw)
    return {"destination": relative.as_posix(), "bytes": len(raw), "sha256": collector.sha(raw),
            "status": value.get("status"), "conclusion": value.get("conclusion")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--config", type=Path, default=collector.ROOT / "ci_v10_config.json")
    args = parser.parse_args(argv)
    collector.configure(args.config)
    specs = collector.read(args.manifest)
    collector.require(isinstance(specs, list), "Expected a list of original connector responses")
    results = [load_one(spec) for spec in specs]
    print(json.dumps({"retained_api_responses": len(results), "bytes": sum(r["bytes"] for r in results),
                      "responses": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
