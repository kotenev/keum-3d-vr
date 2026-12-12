"""Small file helpers shared with the stand-alone bench kit."""

import csv
import hashlib
import io
import json


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, data):
    text = json.dumps(data, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")


def as_csv(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()
