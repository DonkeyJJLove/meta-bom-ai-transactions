"""Collect the public hourly observations and fingerprint every native release file."""
import argparse
import hashlib
import json
from pathlib import Path

from pakuj_godzine import save


AUDIT_FILES = (
    "licznik-koncowy.json",
    "run-m7-primary-12-final.json",
    "run-m7-relief-4-final.json",
    "run-m7-wal-4-final.json",
    "run-m7-wal-anchor-4-final.json",
    "granice-czasu-moon.json",
    "wzorce-i-przekroje-moon.json",
    "przebieg.jsonl",
    "zrodla.json",
)


def catalog(root):
    release = root / "wydanie"
    audit = root / "pomiar-niezalezny" / "audyt-ciagly"
    set_index = release / "index-wszystkich-stanowisk.json"
    restoration = json.loads((release / "sprawdzenie-odbudowanych-baz.json").read_bytes())
    set_hash = hashlib.sha256(set_index.read_bytes()).hexdigest()
    if set_hash != restoration["set_sha256"] or len(restoration["runs"]) != 4:
        raise ValueError("the recorded physical restore describes a different release")
    if any(item["sqlite_quick_check"] != "ok" for item in restoration["runs"]):
        raise ValueError("physical restore did not pass its integrity check")
    target = release / "niezalezny-audyt"
    target.mkdir(exist_ok=True)
    for name in AUDIT_FILES:
        save(target / name, (audit / name).read_bytes())
    save(release / "stan-minutowy.jsonl", (root / "stan-minutowy.jsonl").read_bytes())
    save(release / "okno.json", (root / "okno.json").read_bytes())
    catalog_path = release / "spis-wszystkich-plikow.json"
    rows = []
    for path in sorted(release.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unexpected symbolic link in release: {path.name}")
        if path.is_file() and path != catalog_path:
            with path.open("rb") as data:
                sha = hashlib.file_digest(data, "sha256").hexdigest()
            rows.append({"path": path.relative_to(release).as_posix(), "bytes": path.stat().st_size, "sha256": sha})
    body = {
        "format": "moon-hourly-file-catalog/1",
        "contents": "Hourly release and supporting observations, including physical restoration and independent audit",
        "release_set_sha256": set_hash,
        "file_count": len(rows),
        "total_bytes": sum(row["bytes"] for row in rows),
        "files": rows,
    }
    encoded = (json.dumps(body, sort_keys=True, indent=2) + "\n").encode()
    save(catalog_path, encoded)
    return {"sha256": hashlib.sha256(encoded).hexdigest(), "bytes": len(encoded), "file_count": len(rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(catalog(parser.parse_args().root.resolve(strict=True))))
