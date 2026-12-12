"""Recheck DOI and excerpt digests in an alternate representation of Okabe."""
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from concept_engine.page_review import passage_text_matches

SOURCE = "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC4607949/fullTextXML"
SUPPLEMENT = Path("data/research_followup_2026-12-11/primary-passages/supplement.json")


def check(xml):
    text = xml.decode("utf-8-sig")
    if "<!ENTITY" in text.upper() or "\0" in text:
        raise ValueError("Invalid JATS source")
    article = ET.fromstring(text)
    meta = article.findall("./front/article-meta")
    if article.tag != "article" or len(meta) != 1:
        raise ValueError("Expected a single article")
    dois = meta[0].findall("article-id[@pub-id-type='doi']")
    abstracts = meta[0].findall("abstract")
    if len(dois) != 1 or dois[0].text != "10.1038/srep15358" or len(abstracts) != 1:
        raise ValueError("Ambiguous abstract or wrong DOI")
    source = SUPPLEMENT.read_bytes()
    rows = [r for r in json.loads(source)["reviews"] if r.get("doi") == dois[0].text]
    if len(rows) != 2 or any(r["locator"]["section"] != "Abstract" for r in rows):
        raise ValueError("Unexpected review scope")
    content = " ".join(abstracts[0].itertext())
    return dict(source_url=SOURCE, xml_sha256=hashlib.sha256(xml).hexdigest(),
                supplement_sha256=hashlib.sha256(source).hexdigest(), doi=dois[0].text,
                alternate_representation=True, publisher_html_verified=False,
                scientific_validation=False, reviews_added=0,
                matches={r["id"]: passage_text_matches(r, content) for r in rows})


if __name__ == "__main__":
    report = check(Path(sys.argv[1]).read_bytes())
    print(json.dumps(report, indent=2))
    sys.exit(not all(report["matches"].values()))
