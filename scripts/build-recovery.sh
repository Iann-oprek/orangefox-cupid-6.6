#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
export PATH="$WORK_DIR/tools/bin:$PATH"
export REPO_REV="$(source_value repo tag)"
export GIT_TERMINAL_PROMPT=0

require_space 55
mkdir -p "$ARTIFACT_DIR/recovery"
fetch_source fox_sync "$WORK_DIR/fox-sync"
cd "$WORK_DIR/fox-sync"
bash orangefox_sync.sh --branch 12.1 --path "$WORK_DIR/orangefox"

FOX_DIR="$WORK_DIR/orangefox"
DEVICE_DIR="$FOX_DIR/device/xiaomi/cupid"
fetch_source device_base "$DEVICE_DIR"
cp -a "$PROJECT_DIR/device-overrides/." "$DEVICE_DIR/"
python3 "$PROJECT_DIR/scripts/kernel_bundle.py" install \
    --bundle "$ARTIFACT_DIR/kernel-bundle.tar.gz" --device "$DEVICE_DIR"

cd "$FOX_DIR"
git -C bootable/recovery fetch --depth=1 origin "$(source_value fox_recovery revision)"
git -C bootable/recovery checkout --detach "$(source_value fox_recovery revision)"
repo manifest -r -o "$WORK_DIR/fox-sources.xml"
git -C bootable/recovery rev-parse HEAD > "$ARTIFACT_DIR/recovery/fox-revision.txt"
git -C vendor/recovery rev-parse HEAD > "$ARTIFACT_DIR/recovery/fox-vendor-revision.txt"

export FOX_BUILD_DEVICE=cupid
export LC_ALL=C
export TZ=UTC
export USE_CCACHE=0
set +u
source build/envsetup.sh
source "$DEVICE_DIR/vendorsetup.sh"
lunch twrp_cupid-eng
mka -j2 recoveryimage
set -u

python3 "$PROJECT_DIR/scripts/collect-recovery.py" \
    --product "$FOX_DIR/out/target/product/cupid" \
    --output "$ARTIFACT_DIR/recovery"
cp "$DEVICE_DIR/prebuilt/kernel-info.json" "$ARTIFACT_DIR/recovery/"
cp "$PROJECT_DIR/config/sources.json" "$ARTIFACT_DIR/recovery/"
cp "$WORK_DIR/fox-sources.xml" "$ARTIFACT_DIR/recovery/resolved-fox-manifest.xml"
cp "$PROJECT_DIR/ARTIFACT-NOTES.txt" "$ARTIFACT_DIR/recovery/"
cd "$ARTIFACT_DIR/recovery"
sha256sum -- * > SHA256SUMS
printf 'Recovery tersimpan: %s\n' "$ARTIFACT_DIR/recovery"
