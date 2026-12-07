"""Reproduce published sunflower aggregates without inventing individual observations.

Source: Swinton, Ochu and the MSI Turing's Sunflower Consortium (2016),
doi:10.1098/rsos.160091, Tables 1--4, CC BY 4.0. The optional local JATS
input revalidates the extraction; a stored extraction alone is an offline replay.
No laboratory-protocol or scientific-approval status is changed by this module.
"""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from math import comb, isclose, isfinite
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXTRACT = ROOT / "data/published_phyllotaxis_2026-12-06/tables.json"
DOI = "10.1098/rsos.160091"
SOURCE_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC4892450/fullTextXML"
TABLE_IDS = tuple("RSOS160091TB" + str(i) for i in range(1, 5))
WIDTHS = (12, 8, 3, 4)
HEADINGS = (
    ["type", "subtype", "authors", "%", "%F", "public", "%", "%F", "Schoute", "%", "Weisse", "%"],
    ["ambiguity", "Fibonacci", "Fib ×2", "Lucas", "F4", "Fib −1", "Fib +1", "other"],
    ["pair", "observations", "%"],
    ["pair type", "count", "ambiguity", "ID (parastichy pair)"],
)
BUNDLE_FILES = frozenset({"acquisition-status.json", "dryad-dataset.json", "dryad-files.json",
                          "source-acquisition.json", "source-verified-audit.json", "tables.json"})
SUBTYPES = ("Fibonacci", "Fibonacci×2", "Lucas", "F4", "Fibonacci −1", "Fibonacci +1", "other")
PAIR_SUBTYPES = {"Fibonacci ×2": "Fibonacci×2", **{s: s for s in SUBTYPES}}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def text(element):
    return " ".join("".join(element.itertext()).split())


def integer(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]*", value):
        raise ValueError(label + ": expected a nonnegative integer count")
    return int(value)


