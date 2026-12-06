#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
import shutil
import struct
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath


MAX_FILE = 256 * 1024**2
MAX_ARCHIVE = 2 * 1024**3
MODULE_NAME = re.compile(r"[A-Za-z0-9_+.\-]+\.ko\Z")


def source_patches():
    directory = Path(__file__).resolve().parents[1] / "patches/kernel"
    return [{"file": path.name, "sha256": digest(path)} for path in sorted(directory.glob("*.patch"))]


class Progress:
    def __init__(self):
        self.started = time.monotonic()
        self.processed = 0
        self.total = None
        self.failed = 0
        self.last = self.started
        self.emit("start")

    def emit(self, event, **fields):
        print(json.dumps({
            "event": event,
            "processed": self.processed,
            "succeeded": self.processed - self.failed,
            "failed": self.failed,
            "skipped": 0,
            "total": self.total,
            "elapsed_s": round(time.monotonic() - self.started, 2),
            **fields,
        }), file=sys.stderr, flush=True)

    def advance(self):
        self.processed += 1
        now = time.monotonic()
        if self.processed % 25 == 0 or now - self.last >= 5:
            self.emit("progress")
            self.last = now


def digest(path):
    with path.open("rb") as stream:
        return hash_stream(stream)


def hash_stream(stream):
    result = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(chunk)
    return result.hexdigest()


def safe_member(member):
    path = PurePosixPath(member.name)
    if path.is_absolute() or ".." in path.parts or "\\" in member.name:
        raise ValueError("Path tidak aman dalam arsip")
    if not (member.isfile() or member.isdir()):
        raise ValueError("Link atau special file tidak diizinkan dalam arsip")
    if member.size < 0 or member.size > MAX_FILE:
        raise ValueError("Ukuran file arsip di luar batas")
    return path


def extract_regular(archive_path, destination):
    total = 0
    seen = set()
    with tarfile.open(archive_path, "r:*") as archive:
        for member in archive:
            path = safe_member(member)
            if member.isdir():
                continue
            if not path.parts or str(path) in seen:
                raise ValueError("Nama file duplikat dalam arsip")
            seen.add(str(path))
            total += member.size
            if total > MAX_ARCHIVE:
                raise ValueError("Arsip terlalu besar")
            target = destination.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)


def modinfo(path):
    if path.stat().st_size > MAX_FILE:
        raise ValueError(f"Modul terlalu besar: {path.name}")
    data = path.read_bytes()
    if len(data) < 64 or data[:6] != b"\x7fELF\x02\x01":
        raise ValueError(f"Bukan ELF64 little-endian: {path.name}")
    header = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
    if header[0] != 1 or header[1] != 183:
        raise ValueError(f"Bukan modul ARM64: {path.name}")
    offset, entry_size, count, names_index = header[5], header[10], header[11], header[12]
    if entry_size != 64 or not count or names_index >= count or offset + count * 64 > len(data):
        raise ValueError(f"Section ELF tidak valid: {path.name}")

    def section(index):
        return struct.unpack_from("<IIQQQQIIQQ", data, offset + index * 64)

    names = section(names_index)
    if names[4] + names[5] > len(data):
        raise ValueError(f"String table ELF tidak valid: {path.name}")
    strings = data[names[4]:names[4] + names[5]]
    for index in range(count):
        item = section(index)
        name = strings[item[0]:].split(b"\0", 1)[0]
        if name != b".modinfo":
            continue
        if item[4] + item[5] > len(data):
            raise ValueError(f"Modinfo terpotong: {path.name}")
        result = {}
        for record in data[item[4]:item[4] + item[5]].split(b"\0"):
            key, separator, value = record.partition(b"=")
            if separator:
                result[key.decode("ascii")] = value.decode("ascii")
        if not result.get("vermagic"):
            raise ValueError(f"Vermagic tidak ditemukan: {path.name}")
        return result
    raise ValueError(f"Modinfo tidak ditemukan: {path.name}")


def image_release(image):
    if image.stat().st_size > MAX_FILE:
        raise ValueError("Image terlalu besar")
    data = image.read_bytes()
    if data[56:60] != b"ARM\x64":
        raise ValueError("Image bukan kernel ARM64 mentah")
    banner = re.search(rb"Linux version (\S+)", data)
    if not banner:
        raise ValueError("Versi kernel tidak ditemukan di Image")
    release = banner[1].decode("ascii")
    if not re.fullmatch(r"6\.6\.\d+[A-Za-z0-9_.+\-]*", release):
        raise ValueError("Image harus menggunakan kernel 6.6")
    return release


def module_id(filename):
    return filename.removesuffix(".ko").replace("-", "_")


