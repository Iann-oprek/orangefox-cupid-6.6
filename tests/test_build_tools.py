import io
import json
import os
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


RELEASE = "6.6.163-android15-test"
VERMAGIC = RELEASE + " SMP preempt mod_unload modversions aarch64"


def elf_module(vermagic=VERMAGIC, depends="", machine=183):
    names = b"\0.shstrtab\0.modinfo\0"
    metadata = f"vermagic={vermagic}\0depends={depends}\0".encode()
    names_offset = 64
    info_offset = names_offset + len(names)
    sections_offset = info_offset + len(metadata)
    ident = b"\x7fELF\x02\x01\x01" + b"\0" * 9
    header = ident + struct.pack("<HHIQQQIHHHHHH", 1, machine, 1, 0, 0, sections_offset, 0, 64, 0, 0, 64, 3, 1)
    empty = b"\0" * 64
    strings = struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, names_offset, len(names), 0, 0, 1, 0)
    info = struct.pack("<IIQQQQIIQQ", 11, 1, 0, 0, info_offset, len(metadata), 0, 0, 1, 0)
    return header + names + metadata + empty + strings + info


def kernel_image(release=RELEASE):
    header = bytearray(64)
    header[56:60] = b"ARM\x64"
    return bytes(header) + f"Linux version {release} (test fixture)\0".encode()


class KernelToolsTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.dist = self.root / "dist"
        self.dist.mkdir()
        (self.dist / "Image").write_bytes(kernel_image())
        self.load_list = self.root / "modules.load"
        self.load_list.write_text("touch.ko\n")
        self.output = self.root / "prepared"

    def run_prepare(self, expected=0):
        command = [sys.executable, str(ROOT / "scripts/kernel_bundle.py"), "prepare", "--dist", str(self.dist),
                   "--load-list", str(self.load_list), "--output", str(self.output)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        events = [json.loads(line) for line in result.stderr.splitlines()]
        self.assertEqual(events[0]["event"], "start")
        self.assertEqual(sum(event["event"] == "summary" for event in events), 1)
        self.assertEqual(events[-1]["exit_code"], expected)
        for event in events:
            self.assertEqual(event["processed"], event["succeeded"] + event["failed"] + event["skipped"])
        if expected:
            self.assertFalse(self.output.exists())
            self.assertEqual(result.stdout, "")
        else:
            json.loads(result.stdout)
        return result

    def bundle(self):
        path = self.root / "bundle.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            archive.add(self.output, arcname=".")
        return path

    def device(self):
        device = self.root / "cupid"
        old = device / "recovery/root/vendor/lib/modules/1.1"
        old.mkdir(parents=True)
        (device / "BoardConfig.mk").write_text("DEVICE_PATH := device/xiaomi/cupid\n")
        (old / "old.ko").write_bytes(elf_module("5.10.0 SMP"))
        return device

    def run_install(self, bundle, device, expected=0):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/kernel_bundle.py"), "install",
                                 "--bundle", str(bundle), "--device", str(device)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result

    def test_dependency_closure_from_nested_archive_preserves_bytes(self):
        touch = elf_module(depends="clk_core")
        clock = elf_module()
        with tarfile.open(self.dist / "modules_install.tar.gz", "w:gz") as archive:
            for name, data in (("touch.ko", touch), ("clk-core.ko", clock)):
                entry = tarfile.TarInfo(f"lib/modules/{RELEASE}/kernel/{name}")
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        self.run_prepare()
        self.assertEqual((self.output / "modules.load").read_text().splitlines(), ["clk-core.ko", "touch.ko"])
        self.assertEqual((self.output / "modules/touch.ko").read_bytes(), touch)
        self.assertIn("touch.ko: clk-core.ko", (self.output / "modules/modules.dep").read_text())

    def test_kernel_510_is_rejected(self):
        (self.dist / "Image").write_bytes(kernel_image("5.10.0-test"))
        self.run_prepare(expected=1)

    def test_module_510_is_rejected_and_failure_counted(self):
        (self.dist / "touch.ko").write_bytes(elf_module("5.10.0 SMP"))
        result = self.run_prepare(expected=1)
        summary = json.loads(result.stderr.splitlines()[-1])
        self.assertEqual(summary["failed"], 1)

    def test_different_66_release_is_rejected(self):
        (self.dist / "touch.ko").write_bytes(elf_module("6.6.162-android15-test SMP"))
        self.run_prepare(expected=1)

    def test_non_arm64_module_is_rejected(self):
        (self.dist / "touch.ko").write_bytes(elf_module(machine=62))
        self.run_prepare(expected=1)

    def test_missing_module_is_rejected(self):
        self.run_prepare(expected=1)

    def test_empty_load_list_is_rejected(self):
        self.load_list.write_text("")
        self.run_prepare(expected=1)

    def test_missing_dependency_is_rejected(self):
        (self.dist / "touch.ko").write_bytes(elf_module(depends="missing_clock"))
        self.run_prepare(expected=1)

    def test_dependency_cycle_is_rejected(self):
        (self.dist / "touch.ko").write_bytes(elf_module(depends="clock"))
        (self.dist / "clock.ko").write_bytes(elf_module(depends="touch"))
        self.run_prepare(expected=1)

    def test_archive_path_escape_is_rejected(self):
        with tarfile.open(self.dist / "modules_install.tar.gz", "w:gz") as archive:
            entry = tarfile.TarInfo("../outside.ko")
            data = elf_module()
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
        self.run_prepare(expected=1)
        self.assertFalse((self.root / "outside.ko").exists())

    def test_ambiguous_module_is_rejected(self):
        (self.dist / "touch.ko").write_bytes(elf_module())
        other = self.dist / "other"
        other.mkdir()
        (other / "touch.ko").write_bytes(elf_module(depends="clock"))
        self.run_prepare(expected=1)

    def test_install_replaces_old_modules_only_after_validation(self):
        (self.dist / "touch.ko").write_bytes(elf_module())
        self.run_prepare()
        device = self.device()
        self.run_install(self.bundle(), device)
        self.assertFalse(any((device / "recovery/root/vendor/lib/modules").rglob("*.ko")))
        self.assertEqual((device / "prebuilt/modules/touch.ko").read_bytes(), elf_module())
        self.assertEqual((device / "prebuilt/kernel").read_bytes(), kernel_image())

    def test_tampered_bundle_keeps_existing_device_files(self):
        (self.dist / "touch.ko").write_bytes(elf_module())
        self.run_prepare()
        (self.output / "modules/touch.ko").write_bytes(elf_module() + b"tampered")
        device = self.device()
        self.run_install(self.bundle(), device, expected=1)
        self.assertTrue((device / "recovery/root/vendor/lib/modules/1.1/old.ko").exists())
        self.assertFalse((device / "prebuilt/modules").exists())

    def test_bundle_with_different_source_patches_is_rejected(self):
        (self.dist / "touch.ko").write_bytes(elf_module())
        self.run_prepare()
        info_path = self.output / "kernel-info.json"
        info = json.loads(info_path.read_text())
        info["build_patches"] = []
        info_path.write_text(json.dumps(info))
        device = self.device()
        self.run_install(self.bundle(), device, expected=1)
        self.assertTrue((device / "recovery/root/vendor/lib/modules/1.1/old.ko").exists())

    def test_bundle_symlink_is_rejected(self):
        bundle = self.root / "bad.tar.gz"
        with tarfile.open(bundle, "w:gz") as archive:
            entry = tarfile.TarInfo("modules/link")
            entry.type = tarfile.SYMTYPE
            entry.linkname = "../../outside"
            archive.addfile(entry)
        self.run_install(bundle, self.device(), expected=1)

    def test_progress_is_visible_before_child_exit(self):
        (self.dist / "touch.ko").write_bytes(elf_module())
        harness = """
import sys
sys.path.insert(0, sys.argv.pop(1))
import kernel_bundle as k
original = k.Progress.advance
def gated_advance(self):
    original(self)
    self.emit('progress')
    sys.stdin.readline()
k.Progress.advance = gated_advance
raise SystemExit(k.main())
"""
        command = [sys.executable, "-c", harness, str(ROOT / "scripts"), "prepare", "--dist", str(self.dist),
                   "--load-list", str(self.load_list), "--output", str(self.output)]
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        watchdog = threading.Timer(10, child.kill)
        watchdog.start()
        self.addCleanup(watchdog.cancel)
        try:
            while True:
                line = child.stderr.readline()
                self.assertTrue(line, "Child tidak mengirim progress")
                if json.loads(line)["event"] == "progress":
                    break
            self.assertIsNone(child.poll())
            child.stdin.write("continue\n")
            child.stdin.flush()
            stdout, stderr = child.communicate(timeout=5)
            self.assertEqual(child.returncode, 0, stderr)
            self.assertEqual(json.loads(stdout)["kernel_release"], RELEASE)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()
            watchdog.cancel()


class RecoveryBuildTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "build").mkdir()
        self.device = self.root / "device/xiaomi/cupid"
        self.device.mkdir(parents=True)
        (self.device / "vendorsetup.sh").write_text((ROOT / "device-overrides/vendorsetup.sh").read_text())
        self.events = self.root / "events"
        (self.root / "build/envsetup.sh").write_text("""
lunch() {
    printf 'lunch:%s\\n' "$*" >> "$BUILD_EVENTS"
    [[ "$FOX_BUILD_DEVICE" == cupid ]] || return 17
    return "$LUNCH_STATUS"
}
mka() {
    printf 'mka:%s\\n' "$*" >> "$BUILD_EVENTS"
    return "$MAKE_STATUS"
}
optional_cleanup() {
    [[ -s frameworks/base/services/core/xsd/vts/Android.mk ]] && printf ''
}
optional_cleanup
""")

    def run_build(self, lunch_status=0, make_status=0):
        return subprocess.run(
            ["bash", str(ROOT / "scripts/compile-recovery.sh"), str(self.device)],
            cwd=self.root,
            env=dict(os.environ, BUILD_EVENTS=str(self.events), LUNCH_STATUS=str(lunch_status),
                     MAKE_STATUS=str(make_status)),
            capture_output=True, text=True, timeout=5,
        )

    def test_optional_envsetup_probe_does_not_abort_build(self):
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.events.read_text().splitlines(),
                         ["lunch:twrp_cupid-eng", "mka:-j2 recoveryimage"])

    def test_failed_lunch_stops_before_compilation(self):
        result = self.run_build(lunch_status=7)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(self.events.read_text().splitlines(), ["lunch:twrp_cupid-eng"])

    def test_missing_device_setup_stops_before_lunch(self):
        (self.device / "vendorsetup.sh").unlink()
        result = self.run_build()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.events.exists())

    def test_failed_compilation_is_reported(self):
        result = self.run_build(make_status=9)
        self.assertEqual(result.returncode, 9, result.stderr)
        self.assertEqual(self.events.read_text().splitlines(),
                         ["lunch:twrp_cupid-eng", "mka:-j2 recoveryimage"])


