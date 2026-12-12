"""Secondary text evidence only. Keep alternate copies out of the pinned PDF cache."""
from pathlib import Path
import hashlib
import json
import subprocess

from concept_engine.page_review import make_excerpt_digest, passage_text_matches

IAS = "https://static.ias.edu/pitp/archive/2012files/phyllo.pnas2006.pdf"
CHAPTER = "https://www.algorithmicbotany.org/papers/abop/abop-ch4.pdf"
ARTICLE = "https://algorithmicbotany.org/papers/GoldenAngle2026.pdf"
CACHE = Path("build")
OUTPUT = Path("data/review_2026-12-12/secondary-passages.json")


def render(text):
    # Strip inline math markup from indexed text. Preserve parentheses in prose.
    text = text.replace(r"\(", "").replace(r"\)", "")
    for key, letter in {"alpha": "α", "eta": "η", "varphi": "φ", "theta": "θ", "xi": "ξ"}.items():
        text = text.replace(chr(92)+key, letter)
    return text


def check():
    rows = json.loads(Path("data/page_attributions.json").read_bytes())["reviews"]
    windows = {("phyllo.pnas2006.pdf", "1304"): (IAS, None, None, None),
               ("abop.pdf", "100"): (CHAPTER, "a0", 65, 75),
               ("abop.pdf", "101"): (CHAPTER, "a0", 95, 105),
               ("abop.pdf", "110"): (CHAPTER, "a0", 307, 317),
               ("GoldenAngle2026.pdf", "303"): (ARTICLE, "gplain0", 39, 39),
               ("GoldenAngle2026.pdf", "311"): (ARTICLE, "gplain", 102, 102),
               ("GoldenAngle2026.pdf", "312"): (ARTICLE, "gplain", 130, 130),
               ("GoldenAngle2026.pdf", "313"): (ARTICLE, "gplain", 142, 142)}
    results = []
    for row in rows:
        key = (row["source_url"].split("/")[-1], row["locator"].get("printed_page"))
        if key not in windows:
            continue
        url, label, first, last = windows[key]
        if label:
            lines = (CACHE/f"extracted-{label}.txt").read_text().split("\n")
            text = "\n".join(lines[first-1:last])
            digest = None
        else:
            pdf = CACHE/"ias.pdf"
            text = subprocess.check_output(["pdftotext", "-f", "4", "-l", "4", str(pdf), "-"]).decode()
            digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
        mode = "plain"
        if not passage_text_matches(row, text):
            text = render(text)
            mode = "inline_math_rendered"
        if not passage_text_matches(row, text):
            raise ValueError(row["id"])
        results.append(dict(id=row["id"], target_page=key[1], source=url,
                            input="indexed_text" if label else "alternative_pdf_page_4",
                            window_sha256=hashlib.sha256(text.encode()).hexdigest(),
                            text_match=True, normalization=mode,
                            anchor=row.get("excerpt_digest") or make_excerpt_digest(row["excerpt"]),
                            observed_pdf_sha256=digest, expected_pdf_sha256=row["source_sha256"],
                            original_byte_match=None if digest is None else digest == row["source_sha256"]))
    if len(results) != len(windows):
        raise ValueError("Missing or repeated passage")
    return dict(official_cache_updated=False, original_pdf_revalidated=False,
                independent_human_review=False, records=results)


if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        json.dump(check(), f, indent=2)
        f.write("\n")