def read_load_list(path):
    names = [line.split("#", 1)[0].strip() for line in path.read_text().splitlines()]
    names = [name for name in names if name]
    if not names or len(names) != len(set(names)) or any(not MODULE_NAME.fullmatch(name) for name in names):
        raise ValueError("Daftar modul kosong, duplikat, atau tidak valid")
    return names


def register_module(source, directory):
    if not MODULE_NAME.fullmatch(source.name):
        raise ValueError("Nama modul tidak valid")
    target = directory / source.name
    if target.exists():
        if digest(source) != digest(target):
            raise ValueError(f"Modul bernama sama mempunyai isi berbeda: {source.name}")
    else:
        shutil.copyfile(source, target)


def gather_modules(dist, destination, progress):
    progress.emit("stage", stage="discover_modules")
    for path in sorted(dist.rglob("*.ko")):
        if path.is_symlink():
            raise ValueError("Modul symlink tidak diizinkan")
        register_module(path, destination)
    for path in sorted(dist.rglob("*")):
        if "modules" not in path.name or not path.name.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar")):
            continue
        progress.emit("stage", stage="read_archive", item=path.name)
        total = 0
        with tarfile.open(path, "r:*") as archive:
            for member in archive:
                member_path = PurePosixPath(member.name)
                if member_path.is_absolute() or ".." in member_path.parts or "\\" in member.name:
                    raise ValueError("Path tidak aman dalam arsip modul")
                total += member.size
                if total > MAX_ARCHIVE:
                    raise ValueError("Arsip modul terlalu besar")
                if not member_path.name.endswith(".ko"):
                    continue
                safe_member(member)
                if not member.isfile():
                    continue
                if not MODULE_NAME.fullmatch(member_path.name):
                    raise ValueError("Nama modul arsip tidak valid")
                with archive.extractfile(member) as stream:
                    data = stream.read()
                target = destination / member_path.name
                if target.exists():
                    if hashlib.sha256(data).hexdigest() != digest(target):
                        raise ValueError(f"Modul arsip ambigu: {target.name}")
                else:
                    target.write_bytes(data)


def prepare(args, progress):
    if args.output.exists():
        raise ValueError("Output sudah ada; gunakan direktori baru")
    requested = read_load_list(args.load_list)
    release = image_release(args.dist / "Image")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kernel-prepare-", dir=args.output.parent) as scratch:
        scratch = Path(scratch)
        candidates = scratch / "candidates"
        candidates.mkdir()
        gather_modules(args.dist, candidates, progress)
        files = {path.name: path for path in candidates.iterdir()}
        missing = set(requested) - files.keys()
        if missing:
            raise ValueError("Modul recovery tidak tersedia: " + ", ".join(sorted(missing)))
        by_id = {}
        for name in files:
            identity = module_id(name)
            if identity in by_id:
                raise ValueError("Nama modul dengan normalisasi yang sama")
            by_id[identity] = name
        metadata = {}
        order = []
        visiting = set()

        def visit(name):
            if name in visiting:
                raise ValueError(f"Siklus dependency modul: {name}")
            if name in metadata:
                return
            visiting.add(name)
            try:
                info = modinfo(files[name])
                if info["vermagic"].split()[0] != release:
                    raise ValueError(f"ABI kernel tidak cocok: {name}")
            except ValueError:
                progress.failed += 1
                progress.processed += 1
                progress.emit("item_failure", item=name)
                raise
            for dependency in filter(None, info.get("depends", "").split(",")):
                identity = dependency.replace("-", "_")
                if identity not in by_id:
                    raise ValueError(f"Dependency {dependency} untuk {name} tidak tersedia")
                visit(by_id[identity])
            metadata[name] = info
            visiting.remove(name)
            order.append(name)

        for name in requested:
            visit(name)
        if len({entry["vermagic"] for entry in metadata.values()}) != 1:
            raise ValueError("Flag vermagic antar-modul tidak sama")
        progress.total = len(order)
        progress.emit("stage", stage="prepare_modules")
        staging = scratch / "prepared"
        modules = staging / "modules"
        modules.mkdir(parents=True)
        manifest = []
        for name in order:
            shutil.copyfile(files[name], modules / name)
            manifest.append({"file": name, "sha256": digest(modules / name)})
            progress.advance()
        shutil.copyfile(args.dist / "Image", staging / "kernel")
        (staging / "modules.load").write_text("\n".join(order) + "\n")
        dep_lines = []
        for name in order:
            dependencies = [by_id[item.replace("-", "_")] for item in metadata[name].get("depends", "").split(",") if item]
            dep_lines.append(f"{name}: {' '.join(dependencies)}")
        (modules / "modules.dep").write_text("\n".join(dep_lines) + "\n")
        (modules / "modules.load").write_text("\n".join(order) + "\n")
        info = {
            "schema_version": 1,
            "device": "cupid",
            "kernel_release": release,
            "vermagic": next(iter(metadata.values()))["vermagic"],
            "kernel_source_revision": args.source_revision,
            "build_patches": source_patches(),
            "image_sha256": digest(staging / "kernel"),
            "modules": manifest,
        }
        (staging / "kernel-info.json").write_text(json.dumps(info, indent=2) + "\n")
        dtbs = staging / "dtbs"
        for path in args.dist.rglob("*"):
            if path.is_file() and (path.suffix in (".dtb", ".dtbo") or path.name in ("dtb.img", "dtbo.img")):
                target = dtbs / path.relative_to(args.dist)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        staging.rename(args.output)
        return info


