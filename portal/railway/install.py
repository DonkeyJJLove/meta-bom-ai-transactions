"""Install or roll back the availability hook on the existing Railway preview VM."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import tempfile
import time
from urllib.request import urlopen


HERE = Path(__file__).resolve().parent
MANAGED = Path("/opt/metabom-boot")
BACKUP = MANAGED / "pre-availability-20261130"
HELPER = MANAGED / "wake-api"
PUBLIC = Path("/opt/metabom-releases/live/portal/static")
BOOT = Path("/usr/local/bin/railway-preview-server")
CONFIG = Path("/etc/railway/preview-server/Caddyfile")
LANDING = Path("/app/index.html")
CADDY = Path("/usr/local/bin/caddy")
FILES = {BOOT: "boot", CONFIG: "caddy", LANDING: "landing"}
HOOK = b"/usr/bin/setsid -f /opt/metabom-boot/wake-api </dev/null >/dev/null 2>&1 || :\n"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def snapshot(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0, f"Expected root-owned regular file: {path}")
    return path.read_bytes(), stat.S_IMODE(info.st_mode), info.st_uid, info.st_gid


def replace(path, record):
    if record is None:
        path.unlink(missing_ok=True)
        return
    data, mode, uid, gid = record
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            os.fchown(f.fileno(), uid, gid)
            os.fchmod(f.fileno(), mode)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def launchers():
    expected = [b"run", b"--config", os.fsencode(CONFIG)]
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = path.read_bytes().split(b"\0")
            if args[1:4] == expected and (path.parent / "exe").samefile(CADDY):
                yield int(path.parent.name)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue


def restart_preview():
    pids = list(launchers())
    require(len(pids) == 1, f"Expected one native preview Caddy, found {pids}")
    old = pids[0]
    fd = os.pidfd_open(old)
    try:
        require(old in launchers(), "Native preview process changed before reload")
        signal.pidfd_send_signal(fd, signal.SIGTERM)
    finally:
        os.close(fd)
    wait(lambda: len(p := list(launchers())) == 1 and p[0] != old, "native Caddy supervisor")


def wait(check, label):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    raise RuntimeError("Timed out checking " + label)


def read(port, path):
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=3) as response:
        return response.read()


def check_native(original):
    launcher, config, page = (original[p][0] for p in FILES)
    require(launcher.startswith(b"#!") and b"flock -n" in launcher and
            b"railway-preview-server" in launcher and HOOK not in launcher, "Unknown native launcher")
    require(b"Only /app/index.html" in config and b"Welcome to your Railway VM" in page,
            "Native Railway fallback differs from expected original")


def run(action):
    require(os.geteuid() == 0, "Run as root on the target VM")
    require(all(f.is_file() and not f.is_symlink() for f in PUBLIC.iterdir()), "Unexpected static directory")
    require(all(os.access(p, os.X_OK) for p in (CADDY, "/usr/bin/curl", "/usr/bin/setsid")), "VM tools missing")
    docker = subprocess.check_output(["docker", "inspect", "--format",
        "{{.Name}} {{.HostConfig.RestartPolicy.Name}}", "metabom-preview"], text=True).strip()
    require(docker == "/metabom-preview unless-stopped", "Unexpected container or restart policy")
    MANAGED.mkdir(mode=0o755, exist_ok=True)
    require(not MANAGED.is_symlink() and MANAGED.stat().st_uid == 0 and
            not MANAGED.stat().st_mode & 0o022, "Unsafe managed directory")

    # Lock the directory itself: no file is created in a provider directory.
    fd = os.open(MANAGED, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        apply(action)
    finally:
        os.close(fd)


def apply(action):
    current = {p: snapshot(p) for p in FILES}
    current[HELPER] = snapshot(HELPER) if HELPER.exists() or HELPER.is_symlink() else None
    helper = (HERE / "wake-api.sh").read_bytes()
    require(current[HELPER] is None or current[HELPER][0] == helper, "Unknown existing wake helper")
    if BACKUP.exists() or BACKUP.is_symlink():
        require(not BACKUP.is_symlink() and BACKUP.is_dir() and BACKUP.stat().st_uid == 0 and
                (BACKUP.stat().st_mode & 0o077) == 0, "Unsafe backup directory")
        original = {p: snapshot(BACKUP/name) for p, name in FILES.items()}
    else:
        require(action == "install" and current[HELPER] is None, "Native backup missing")
        original = {p: current[p] for p in FILES}
    check_native(original)
    first, tail = original[BOOT][0].split(b"\n", 1)
    config = HERE / "preview.Caddyfile"
    managed = {BOOT: first + b"\n" + HOOK + tail, CONFIG: config.read_bytes(),
               LANDING: (HERE / "pending.html").read_bytes()}
    for p in FILES:
        require(current[p][0] in (original[p][0], managed[p]), f"Unexpected changes to {p}")
    require(len(list(launchers())) == 1, "Native preview process unavailable")
    check_config = config if action == "install" else BACKUP/"caddy"
    subprocess.run([str(CADDY), "validate", "--config", str(check_config), "--adapter", "caddyfile"], check=True)

    if not BACKUP.exists():
        with tempfile.TemporaryDirectory(dir=MANAGED) as tmp:
            stage = Path(tmp) / "original"
            stage.mkdir(mode=0o700)
            for p, name in FILES.items():
                replace(stage/name, original[p])
            stage.rename(BACKUP)
    target = dict(original)
    if action == "install":
        target = {p: (data, *original[p][1:]) for p, data in managed.items()}
    target[HELPER] = (helper, 0o755, 0, 0) if action == "install" else None
    order = [HELPER, LANDING, BOOT, CONFIG] if action == "install" else [BOOT, CONFIG, LANDING, HELPER]
    changed = [p for p in order if current[p] != target[p]]
    try:
        for p in changed:
            replace(p, target[p])
        if action == "install":
            subprocess.run([str(HELPER)], check=True, timeout=125)
            wait(lambda: json.loads(read(8080, "/healthz")) == {"ok": True}, "existing Meta-SBOM API")
        expected = (PUBLIC/"index.html").read_bytes() if action == "install" else original[LANDING][0]
        if changed or read(8079, "/") != expected:
            restart_preview()
        wait(lambda: read(8079, "/") == expected, "native preview page")
        if action == "install":
            wait(lambda: json.loads(read(8079, "/healthz")) == {"ok": True}, "proxied API")
    except BaseException:
        for p in changed:
            replace(p, current[p])
        if changed:
            restart_preview()
        raise
    print(f"{action} OK; original Railway files in {BACKUP}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "rollback"))
    run(parser.parse_args().action)