def extract_jats(raw):
    if len(raw) > 8 * 1024 * 1024 or b"\x00" in raw:
        raise ValueError("Oversize or non-UTF-8 XML is not accepted")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Only UTF-8 XML is accepted") from exc
    declaration = re.match(r"\s*<\?xml\b[^?]*\?>", decoded, flags=re.I)
    if declaration:
        encoding = re.search(r"\bencoding\s*=\s*['\"]([^'\"]+)['\"]", declaration[0], flags=re.I)
        if encoding and encoding[1].lower().replace("-", "") not in {"utf8", "ascii", "usascii"}:
            raise ValueError("Only UTF-8 XML is accepted")
    if "<!ENTITY" in decoded.upper():
        raise ValueError("Oversize or entity-bearing XML is not accepted")
    root = ET.fromstring(raw)
    dois = [text(x) for x in root.findall("./front/article-meta/article-id[@pub-id-type='doi']")]
    if dois != [DOI]:
        raise ValueError("Primary article DOI differs or is ambiguous")
    licenses = root.findall("./front/article-meta/permissions/license")
    if not any("creativecommons.org/licenses/by/4.0" in ET.tostring(x, encoding="unicode")
               for x in licenses):
        raise ValueError("Expected CC BY 4.0 source license is absent")
    tables = []
    for tid, width in zip(TABLE_IDS, WIDTHS):
        elements = root.findall(".//table-wrap[@id='" + tid + "']")
        if len(elements) != 1:
            raise ValueError("Missing or duplicate table: " + tid)
        element = elements[0]
        rows = [[text(cell) for cell in row] for row in element.findall("./table/tbody/tr")]
        headings = [text(cell) for cell in element.findall("./table/thead/tr/*")]
        if len(headings) != width or not rows or any(len(row) != width for row in rows):
            raise ValueError("Changed table shape: " + tid)
        if any(cell.get("rowspan", "1") != "1" or cell.get("colspan", "1") != "1"
               for cell in element.findall("./table/tbody/tr/*")):
            raise ValueError("Merged cells require a new extraction version")
        tables.append({"id": tid, "headings": headings, "rows": rows})
    pair_caption = text(root.find(".//table-wrap[@id='RSOS160091TB3']/caption"))
    sample_match = re.search(r"sample (\d+), a \((\d+),(\d+)\) pair", pair_caption)
    figure = root.find(".//fig[@id='RSOS160091F17']")
    if figure is None:
        raise ValueError("Missing figure 17 identity locator")
    figure_text = text(figure.find("caption"))
    figure_match = re.search(r"Sunflower (\d+)\..*?\((\d+),(\d+)\)", figure_text)
    section = root.find(".//sec[@id='s3a']")
    binomial_paragraphs = [text(p) for p in section.findall("./p") if "binomial" in text(p)]
    if len(binomial_paragraphs) != 1 or sample_match is None or figure_match is None:
        raise ValueError("Changed source locators require review")
    probability_text = binomial_paragraphs[0]
    match = re.search(r"more than (\d+) times in (\d+) trials is ([0-9.]+)×10\s*([−-]\d+)", probability_text)
    if match is None:
        raise ValueError("Cannot locate the published probability convention")
    result = {
        "schema": "keum.published-phyllotaxis-extract.v1",
        "source": {"doi": DOI, "url": SOURCE_URL, "sha256": sha(raw), "bytes": len(raw),
                   "license": "CC-BY-4.0", "pmcid": "PMC4892450",
                   "authors": ["Jonathan Swinton", "Erinma Ochu", "The MSI Turing's Sunflower Consortium"],
                   "year": 2016, "scope": "Published tables and their local textual context; no Dryad individual rows."},
        "tables": tables,
        "identity_locators": {
            "table3_caption": {"sample_id": sample_match[1], "pair": [int(sample_match[2]), int(sample_match[3])],
                               "normalized_text_sha256": sha(pair_caption.encode())},
            "figure17_caption": {"sample_id": figure_match[1], "pair": [int(figure_match[2]), int(figure_match[3])],
                                 "normalized_text_sha256": sha(figure_text.encode())}},
        "published_binomial": {"successes": int(match[1]), "trials": int(match[2]),
                               "reported_value": float(match[3]) * 10 ** int(match[4].replace("−", "-")),
                               "textual_boundary": "strictly_greater_than_observed_count",
                               "locator": "s3a/p containing binomial",
                               "normalized_text_sha256": sha(probability_text.encode())},
        "method": "Deterministic JATS extraction reviewed by an AI assistant; not independent human verification."
    }
    audit(result)
    return result


def ratio(numerator, denominator):
    if not isinstance(numerator, int) or not isinstance(denominator, int) or denominator <= 0:
        raise ValueError("Invalid count denominator")
    value = Fraction(numerator, denominator)
    return {"numerator": numerator, "denominator": denominator,
            "exact_fraction": str(value), "percent": float(value * 100)}


def binomial_upper(n, k, *, inclusive=True):
    if type(n) is not int or type(k) is not int or not 0 <= k <= n <= 10000:
        raise ValueError("Invalid exact-binomial parameters")
    return Fraction(sum(comb(n, i) for i in range(k if inclusive else k + 1, n + 1)), 2 ** n)