def install(args, progress):
    if not (args.device / "BoardConfig.mk").is_file():
        raise ValueError("Device tree tidak ditemukan")
    prebuilt = args.device / "prebuilt"
    prebuilt.mkdir(exist_ok=True)
    if (prebuilt / "modules").exists():
        raise ValueError("Modul telah dipasang; gunakan checkout device baru")
    with tempfile.TemporaryDirectory(prefix="kernel-install-", dir=prebuilt) as scratch:
        stage = Path(scratch)
        extract_regular(args.bundle, stage)
        info = json.loads((stage / "kernel-info.json").read_text())
        if info["device"] != "cupid" or info["kernel_source_revision"] != args.source_revision:
            raise ValueError("Perangkat atau revisi bundle berbeda dari konfigurasi build")
        if info.get("build_patches") != source_patches():
            raise ValueError("Patch kernel bundle berbeda dari konfigurasi build")
        if image_release(stage / "kernel") != info["kernel_release"] or digest(stage / "kernel") != info["image_sha256"]:
            raise ValueError("Image bundle tidak cocok dengan manifest")
        requested = read_load_list(stage / "modules.load")
        recorded = {entry["file"]: entry["sha256"] for entry in info["modules"]}
        present = {path.name for path in (stage / "modules").glob("*.ko")}
        if set(requested) != set(recorded) or present != set(recorded) or len(recorded) != len(info["modules"]):
            raise ValueError("Daftar modul bundle tidak lengkap atau duplikat")
        progress.total = len(recorded)
        progress.emit("stage", stage="verify_bundle")
        for name, expected in recorded.items():
            if not MODULE_NAME.fullmatch(name):
                raise ValueError("Nama modul bundle tidak valid")
            path = stage / "modules" / name
            if digest(path) != expected or modinfo(path)["vermagic"] != info["vermagic"]:
                raise ValueError(f"Modul bundle tidak valid: {name}")
            progress.advance()
        # Only the freshly fetched device base contains these obsolete 5.10 files.
        old_modules = args.device / "recovery/root/vendor/lib/modules"
        if old_modules.is_symlink():
            raise ValueError("Direktori modul lama berupa symlink")
        for path in old_modules.rglob("*"):
            if path.is_symlink():
                raise ValueError("Direktori modul lama mempunyai symlink")
        for path in old_modules.rglob("*"):
            if path.is_file():
                path.unlink()
        shutil.copyfile(stage / "kernel", prebuilt / "kernel")
        shutil.copytree(stage / "modules", prebuilt / "modules")
        shutil.copyfile(stage / "kernel-info.json", prebuilt / "kernel-info.json")
        shutil.copyfile(stage / "modules.load", args.device / "modules.load.recovery")
        return info


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--dist", type=Path, required=True)
    prepare_parser.add_argument("--load-list", type=Path, required=True)
    prepare_parser.add_argument("--output", type=Path, required=True)
    install_parser = commands.add_parser("install")
    install_parser.add_argument("--bundle", type=Path, required=True)
    install_parser.add_argument("--device", type=Path, required=True)
    sources = json.loads((Path(__file__).resolve().parents[1] / "config/sources.json").read_text())
    for command in (prepare_parser, install_parser):
        command.add_argument("--source-revision", default=sources["kernel"]["revision"])
    args = parser.parse_args()
    progress = Progress()
    try:
        result = prepare(args, progress) if args.command == "prepare" else install(args, progress)
    except KeyboardInterrupt:
        progress.emit("summary", status="cancelled", committed=False, exit_code=130)
        return 130
    except (ValueError, OSError, KeyError, IndexError, struct.error, tarfile.TarError) as error:
        progress.emit("failure", reason=str(error))
        progress.emit("summary", status="failed", committed=False, exit_code=1)
        return 1
    progress.emit("summary", status="completed", committed=True, exit_code=0)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
