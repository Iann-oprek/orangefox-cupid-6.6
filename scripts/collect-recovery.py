#!/usr/bin/env python3
import argparse
import shutil
import struct
import zipfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    image = args.product / "recovery.img"
    size = image.stat().st_size
    with image.open("rb") as source:
        header = source.read(1584)
    if len(header) < 1584 or header[:8] != b"ANDROID!":
        raise SystemExit("Recovery bukan Android boot image")
    kernel_size, ramdisk_size = struct.unpack_from("<II", header, 8)
    version = struct.unpack_from("<I", header, 40)[0]
    if version != 4 or kernel_size != 0 or ramdisk_size == 0:
        raise SystemExit("Recovery cupid harus header v4, tanpa kernel, dengan ramdisk")
    if size > 104857600 or size < 4096 + ramdisk_size:
        raise SystemExit("Ukuran recovery tidak valid untuk partisi cupid")
    args.output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(image, args.output / "recovery.img")
    installers = sorted(args.product.glob("OrangeFox*.zip"))
    if not installers:
        raise SystemExit("Installer OrangeFox tidak dihasilkan; periksa log build")
    for installer in installers:
        with zipfile.ZipFile(installer) as archive:
            bad = archive.testzip()
            if bad:
                raise SystemExit("Installer ZIP rusak")
        shutil.copyfile(installer, args.output / installer.name)
    print(f"Recovery v{version}: {size} bytes; {len(installers)} installer ZIP")


if __name__ == "__main__":
    main()
