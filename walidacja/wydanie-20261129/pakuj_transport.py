"""Pack the frozen Moon release for GitHub and verify its exact member bytes."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import zipfile

CATALOG = "spis-wszystkich-plikow.json"
CATALOG_SHA = "717343eae9b22cb9441c184a9267705e50ebea6348b1fb0aa880c759b3399248"
MANIFEST = "moon-m7-transport.json"
TRANSFER = 4 * 1024 * 1024
DISK_FLOOR = 12 * 1024**3


def sha256_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_members(archive, expected):
    with zipfile.ZipFile(archive) as reader:
        if reader.namelist() != [row["path"] for row in expected]:
            raise ValueError(f"{archive.name}: file list differs")
        for row, member in zip(expected, reader.infolist(), strict=True):
            if member.file_size != row["bytes"]:
                raise ValueError(f"{member.filename}: wrong size")
            with reader.open(member) as data:
                if hashlib.file_digest(data, "sha256").hexdigest() != row["sha256"]:
                    raise ValueError(f"{member.filename}: wrong digest")


def put_archive(source, target, rows):
    if not target.exists():
        if shutil.disk_usage(target.parent).free < DISK_FLOOR + sum(r["bytes"] for r in rows) + 1024**2:
            raise OSError("12 GiB reserve would be violated")
        temporary = target.with_suffix(".partial")
        with temporary.open("xb") as output, zipfile.ZipFile(output, "w") as archive:
            for row in rows:
                name = row["path"]
                entry = zipfile.ZipInfo(name, (2026, 11, 29, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                entry.file_size = row["bytes"]
                digest = hashlib.sha256()
                size = 0
                with (source / name).open("rb") as data, archive.open(entry, "w") as zipped:
                    while chunk := data.read(TRANSFER):
                        digest.update(chunk)
                        zipped.write(chunk)
                        size += len(chunk)
                if digest.hexdigest() != row["sha256"] or size != row["bytes"]:
                    raise ValueError(f"Frozen source changed: {name}")
        verify_members(temporary, rows)
        os.replace(temporary, target)
    else:
        verify_members(target, rows)
    return {"name": target.name, "bytes": target.stat().st_size, "sha256": sha256_file(target),
            "members": [r["path"] for r in rows]}


def prepare(source, output):
    source = source.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=True)
    if output.resolve().is_relative_to(source):
        raise ValueError("Use a separate output directory")
    catalog = source / CATALOG
    if sha256_file(catalog) != CATALOG_SHA:
        raise ValueError("Frozen catalog pin mismatch")
    data = json.loads(catalog.read_bytes())
    files = data["files"]
    if len(files) != 87 or len({r["path"] for r in files}) != len(files):
        raise ValueError("Frozen catalog file count mismatch")
    for row in files:
        path = PurePosixPath(row["path"])
        if path.is_absolute() or ".." in path.parts or ":" in row["path"] or "\\" in row["path"]:
            raise ValueError("Unsafe catalog path")
    journals = sorted((r for r in files if re.fullmatch(r"[^/]+/journal-\d+\.bin", r["path"])),
                      key=lambda row: row["path"])
    if len(journals) != 50:
        raise ValueError("Unexpected journal part count")
    journal_names = {r["path"] for r in journals}
    metadata = [r for r in files if r["path"] not in journal_names]
    metadata.append({"path": CATALOG, "bytes": catalog.stat().st_size, "sha256": CATALOG_SHA})
    groups = [("moon-m7-godzina-indeksy.zip", metadata)]
    for start in range(0, len(journals), 4):
        groups.append((f"moon-m7-godzina-{1 + start // 4:03d}.zip", journals[start:start + 4]))
    assets = []
    for name, rows in groups:
        assets.append(put_archive(source, output / name, rows))
        print(name, assets[-1]["bytes"], flush=True)
    manifest = {"schema": "moon-m7-zip-transport/1", "catalog": CATALOG,
                "catalog_sha256": CATALOG_SHA, "catalog_bytes": catalog.stat().st_size,
                "source_files_excluding_catalog": len(files), "source_bytes_excluding_catalog": data["total_bytes"],
                "journal_parts": len(journals), "archives": assets}
    encoded = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    target = output / MANIFEST
    if target.exists() and target.read_bytes() != encoded:
        raise ValueError("Existing transport manifest differs")
    if not target.exists():
        with target.open("xb") as f:
            f.write(encoded)
    print(MANIFEST, hashlib.sha256(encoded).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.output)
