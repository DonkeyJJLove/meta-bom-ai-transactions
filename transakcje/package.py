"""Build the published ZIP from git-tracked source and evidence files."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import zipfile


def add(archive, name, data):
    member = zipfile.ZipInfo(name, (2026, 11, 29, 0, 0, 0))
    member.external_attr = 0o100644 << 16
    member.compress_type = zipfile.ZIP_DEFLATED
    archive.writestr(member, data, compresslevel=7)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output.resolve()
    root = Path(__file__).resolve().parents[1]
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    output.parent.mkdir(parents=True, exist_ok=True)
    checks = []
    with zipfile.ZipFile(output, "w") as archive:
        for name in names:
            if not name or name.startswith(("pakiety/", ".git")):
                continue
            data = (root/name).read_bytes()
            add(archive, name, data)
            checks.append(hashlib.sha256(data).hexdigest() + "  " + name)
        add(archive, "SHA256SUMS.txt", ("\n".join(checks) + "\n").encode())
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP integrity check failed")
    with output.open("rb") as stream:
        print(hashlib.file_digest(stream,"sha256").hexdigest(), output.name)


if __name__=="__main__":
    main()
