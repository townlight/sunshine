"""An installed copy must carry every data file the request pile reads."""

import fnmatch
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_every_request_pile_data_file_is_in_the_package():
    config = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = config["tool"]["setuptools"]["package-data"]["townlight_records.request_pile"]
    folder = BACKEND / "townlight_records" / "request_pile"
    files = [
        path.relative_to(folder).as_posix() for path in folder.rglob("*")
        if path.is_file() and path.suffix not in {".py", ".pyc"}
    ]
    assert files
    missing = [f for f in files if not any(fnmatch.fnmatch(f, p) for p in patterns)]
    assert missing == []
