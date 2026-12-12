"""Index Markdown and JSON reports in the pre-experiment Git tree, including gzip."""
from collections import Counter
import gzip
import json
from pathlib import Path
import re
import subprocess

BASE = "e446b87974ee6690315d7333a43cd2ae148500bb"
FLAGS = re.compile(r"ограничен|оста[еёю]т|не (?:реш|провер|выполн|подтверж|установ)|"
                   r"следующ|отлож|требует|блокир|открыт|нереш|defer|limitation|"
                   r"unresolved|remain|blocked|not[_ ](?:verified|established|recorded)|"
                   r"pending|todo|next[_ ]step|future work", re.I)


def inventory():
    files = subprocess.check_output(["git", "ls-tree", "-r", "-z", BASE]).decode().split("\0")
    counts, matches, invalid = Counter(), {}, []
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as git:
        for record in filter(None, files):
            info, path = record.split("\t", 1)
            if not path.lower().endswith((".md", ".json", ".json.gz")):
                continue
            git.stdin.write((info.split()[-1]+"\n").encode())
            git.stdin.flush()
            size = int(git.stdout.readline().split()[-1])
            data = git.stdout.read(size)
            if git.stdout.read(1) != b"\n":
                raise ValueError(path)
            if path.endswith(".gz"):
                data = gzip.decompress(data)
            text = data.decode("utf-8-sig", errors="replace")
            md = path.endswith(".md")
            kind = "markdown" if md else "report_json" if "report" in Path(path).name.lower() else "other_json"
            counts[kind] += 1
            if not md:
                try:
                    json.loads(text)
                except json.JSONDecodeError:
                    invalid.append(path)
            lines = [i for i, line in enumerate(text.splitlines(), 1) if FLAGS.search(line[:1500] if kind == "other_json" else line)]
            if lines:
                matches[path] = dict(matching_lines=len(lines), first_line=lines[0])
    return dict(base=BASE, scanned=counts, matching_files=len(matches), non_json_payloads=invalid,
                method="Lexical pointers only. Includes historical and superseded issues.", files=matches)


if __name__ == "__main__":
    print(json.dumps(inventory(), ensure_ascii=False, indent=2))
