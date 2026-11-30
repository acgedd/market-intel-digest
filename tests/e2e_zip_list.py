"""Lists the structure of a downloaded export zip for web/e2e/curate.spec.ts. Not a test module, not an API.

  python tests/e2e_zip_list.py <file.zip>     prints one JSON object

Only the standard library (zipfile, csv, json). It reads the zip, never writes anything.
  entries        every file name in the zip, in zip order (no directory entries are made by the exporter)
  top_level      the distinct first path segments, sorted
  reports        for each .md entry: {path, library, category, id, title} taken from <library>/<category>/<id>_<title>.md
                 (id = the digits before the first underscore, at least 4)
  metadata_rows  the rows of metadata.csv as {column: value} (utf-8 with BOM); [] if there is no metadata.csv
  zip_error      the first damaged file name, or null
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path

METADATA_NAME = "metadata.csv"
_MD_NAME = re.compile(r"^(\d{4,})_(.+)\.md$")


def describe_zip(path: str | Path) -> dict:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        reports = []
        for name in names:
            parts = name.split("/")
            match = _MD_NAME.match(parts[-1]) if name.endswith(".md") else None
            if len(parts) == 3 and match:
                reports.append({"path": name, "library": parts[0], "category": parts[1],
                                "id": int(match.group(1)), "title": match.group(2)})
        rows: list[dict] = []
        if METADATA_NAME in names:
            text = archive.read(METADATA_NAME).decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(text)))
        return {
            "entries": names,
            "top_level": sorted({n.split("/")[0] for n in names}),
            "reports": reports,
            "metadata_rows": rows,
            "zip_error": archive.testzip(),
        }


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) != 2:
        print("usage: e2e_zip_list.py <file.zip>", file=sys.stderr)
        return 2
    print(json.dumps(describe_zip(argv[1]), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