def audit(extraction, source_bytes=None):
    if extraction.get("schema") != "keum.published-phyllotaxis-extract.v1":
        raise ValueError("Wrong extraction schema")
    source = extraction.get("source", {})
    if source.get("doi") != DOI or source.get("license") != "CC-BY-4.0":
        raise ValueError("Wrong source identity")
    if not re.fullmatch(r"[0-9a-f]{64}", source.get("sha256", "")):
        raise ValueError("Missing source digest")
    if source_bytes is not None:
        if sha(source_bytes) != source["sha256"] or len(source_bytes) != source["bytes"]:
            raise ValueError("Source bytes differ from extraction")
        if extract_jats(source_bytes) != extraction:
            raise ValueError("Extraction does not reproduce from primary source bytes")
    tables = extraction.get("tables", [])
    if [t.get("id") for t in tables] != list(TABLE_IDS):
        raise ValueError("Missing, reordered or duplicate tables")
    for table, width, headings in zip(tables, WIDTHS, HEADINGS):
        if not table.get("rows") or len(table["headings"]) != width or any(len(r) != width for r in table["rows"]):
            raise ValueError("Table shape changed")
        if table["headings"] != headings:
            raise ValueError("Table column identity or order changed; review a new extraction version")
    findings, datasets = [], {}
    table1 = tables[0]["rows"]
    counts_by_key = {(r[0], r[1]): r for r in table1}
    expected_keys = {("any", "any"), ("Fibonacci", "any"), ("non-Fibonacci", "any")}
    expected_keys.update(("Fibonacci" if i < 4 else "non-Fibonacci", s) for i, s in enumerate(SUBTYPES))
    if len(counts_by_key) != len(table1) or set(counts_by_key) != expected_keys:
        raise ValueError("Duplicate or unknown table 1 category")
    for name, column in (("authors", 2), ("public", 5), ("schoute", 8), ("weisse", 10)):
        total = integer(counts_by_key[("any", "any")][column], name)
        counts = {s: integer(counts_by_key[("Fibonacci" if i < 4 else "non-Fibonacci", s)][column], name)
                  for i, s in enumerate(SUBTYPES)}
        structure = integer(counts_by_key[("Fibonacci", "any")][column], name)
        other = integer(counts_by_key[("non-Fibonacci", "any")][column], name)
        if total <= 0 or sum(counts.values()) != total or sum(list(counts.values())[:4]) != structure or structure + other != total:
            raise ValueError("Table 1 subtotal mismatch: " + name)
        datasets[name] = {"unit": "directional_parastichy_count", "total": total, "counts": counts,
                          "strict_fibonacci": ratio(counts["Fibonacci"], total),
                          "predefined_fibonacci_structure": ratio(structure, total),
                          "outside_predefined_structure": ratio(other, total)}
    pair_counts, marginal = [], Counter()
    pair_types = set()
    for label, count_text, printed_percent in tables[2]["rows"]:
        parts = label.split("/")
        if len(parts) != 2 or any(p not in PAIR_SUBTYPES for p in parts) or label in pair_types:
            raise ValueError("Unknown or duplicate pair category")
        pair_types.add(label)
        count = integer(count_text, label)
        pair_counts.append({"types": parts, "count": count, "published_percent": printed_percent})
        for part in parts:
            marginal[PAIR_SUBTYPES[part]] += count
    paired_heads = sum(p["count"] for p in pair_counts)
    if paired_heads <= 0:
        raise ValueError("No paired heads")
    strict_pair_count = sum(p["count"] for p in pair_counts if p["types"] == ["Fibonacci", "Fibonacci"])
    remainder = {s: datasets["authors"]["counts"][s] - marginal[s] for s in SUBTYPES}
    if any(v < 0 for v in remainder.values()):
        raise ValueError("Table 3 marginals exceed table 1 counts")
    classifications, examples, seen_ids = [], [], set()
    for label, count_text, ambiguity, raw_examples in tables[3]["rows"]:
        count = integer(count_text, label)
        classifications.append({"category": label, "count": count, "published_mean_ambiguity": ambiguity})
        matches = list(re.finditer(r"(\d+)\((\d+),(\d+)\)", raw_examples))
        if raw_examples and (len(matches) != count or re.sub(r"\d+\(\d+,\d+\)", "", raw_examples).strip(", ")):
            raise ValueError("Malformed published specimen examples")
        for match in matches:
            specimen, a, b = match[1], int(match[2]), int(match[3])
            if specimen in seen_ids or min(a, b) <= 0:
                raise ValueError("Duplicate specimen or invalid parastichy count")
            seen_ids.add(specimen)
            examples.append({"source_sample_id": specimen, "parastichy_pair_as_printed": [a, b],
                             "category": label, "larger_to_smaller_exact": str(Fraction(max(a, b), min(a, b))),
                             "selection": "Selected published examples, not a random sample or reconstructed Dryad rows."})
    classified = sum(row["count"] for row in classifications)
    if classified != paired_heads:
        findings.append({"id": "PHY-TABLE-TOTALS", "status": "unresolved_source_scope_difference",
                         "table3_total_pairs": paired_heads, "table4_total_classified": classified,
                         "difference": paired_heads - classified,
                         "meaning": "Published category totals differ. Do not invent missing rows or normalize the totals; check individual data and source scope."})
    identity = extraction["identity_locators"]
    a, b = identity["table3_caption"], identity["figure17_caption"]
    matching = [e["source_sample_id"] for e in examples if e["parastichy_pair_as_printed"] == b["pair"]]
    if a["pair"] == b["pair"] and (a["sample_id"] != b["sample_id"] or b["sample_id"] not in matching):
        findings.append({"id": "PHY-SAMPLE-IDENTITY", "status": "unresolved_source_identity_conflict",
                         "table3_caption_id": a["sample_id"], "figure17_caption_id": b["sample_id"],
                         "table4_ids_for_same_pair": matching, "pair": b["pair"],
                         "meaning": "The article assigns different IDs in separate locators. No automatic choice is made."})
    reported = extraction["published_binomial"]
    reported_value = reported.get("reported_value")
    if type(reported_value) not in (int, float) or not isfinite(reported_value) or not 0 <= reported_value <= 1:
        raise ValueError("Reported probability must be a finite numeric value in [0, 1]")
    observed_k = datasets["authors"]["counts"]["Fibonacci −1"]
    observed_n = observed_k + datasets["authors"]["counts"]["Fibonacci +1"]
    if (reported["successes"], reported["trials"]) != (observed_k, observed_n):
        raise ValueError("Probability counts differ from table 1")
    tails = {}
    for name, inclusive, doubled in (("inclusive_one_sided", True, False), ("strict_one_sided", False, False),
                                      ("inclusive_two_sided_symmetric", True, True), ("strict_doubled_tail", False, True)):
        value = binomial_upper(observed_n, observed_k, inclusive=inclusive) * (2 if doubled else 1)
        tails[name] = {"exact_fraction": str(value), "value": float(value)}
    # This source version prints 3.3×10^-5: compare at its two significant digits.
    matches = [name for name, value in tails.items()
               if isclose(float(format(value["value"], ".2g")), reported_value, rel_tol=1e-12, abs_tol=0)]
    meaning = ("The reported rounded value matches a doubled strict tail."
               if "strict_doubled_tail" in matches else
               "The reported rounded value does not match a doubled strict tail.")
    findings.append({"id": "PHY-BINOMIAL-CONVENTION", "status": "requires_tail_convention_review",
                     "reported_value": reported_value, "recomputed_tails": tails,
                     "rounding_comparison": {"significant_digits": 2, "matching_tails": matches},
                     "meaning": meaning + " The inclusive two-sided exact tail for the observed count is different. This arithmetic audit does not establish independent trials."})
    return {
        "schema": "keum.published-phyllotaxis-audit.v1", "status": "reproduced_with_open_findings",
        "source": source, "extraction_sha256": sha(encoded(extraction)),
        "source_bytes_revalidated": source_bytes is not None,
        "datasets": datasets,
        "paired_head_analysis": {"unit": "head_with_both_counts_in_table3", "total": paired_heads,
                                 "strict_fibonacci_pair": ratio(strict_pair_count, paired_heads),
                                 "categories": pair_counts, "implied_unpaired_directional_counts": remainder,
                                 "implied_unpaired_total": sum(remainder.values())},
        "table4_analysis": {"classified_count": classified, "categories": classifications,
                            "selected_example_count": len(examples), "selected_examples": examples},
        "ambiguity_percentages": {"table": tables[1], "denominators_known": False,
                                  "empty_cells_preserved": True, "counts_reconstructed": False},
        "findings": findings,
        "scope": {"individual_dryad_rows_analyzed": False, "new_laboratory_observations": 0,
                  "empirical_protocol_status_changed": False, "scientific_claims_approved": 0,
                  "confidence_intervals_computed": False, "population_prevalence_estimated": False,
                  "reason": "Directional counts can share a head; selected published examples and aggregate tables cannot supply missing sample IDs, dependence structure, or experimental treatment outcomes."}}


