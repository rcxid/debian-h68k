"""Build a fresh, signed single-package APT snapshot for Pages."""
from datetime import datetime, timezone
from email.utils import format_datetime
import gzip
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(key):
    data = subprocess.check_output(["gpg", "--batch", "--with-colons", "--show-keys", key],
                                   text=True)
    return next(line.split(":")[9] for line in data.splitlines() if line.startswith("fpr:"))


def build(deb, out, key):
    control = subprocess.check_output(["dpkg-deb", "-f", deb], text=True).rstrip()
    fields = dict(line.split(": ", 1) for line in control.splitlines()
                  if not line.startswith(" ") and ": " in line)
    version = fields["Version"]
    if (fields["Package"] != "h68k-bsp" or fields["Architecture"] != "arm64"
            or deb.name != f"h68k-bsp_{version}_arm64.deb"):
        raise ValueError("unexpected BSP package")
    fpr = fingerprint(key)
    out.mkdir()
    pool = out / "pool/main/h/h68k-bsp"
    pool.mkdir(parents=True)
    pkg = pool / deb.name
    shutil.copyfile(deb, pkg)
    dist = out / "dists/trixie"
    index = dist / "main/binary-arm64"
    index.mkdir(parents=True)
    packages = (control + f"\nFilename: {pkg.relative_to(out)}\nSize: {pkg.stat().st_size}\n"
                f"SHA256: {sha(pkg.read_bytes())}\n\n").encode()
    (index / "Packages").write_bytes(packages)
    (index / "Packages.gz").write_bytes(gzip.compress(packages, mtime=0))
    release = ("Origin: H68K\nLabel: H68K BSP\nSuite: trixie\nCodename: trixie\n"
               "Architectures: arm64\nComponents: main\nAcquire-By-Hash: yes\n"
               f"Date: {format_datetime(datetime.now(timezone.utc), usegmt=True)}\nSHA256:\n")
    hashes = index / "by-hash/SHA256"
    hashes.mkdir(parents=True)
    for file in sorted(index.glob("Packages*")):
        data = file.read_bytes()
        (hashes / sha(data)).write_bytes(data)
        release += f" {sha(data)} {len(data)} {file.relative_to(dist)}\n"
    (dist / "Release").write_text(release)
    for filename, mode in (("InRelease", "--clearsign"), ("Release.gpg", "--detach-sign")):
        subprocess.run(["gpg", "--batch", "--armor", "--local-user", fpr, "--digest-algo",
                        "SHA256", "--output", dist / filename, mode, dist / "Release"], check=True)
    shutil.copyfile(key, out / "h68k.asc")
    for name in ("h68k.sources", "h68k.pref", "index.html"):
        shutil.copyfile(Path("apt") / name, out / name)
    print(f"H68K BSP {version}, signing key {fpr}")


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), Path("apt/h68k.asc"))
