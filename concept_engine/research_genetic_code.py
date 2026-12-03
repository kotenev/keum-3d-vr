"""Bounded genetic-code checks; the combinatorial proof is in the research note.

This module compares explicit NCBI translation tables. It does not simulate a
cell, infer DNA strand counts, or approve any scientific claim in the catalog.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from html.parser import HTMLParser
from itertools import product
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SNAPSHOT = ROOT / "data/research_genetic_code_tables_2026-12-03.json"
ROW_NAMES = ("AAs", "Starts", "Base1", "Base2", "Base3")
AMINO_ACIDS = frozenset("ACDEFGHIKLMNPQRSTVWY")


def _alphabet(symbols):
    symbols = tuple(symbols)
    if not symbols or any(not isinstance(s, str) or len(s) != 1 for s in symbols):
        raise ValueError("An alphabet must contain nonempty single-character symbols")
    if len(set(symbols)) != len(symbols):
        raise ValueError("Alphabet symbols must be distinct")
    return symbols


def _natural(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(name + " must be a nonnegative integer, not bool or float")
    return value


def word_count(alphabet, length):
    return len(_alphabet(alphabet)) ** _natural(length, "length")


def encode_word(word, alphabet="UCAG"):
    symbols = _alphabet(alphabet)
    if not isinstance(word, str):
        raise ValueError("word must be a string")
    result = 0
    for symbol in word:
        if symbol not in symbols:
            raise ValueError("word contains a symbol outside the specified alphabet")
        result = len(symbols) * result + symbols.index(symbol)
    return result


def decode_word(index, length, alphabet="UCAG"):
    symbols = _alphabet(alphabet)
    _natural(length, "length")
    _natural(index, "index")
    if index >= len(symbols) ** length:
        raise ValueError("index is outside the fixed-length word space")
    output = []
    for _ in range(length):
        index, digit = divmod(index, len(symbols))
        output.append(symbols[digit])
    return "".join(reversed(output))


def translation_table(rows):
    """Validate complete rows before zipping; reject truncation and duplicates."""
    if not isinstance(rows, dict) or set(rows) != set(ROW_NAMES):
        raise ValueError("Exactly the five explicit NCBI table rows are required")
    if any(not isinstance(rows[name], str) or len(rows[name]) != 64 for name in ROW_NAMES):
        raise ValueError("Every table row must have exactly 64 characters")
    if set(rows["AAs"]) - (AMINO_ACIDS | {"*"}):
        raise ValueError("Unsupported amino-acid symbol in table")
    if set(rows["Starts"]) - set("-M*"):
        raise ValueError("Unsupported initiation-row symbol")
    if any(set(rows[name]) - set("TCAG") for name in ("Base1", "Base2", "Base3")):
        raise ValueError("These source tables use the DNA alphabet T,C,A,G")
    words = ["".join(parts) for parts in zip(rows["Base1"], rows["Base2"], rows["Base3"])]
    expected = {"".join(parts) for parts in product("TCAG", repeat=3)}
    if len(set(words)) != 64 or set(words) != expected:
        raise ValueError("Table codons must cover all 64 distinct triplets exactly once")
    return dict(zip(words, rows["AAs"]))


class _NCBIParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_heading = False
        self.in_pre = False
        self.heading = []
        self.pre = []
        self.current_id = None
        self.tables = {}

    def handle_starttag(self, tag, attrs):
        if tag == "h2":
            self.in_heading, self.heading = True, []
            self.current_id = None
        elif tag == "pre":
            self.in_pre, self.pre = True, []

    def handle_data(self, data):
        if self.in_heading:
            self.heading.append(data)
        if self.in_pre:
            self.pre.append(data)

    def handle_endtag(self, tag):
        if tag == "h2" and self.in_heading:
            self.in_heading = False
            match = re.search(r"\btransl_table\s*=\s*(\d+)\b", "".join(self.heading))
            self.current_id = int(match.group(1)) if match else None
        elif tag == "pre" and self.in_pre:
            self.in_pre = False
            entries = re.findall(r"^\s*(AAs|Starts|Base[123])\s*=\s*(\S+)\s*$", "".join(self.pre), re.M)
            if not entries or self.current_id is None:
                return
            if self.current_id in self.tables or len(entries) != len(dict(entries)):
                raise ValueError("Duplicate table or row in source HTML")
            rows = dict(entries)
            translation_table(rows)
            self.tables[self.current_id] = rows


def extract_ncbi_tables(source_bytes, table_ids=(1, 2)):
    """Read explicit h2/pre rows, never substitute a search snippet or defaults."""
    if not isinstance(source_bytes, bytes):
        raise TypeError("Original HTML bytes are required")
    requested = tuple(table_ids)
    if not requested or any(type(i) is not int or i < 1 for i in requested) or len(set(requested)) != len(requested):
        raise ValueError("Requested table IDs must be distinct positive integers")
    parser = _NCBIParser()
    parser.feed(source_bytes.decode("utf-8"))
    parser.close()
    missing = set(requested) - parser.tables.keys()
    if missing:
        raise ValueError("Missing requested table IDs: " + str(sorted(missing)))
    return {str(i): parser.tables[i] for i in requested}


def verify_snapshot(snapshot, source_bytes=None):
    if snapshot.get("schema") != "keum.research.genetic-code-tables.v1":
        raise ValueError("Unsupported table snapshot schema")
    source = snapshot.get("source", {})
    if source.get("url") != "https://www.ncbi.nlm.nih.gov/Taxonomy/Utils/wprintgc.cgi":
        raise ValueError("Unexpected source URL")
    digest = source.get("raw_source_sha256", "")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("A source-byte digest is required")
    if set(snapshot.get("tables", {})) != {"1", "2"}:
        raise ValueError("The reviewed snapshot contains exactly tables 1 and 2")
    mappings = {key: translation_table(rows) for key, rows in snapshot["tables"].items()}
    if source_bytes is not None:
        if not isinstance(source_bytes, bytes) or sha256(source_bytes).hexdigest() != digest:
            raise ValueError("Raw source digest differs from the reviewed capture")
        if extract_ncbi_tables(source_bytes) != snapshot["tables"]:
            raise ValueError("Extracted table rows differ from the reviewed snapshot")
    return mappings


def finite_checks(snapshot, source_bytes=None):
    mappings = verify_snapshot(snapshot, source_bytes)
    alphabet = "UCAG"
    words = {decode_word(i, 3, alphabet) for i in range(64)}
    bijection_ok = len(words) == 64 and all(encode_word(decode_word(i, 3, alphabet), alphabet) == i for i in range(64))
    standard, mitochondrial = mappings["1"], mappings["2"]
    differences = [
        {"dna_triplet": word, "rna_triplet": word.replace("T", "U"), "table_1": standard[word], "table_2": mitochondrial[word]}
        for word in sorted(standard) if standard[word] != mitochondrial[word]
    ]
    counts = {
        "triplets": len(standard),
        "sense_codons": sum(aa != "*" for aa in standard.values()),
        "stop_codons": sum(aa == "*" for aa in standard.values()),
        "distinct_amino_acid_labels": len(set(standard.values()) - {"*"}),
    }
    expected_counts = dict(triplets=64, sense_codons=61, stop_codons=3, distinct_amino_acid_labels=20)
    counterexample = standard["TGA"] == "*" and mitochondrial["TGA"] == "W"
    return {
        "schema": "keum.research.genetic-code-checks.v1",
        "all_finite_checks_pass": bijection_ok and counts == expected_counts and counterexample,
        "raw_source_revalidated": source_bytes is not None,
        "validation_mode": "exact_raw_source_and_rows" if source_bytes is not None else "provided_extracted_rows_only",
        "source_raw_sha256": snapshot["source"]["raw_source_sha256"],
        "fixed_alphabet": alphabet,
        "word_length": 3,
        "product_rule_count": word_count(alphabet, 3),
        "fixed_domain_bijection_checked": bijection_ok,
        "standard_table_counts": counts,
        "standard_stop_codons_rna": sorted(word.replace("T", "U") for word, aa in standard.items() if aa == "*"),
        "table_differences": differences,
        "uga_counterexample_verified": counterexample,
        "finite_checks_are_universal_proof": False,
        "canonical_records_changed": False,
        "limitations": [
            "The general combinatorial proof is supplied separately; finite tests do not prove all word lengths.",
            "Counts describe the explicit AAs rows, not start-codon behavior, recoding, frameshifts, or all living systems.",
            "Table 2's AGA/AGG annotations are not used to infer their mechanism in humans; NCBI documents a frameshift caveat.",
            "No DNA strand count, KEUM activation, or new biological experiment is inferred.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--source-html", type=Path, help="Optional exact original capture, not a newer unreviewed download")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = finite_checks(json.loads(args.snapshot.read_text(encoding="utf-8")), args.source_html.read_bytes() if args.source_html else None)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if result["all_finite_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