def verify_bundle(directory=DEFAULT_EXTRACT.parent):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest.get("schema") != "keum.published-phyllotaxis-bundle.v1":
        raise ValueError("Wrong evidence bundle schema")
    if manifest.get("primary_article_doi") != DOI or manifest.get("dataset_doi") != "10.5061/dryad.f9k77" or \
            manifest.get("full_article_republished") is not False or \
            type(manifest.get("new_own_experiment_results")) is not int or manifest["new_own_experiment_results"] != 0:
        raise ValueError("Wrong evidence bundle identity or scope")
    if not isinstance(manifest.get("files"), dict) or set(manifest["files"]) != BUNDLE_FILES:
        raise ValueError("Required evidence bundle file set differs")
    for name, digest in manifest["files"].items():
        if Path(name).name != name or name in {".", ".."}:
            raise ValueError("Invalid bundle path")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or sha((directory / name).read_bytes()) != digest:
            raise ValueError("Evidence bundle bytes differ: " + name)
    extraction = json.loads((directory / "tables.json").read_bytes())
    acquisition = json.loads((directory / "source-acquisition.json").read_bytes())
    if acquisition.get("url") != SOURCE_URL or acquisition.get("status") != 200 or \
            acquisition.get("sha256") != extraction.get("source", {}).get("sha256") or \
            acquisition.get("size") != extraction.get("source", {}).get("bytes"):
        raise ValueError("Source acquisition identity differs from extraction")
    result = audit(extraction)
    saved = json.loads((directory / "source-verified-audit.json").read_bytes())
    if saved.get("source_bytes_revalidated") is not True:
        raise ValueError("Historical verification record is missing")
    saved["source_bytes_revalidated"] = False
    if saved != result:
        raise ValueError("Stored historical audit does not reproduce")
    return {"schema": "keum.published-phyllotaxis-replay.v1", "status": "passed",
            "source_bytes_revalidated": False, "historical_source_verification_replayed": True,
            "verified_bundle_files": len(manifest["files"]), "audit": result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    extract = sub.add_parser("extract")
    extract.add_argument("--source", type=Path, required=True)
    extract.add_argument("--output", type=Path, required=True)
    check = sub.add_parser("audit")
    check.add_argument("--extract", type=Path, default=DEFAULT_EXTRACT)
    check.add_argument("--source", type=Path)
    check.add_argument("--output", type=Path)
    verify = sub.add_parser("verify")
    verify.add_argument("--bundle", type=Path, default=DEFAULT_EXTRACT.parent)
    verify.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.command == "extract":
        result = extract_jats(args.source.read_bytes())
    elif args.command == "verify":
        result = verify_bundle(args.bundle)
    else:
        result = audit(json.loads(args.extract.read_bytes()), args.source.read_bytes() if args.source else None)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(encoded(result))
        print(json.dumps({"output": str(args.output), "sha256": sha(encoded(result)),
                          "findings": len(result.get("findings", [])),
                          "source_bytes_revalidated": result.get("source_bytes_revalidated")}, ensure_ascii=False))
    else:
        print(encoded(result).decode(), end="")


if __name__ == "__main__":
    main()
