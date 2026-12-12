"""Run the pinned IWER scenarios with the Quest Pro device and controller profile."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile

SOURCES = {"smoke_webxr": "442b1da20b64f3bbc454d7e0d00cc3acd9349e95a3a0fb5012cfe1faa69f1796",
           "smoke_webxr_graph": "c31e17d4c87f865418aad82e28fb7086cc966952b0c2b504210724a6f7aac015"}


def run(folder, browser):
    folder.mkdir(parents=True, exist_ok=True)
    records = {}
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        for name, digest in SOURCES.items():
            raw = Path(f"web_support/{name}.py").read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError(f"Review scenario changes in {name}")
            # Keep diagnostics, scenario checks and graph audit in sync.
            path = Path(temp)/f"{name}.py"
            source = raw.replace(b"metaQuest3", b"metaQuestPro")
            path.write_bytes(source)
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if name == "smoke_webxr":
                pro = module.emulator_script
            else:
                module.emulator_script = pro
            if "new IWER.XRDevice(IWER.metaQuestPro," not in module.emulator_script():
                raise RuntimeError("Wrong IWER profile")
            output = folder/name
            if module.run(output, browser):
                raise RuntimeError(f"Failed {name}")
            report = json.loads((output/"report.json").read_bytes())
            records[name] = {k: report[k] for k in ("emulator", "checks", "status", "page_errors")}
            records[name]["adapted_source_sha256"] = hashlib.sha256(source).hexdigest()
    report = dict(physical_device=False, original_sources=SOURCES, results=records)
    (folder/"summary.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    parser.add_argument("--folder", type=Path, default=Path("build/quest-pro"))
    args = parser.parse_args()
    run(args.folder, args.browser)
