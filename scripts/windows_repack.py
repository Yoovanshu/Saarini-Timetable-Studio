#!/usr/bin/env python3
"""Update a Windows build of Saarini with new code, on a Mac, without GitHub minutes.

A Windows program can only be BUILT on Windows. But most of what changes between versions is the
program's own Python code and the web screens, and those can be swapped inside an existing
Windows build: the Python code of `saarini` sits in one archive (the PYZ) appended to
`Saarini.exe` and `Saarini-Tools.exe`; the web app and the database migrations are plain files in
`_internal/`. Python, the solver and every other library stay exactly as the last proven build.

What it does, in order:
  1. unzips the old Windows build (`--old-zip`);
  2. compiles the current `backend/saarini` source with this machine's Python 3.13 and writes a new
     PYZ (all other modules are copied byte for byte from the old one);
  3. rewrites the archive appended to both exes, checks it reads back, and swaps the web app,
     migrations, fonts and icon files;
  4. REFUSES if the new code imports anything the old build did not bundle (that needs a real build);
  5. zips the result (`--out-zip`).

`--identity` first rewrites the old build without changing anything and demands that the exes come
out byte for byte identical: that proves the archive writer is right.

It does not make the Inno Setup installer (needs Windows): ship the zip, or run the GitHub workflow
`windows-build` when minutes allow. Run from `Project-Files/` with the backend environment:

    cd backend && uv run python ../scripts/windows_repack.py --old-zip <old.zip> \\
        --baseline <commit the old build came from> --out-zip <new.zip>
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import marshal
import shutil
import struct
import sys
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAGIC = b"MEI\014\013\012\013\016"
COOKIE = "!8sIIII64s"
COOKIE_LEN = struct.calcsize(COOKIE)
TOC_HEAD = "!IIIIBc"
TOC_HEAD_LEN = struct.calcsize(TOC_HEAD)
PYZ_MAGIC = b"PYZ\0"
PYZ_HEADER = 12 + 5
PYZ_MODULE, PYZ_PKG = 0, 1  # typecodes used by PyInstaller's ZlibArchive
EXES = ("Saarini.exe", "Saarini-Tools.exe")


# ------------------------------------------------------------------------------ the exe archive
@dataclass
class Entry:
    name: str
    typecode: str
    compress: int
    length: int  # uncompressed length
    blob: bytes  # as stored


@dataclass
class Packed:
    stub: bytes  # the Windows program the archive is appended to
    entries: list[Entry]
    pyvers: int
    pylib: bytes


def read_exe(path: Path) -> Packed:
    data = path.read_bytes()
    at = data.rfind(MAGIC)
    if at < 0:
        raise SystemExit(f"{path.name}: no PyInstaller archive found")
    _m, archive_length, toc_offset, toc_length, pyvers, pylib = struct.unpack(
        COOKIE, data[at : at + COOKIE_LEN]
    )
    start = at + COOKIE_LEN - archive_length
    toc = data[start + toc_offset : start + toc_offset + toc_length]
    entries: list[Entry] = []
    pos = 0
    while pos < len(toc):
        size, off, clen, ulen, comp, code = struct.unpack(TOC_HEAD, toc[pos : pos + TOC_HEAD_LEN])
        name = toc[pos + TOC_HEAD_LEN : pos + size].rstrip(b"\0").decode("utf-8")
        entries.append(
            Entry(name, code.decode("ascii"), comp, ulen, data[start + off : start + off + clen])
        )
        pos += size
    return Packed(data[:start], entries, pyvers, pylib)


def write_exe(path: Path, packed: Packed) -> None:
    from PyInstaller.archive.writers import CArchiveWriter

    body = bytearray()
    toc = []
    for e in packed.entries:
        toc.append((len(body), len(e.blob), e.length, e.compress, e.typecode, e.name))
        body += e.blob
    toc_data = CArchiveWriter._serialize_toc(toc)
    total = len(body) + len(toc_data) + COOKIE_LEN
    cookie = struct.pack(
        COOKIE, MAGIC, total, len(body), len(toc_data), packed.pyvers, packed.pylib
    )
    path.write_bytes(packed.stub + bytes(body) + toc_data + cookie)


# ------------------------------------------------------------------------------ the PYZ
def read_pyz(blob: bytes) -> tuple[bytes, list[tuple[str, int, bytes]]]:
    """(bytecode magic, [(module, typecode, compressed code)]) in archive order."""
    if blob[:4] != PYZ_MAGIC:
        raise SystemExit("PYZ archive has an unexpected header")
    (toc_at,) = struct.unpack("!i", blob[8:12])
    out = []
    for name, (code, pos, length) in marshal.loads(blob[toc_at:]):
        out.append((name, code, blob[pos : pos + length]))
    return blob[4:8], out


def write_pyz(magic: bytes, items: list[tuple[str, int, bytes]]) -> bytes:
    body = bytearray(b"\0" * PYZ_HEADER)
    toc = []
    for name, code, packed in items:
        toc.append((name, (code, len(body), len(packed))))
        body += packed
    toc_at = len(body)
    body += marshal.dumps(toc)
    body[0:12] = PYZ_MAGIC + magic + struct.pack("!i", toc_at)
    return bytes(body)


def source_modules(pkg_dir: Path) -> dict[str, tuple[int, Path]]:
    """Every importable module of the `saarini` package: dotted name -> (typecode, file)."""
    out: dict[str, tuple[int, Path]] = {}
    for path in sorted(pkg_dir.rglob("*.py")):
        rel = path.relative_to(pkg_dir.parent)
        parts = list(rel.with_suffix("").parts)
        # a module counts only if every folder above it is a package
        folder = pkg_dir.parent
        ok = True
        for part in parts[:-1]:
            folder = folder / part
            ok = ok and (folder / "__init__.py").exists()
        if not ok:
            continue
        if parts[-1] == "__init__":
            out[".".join(parts[:-1])] = (PYZ_PKG, path)
        else:
            out[".".join(parts)] = (PYZ_MODULE, path)
    return out


def compile_module(name: str, kind: int, path: Path) -> bytes:
    filename = "/".join(name.split(".")) + ("/__init__.py" if kind == PYZ_PKG else ".py")
    code = compile(path.read_bytes(), filename, "exec", dont_inherit=True, optimize=0)
    return zlib.compress(marshal.dumps(code), 6)


# ------------------------------------------------------------------------------ import check
def imports_of(source: bytes, module: str, is_pkg: bool) -> set[str]:
    """Absolute module names a source file imports (not those under `if TYPE_CHECKING`)."""
    tree = ast.parse(source)
    found: set[str] = set()
    base = module.split(".") if is_pkg else module.split(".")[:-1]

    def walk(nodes: list[ast.stmt]) -> None:
        for node in nodes:
            if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
                walk(node.orelse)
                continue
            if isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    prefix = base[: len(base) - node.level + 1]
                    target = ".".join([*prefix, *([node.module] if node.module else [])])
                else:
                    target = node.module or ""
                found.add(target)
                found.update(f"{target}.{a.name}" for a in node.names if a.name != "*")
            for field in ("body", "orelse", "finalbody", "handlers"):
                inner = getattr(node, field, None)
                if isinstance(inner, list):
                    walk([n for n in inner if isinstance(n, ast.stmt)])
                    for h in inner:
                        if isinstance(h, ast.ExceptHandler):
                            walk(h.body)

    walk(tree.body)
    return found


def bundled_names(internal: Path, pyz_names: set[str]) -> set[str]:
    known = set(pyz_names)
    base = internal / "base_library.zip"
    if base.exists():
        with zipfile.ZipFile(base) as z:
            for n in z.namelist():
                if n.endswith(".pyc"):
                    n = n[:-4]
                known.add(n.replace("/", ".").removesuffix(".__init__"))
    for f in internal.rglob("*"):
        if f.suffix in (".pyd", ".dll") or f.is_dir():
            rel = f.relative_to(internal).with_suffix("")
            known.add(".".join(rel.parts).split(".cp3")[0])
    return known


def baseline_imports(ref: str) -> set[str]:
    """Outside imports of the source the old build was made from (git ref): these are known to be
    in the build, because the build was made from that source and passed its own self-test."""
    import subprocess

    def git(*args: str) -> bytes:
        return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout

    names = git("ls-tree", "-r", "--name-only", ref, "backend/saarini").decode().split()
    found: set[str] = set()
    for name in names:
        if not name.endswith(".py") or "/migrations/" in name:
            continue
        parts = Path(name).relative_to("backend").with_suffix("").parts
        pkg = parts[-1] == "__init__"
        module = ".".join(parts[:-1] if pkg else parts)
        found |= imports_of(git("show", f"{ref}:{name}"), module, pkg)
    return found


def missing_imports(
    modules: dict[str, tuple[int, Path]], known: set[str], baseline: set[str]
) -> dict[str, list[str]]:
    """New imports of outside modules that the old build is not known to carry."""
    missing: dict[str, list[str]] = {}
    for module, (kind, path) in modules.items():
        for name in sorted(imports_of(path.read_bytes(), module, kind == PYZ_PKG)):
            if name.split(".")[0] == "saarini" or name in baseline or name in known:
                continue
            parent = name.rpartition(".")[0]
            if parent and (parent in known or parent in baseline) and parent not in modules:
                # `from known_module import attribute`; a module the baseline source imported is in
                # the old build as well (for example `collections.abc`, which is not listed as a file
                # because it is built into the interpreter)
                continue
            missing.setdefault(name, []).append(module)
    return missing


# ------------------------------------------------------------------------------ the build
def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def repack(old_zip: Path, out_zip: Path, work: Path, identity: bool, baseline: str) -> None:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    with zipfile.ZipFile(old_zip) as z:
        z.extractall(work)
    app = work / "Saarini"
    internal = app / "_internal"
    pkg_dir = ROOT / "backend" / "saarini"
    modules = source_modules(pkg_dir)

    first = read_exe(app / EXES[0])
    pyz_entry = next(e for e in first.entries if e.typecode == "z")
    magic, old_items = read_pyz(pyz_entry.blob)
    if magic != importlib_magic():
        raise SystemExit("This Python's bytecode does not match the Windows build's (need 3.13).")
    old_names = {n for n, _c, _b in old_items}

    if identity:
        # The module data must come out identical; the table of contents may be serialised with
        # different back-references, so compare what it says, not its bytes. The exes below are
        # then rewritten with the ORIGINAL archive to prove their wrapper is byte for byte exact.
        rebuilt = write_pyz(magic, old_items)
        (at_old,) = struct.unpack("!i", pyz_entry.blob[8:12])
        (at_new,) = struct.unpack("!i", rebuilt[8:12])
        same = (
            at_old == at_new
            and rebuilt[PYZ_HEADER:at_new] == pyz_entry.blob[PYZ_HEADER:at_old]
            and marshal.loads(rebuilt[at_new:]) == marshal.loads(pyz_entry.blob[at_old:])
        )
        if not same:
            raise SystemExit("Identity check failed: the PYZ writer changed the module data")
        new_pyz = pyz_entry.blob
    else:
        known = bundled_names(internal, old_names)
        missing = missing_imports(modules, known, baseline_imports(baseline))
        if missing:
            lines = [f"  {n}  (used by {', '.join(m[:2])})" for n, m in sorted(missing.items())]
            raise SystemExit(
                "The new code imports modules this Windows build does not carry, so it cannot be\n"
                "updated this way. Run the GitHub workflow `windows-build` instead:\n"
                + "\n".join(lines)
            )
        items = [
            (n, c, b) for n, c, b in old_items if not (n == "saarini" or n.startswith("saarini."))
        ]
        for name, (kind, path) in sorted(modules.items()):
            items.append((name, kind, compile_module(name, kind, path)))
        new_pyz = write_pyz(magic, items)
        gone = sorted(n for n in old_names if n.startswith("saarini") and n not in modules)
        added = sorted(n for n in modules if n not in old_names)
        print(f"PYZ: {len(modules)} saarini modules compiled, {len(added)} new, {len(gone)} gone")

    for exe in EXES:
        packed = read_exe(app / exe)
        original = (app / exe).read_bytes()
        for e in packed.entries:
            if e.typecode == "z":
                e.blob, e.length = new_pyz, len(new_pyz)
        write_exe(app / exe, packed)
        if identity and (app / exe).read_bytes() != original:
            raise SystemExit(f"Identity check failed: {exe} is not byte for byte the same")
        again = read_exe(app / exe)
        assert [e.name for e in again.entries] == [e.name for e in packed.entries]
        pyz_back = next(e for e in again.entries if e.typecode == "z")
        _m, back = read_pyz(pyz_back.blob)
        for (
            _name,
            _code,
            blob,
        ) in back:  # every module must unmarshal (namespace packages are empty)
            if blob:
                marshal.loads(zlib.decompress(blob))

    if identity:
        print("Identity check passed: both exes were rewritten byte for byte.")
        return

    # plain files next to the program: web app, migrations, fonts, export colours, tray icon
    web = ROOT / "frontend" / "dist"
    if not (web / "index.html").exists():
        raise SystemExit("frontend/dist is missing: run `npm run build` in frontend/ first")
    for src, dest in (
        (web, internal / "web"),
        (pkg_dir / "db" / "migrations", internal / "saarini" / "db" / "migrations"),
        (pkg_dir / "io" / "fonts", internal / "saarini" / "io" / "fonts"),
        (pkg_dir / "assets", internal / "saarini" / "assets"),
    ):
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(pkg_dir / "io" / "theme_tokens.json", internal / "saarini" / "io")

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(app.rglob("*")):
            z.write(f, f.relative_to(work).as_posix())
    print(f"Wrote {out_zip} ({out_zip.stat().st_size // 1_000_000} MB)")
    print(f"  sha256 {sha(out_zip)}")


def importlib_magic() -> bytes:
    import importlib.util

    return importlib.util.MAGIC_NUMBER


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--old-zip", type=Path, required=True)
    ap.add_argument("--out-zip", type=Path, help="where to write the updated zip")
    ap.add_argument("--work", type=Path, default=ROOT / ".repack-work")
    ap.add_argument("--identity", action="store_true", help="only prove the writer is exact")
    ap.add_argument(
        "--baseline", help="git commit the old build was made from"
    )
    args = ap.parse_args()
    if not args.identity and not (args.out_zip and args.baseline):
        ap.error("--out-zip and --baseline are required unless --identity")
    if sys.version_info[:2] != (3, 13):
        raise SystemExit("Run with Python 3.13 (the version inside the Windows build).")
    repack(
        args.old_zip,
        args.out_zip or args.work / "unused.zip",
        args.work,
        args.identity,
        args.baseline or "",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
