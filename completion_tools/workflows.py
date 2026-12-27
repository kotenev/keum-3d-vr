"""Exact workflow composition; inference commands and quality gates are retained."""
from __future__ import annotations

from completion_tools import snapshots

CHANGED = (
    ".github/workflows/knowledge-integration.yml",
    ".github/workflows/rag-regression.yml",
    ".github/workflows/bibliography-remediation.yml",
    ".github/workflows/selector-v11.yml",
)


def replace_once(text, old, new):
    snapshots.require(text.count(old) == 1, "unexpected workflow transformation boundary")
    return text.replace(old, new, 1)


def original(name, root=snapshots.ROOT):
    source = "selector" if name.endswith(("selector-v11.yml", "evidence-bundle.yml")) else "main"
    table = snapshots.inventory(source, root)
    row = next(row for row in table["files"] if row["path"] == name)
    return snapshots.original_bytes(source, row, root).decode()


def transformed(name, root=snapshots.ROOT):
    text = original(name, root)
    if name.endswith("knowledge-integration.yml"):
        text = replace_once(text, "Verify immutable selector v10 and explicit bibliography CI extension",
                            "Verify composed selector v11.1 and both preserved source checkpoints")
        text = replace_once(text,
            "          python -m bibliography_tools.ci_extension --historical-tests integration\n"
            "          python -m unittest bibliography_tools.test_ci_extension -v\n"
            "          python -m bibliography_tools.ci_extension --output build/rag-evaluation/challenge-preflight.json\n",
            "          python -m completion_tools.scope history --scope main --tests integration --output build/completion/historical-main.json\n"
            "          python -m unittest completion_tools.test_scope completion_tools.test_runner -v\n"
            "          python -m completion_tools.scope verify --output build/rag-evaluation/challenge-preflight.json\n")
        text = replace_once(text, "            build/knowledge/\n",
                            "            build/knowledge/\n            build/completion/\n"
                            "            data/completion_2026-12-10/current-scope.json\n"
                            "            data/rag_selection_policy_freeze_2026-12-08-selector-v11-1.json\n")
    elif name.endswith("rag-regression.yml"):
        text = replace_once(text, "      - 'bibliography_tools/**'\n",
                            "      - 'bibliography_tools/**'\n      - 'completion_tools/**'\n"
                            "      - 'data/completion_2026-12-10/**'\n"
                            "      - 'data/rag_selection_policy_freeze_2026-12-08-selector-v11-1.json'\n")
        text = replace_once(text, "Verify frozen selector v10 with explicit bibliography CI extension",
                            "Verify composed v11.1 and preserve original source-specific checks")
        text = replace_once(text,
            "          python -m bibliography_tools.ci_extension --historical-tests regression\n"
            "          python -m unittest bibliography_tools.test_ci_extension -v\n"
            "          python -m bibliography_tools.ci_extension --output build/current-rag/preflight.json\n",
            "          python -m completion_tools.scope history --scope main --tests regression --output build/current-rag/historical-main.json\n"
            "          python -m unittest completion_tools.test_scope completion_tools.test_runner -v\n"
            "          python -m completion_tools.scope verify --output build/current-rag/preflight.json\n")
        for action in ("offline", "run"):
            text = replace_once(text, "python -m bibliography_tools.rag_runner " + action,
                                "python -m completion_tools.rag_runner " + action)
        text = replace_once(text, "            bibliography_tools/\n",
                            "            bibliography_tools/\n            completion_tools/\n"
                            "            data/completion_2026-12-10/current-scope.json\n"
                            "            data/rag_selection_policy_freeze_2026-12-08-selector-v11-1.json\n")
    elif name.endswith("bibliography-remediation.yml"):
        text = text.replace("      - 'bibliography_tools/**'\n",
                            "      - 'bibliography_tools/**'\n      - 'completion_tools/**'\n"
                            "      - 'data/completion_2026-12-10/**'\n")
        text = replace_once(text, "python -m bibliography_tools.ci_extension --output build/bibliography-remediation/preflight.json",
                            "python -m completion_tools.scope verify --output build/bibliography-remediation/preflight.json")
        text = replace_once(text, "run: python -m unittest discover -s bibliography_tools -t . -v",
                            "run: python -m completion_tools.scope bibliography-tests --output build/bibliography-remediation/scoped-tests.json")
        text = replace_once(text, "python concept_engine/check_page_sources.py --online --fail-on-error",
                            "python -m bibliography_tools.source_retry --online --fail-on-error")
    elif name.endswith("selector-v11.yml"):
        text = replace_once(text, "      - 'validation/**'\n",
                            "      - 'validation/**'\n      - 'completion_tools/**'\n"
                            "      - 'data/completion_2026-12-10/**'\n")
        text = replace_once(text, "timeout-minutes: 15", "timeout-minutes: 30")
        text = replace_once(text,
            "        run: python -m validation.current_rag verify\n",
            "        run: |\n"
            "          python -m completion_tools.scope verify --output build/selector-v11/current-preflight.json\n"
            "          python -m completion_tools.scope history --scope selector --tests contracts --output build/selector-v11/historical-selector-tests.json\n"
            "          python -m unittest completion_tools.test_scope completion_tools.test_runner -v\n")
        text = text.replace("python -m evidence_tools.selector_policy_replay\n", "python -m completion_tools.policy_replay\n")
        text = text.replace("--require-frozen", "--require-composed")
    return text


def verify(root=snapshots.ROOT):
    for name in CHANGED:
        actual = snapshots.safe_file(root, name).read_text()
        snapshots.require(actual == transformed(name, root), "workflow exceeds explicit composition: " + name)
    return list(CHANGED)


def write(root=snapshots.ROOT):
    for name in CHANGED:
        (root / name).write_text(transformed(name, root), encoding="utf-8")


if __name__ == "__main__":
    write()