class RecoveryArtifactTest(unittest.TestCase):
    def test_header_v4_ramdisk_and_installer_are_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            product = Path(temporary) / "product"
            product.mkdir()
            image = bytearray(4112)
            image[:8] = b"ANDROID!"
            struct.pack_into("<II", image, 8, 0, 16)
            struct.pack_into("<I", image, 40, 4)
            (product / "recovery.img").write_bytes(image)
            with zipfile.ZipFile(product / "OrangeFox-test.zip", "w") as archive:
                archive.writestr("recovery.img", image)
            command = [sys.executable, str(ROOT / "scripts/collect-recovery.py"), "--product", str(product),
                       "--output", str(Path(temporary) / "artifacts")]
            result = subprocess.run(command, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            struct.pack_into("<I", image, 8, 1024)
            (product / "recovery.img").write_bytes(image)
            result = subprocess.run(command, capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)


class SourceContractTest(unittest.TestCase):
    def test_kernel_manifest_matches_locked_sources(self):
        sources = json.loads((ROOT / "config/sources.json").read_text())
        manifest = ET.parse(ROOT / "manifests/kernel-local.xml").getroot()
        revisions = {project.attrib["path"]: project.attrib["revision"] for project in manifest.findall("project")}
        for name, path in {
            "kernel": "vendor/xiaomi/sm8450-kernel",
            "kernel_build": "vendor/xiaomi/sm8450-build",
            "kernel_devicetrees": "vendor/xiaomi/sm8450-devicetrees",
            "kernel_modules": "vendor/xiaomi/sm8450-modules",
            "clang": "prebuilts/clang/host/linux-x86",
        }.items():
            self.assertEqual(revisions[path], sources[name]["revision"])
        common = manifest.find("extend-project")
        self.assertEqual(common.attrib["revision"], sources["kernel_common"]["revision"])


if __name__ == "__main__":
    unittest.main()
