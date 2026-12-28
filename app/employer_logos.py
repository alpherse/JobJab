"""Resolve a company to a local logo without fetching anything during rendering."""
import json
import re
from pathlib import Path


def _name(value):
    name = " ".join(value.casefold().replace("ё", "е").split())
    name = re.sub(r"^(?:ооо|пао|оао|зао|ао|гк|общество с ограниченной ответственностью)\s+", "", name)
    return name.translate(str.maketrans("", "", '«»"„“”')).strip()


_by_domain = {}
_by_name = {}
for entry in json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8")):
    for domain in entry["domains"]:
        _by_domain[domain] = entry["file"]
    for alias in entry["names"]:
        _by_name[_name(alias)] = entry["file"]


def employer_logo(domain, name):
    if domain:
        return _by_domain.get(domain.casefold().removeprefix("www.").rstrip("."))
    return _by_name.get(_name(name)) if name else None


SOURCE_LOGOS = json.loads(Path(__file__).with_name("source_logos.json").read_text(encoding="utf-8"))
