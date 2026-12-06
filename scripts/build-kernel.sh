#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
export PATH="$WORK_DIR/tools/bin:$PATH"
export REPO_REV="$(source_value repo tag)"
export GIT_TERMINAL_PROMPT=0

require_space 48
mkdir -p "$WORK_DIR/kernel" "$ARTIFACT_DIR"
cd "$WORK_DIR/kernel"
repo init --depth=1 --no-clone-bundle \
    --repo-rev="$(source_value repo tag)" \
    -u "$(source_value kernel_manifest url)" \
    -b "$(source_value kernel_manifest revision)"
mkdir -p .repo/local_manifests
cp "$PROJECT_DIR/manifests/kernel-local.xml" .repo/local_manifests/cupid.xml
repo sync -c -j4 --no-clone-bundle --no-tags --fail-fast
repo manifest -r -o "$WORK_DIR/kernel-sources.xml"

[[ $(git -C vendor/xiaomi/sm8450-kernel rev-parse HEAD) == "$(source_value kernel revision)" ]]
grep -q '^VERSION = 6$' vendor/xiaomi/sm8450-kernel/Makefile
grep -q '^PATCHLEVEL = 6$' vendor/xiaomi/sm8450-kernel/Makefile
for patch_file in "$PROJECT_DIR"/patches/kernel/*.patch; do
    printf 'Menerapkan patch kernel: %s\n' "${patch_file##*/}"
    git -C vendor/xiaomi/sm8450-kernel apply --check "$patch_file"
    git -C vendor/xiaomi/sm8450-kernel apply "$patch_file"
done
git -C vendor/xiaomi/sm8450-kernel diff > "$WORK_DIR/kernel-source.patch"
clang_dir="$PWD/prebuilts/clang/host/linux-x86/$(source_value clang directory)"
[[ -x "$clang_dir/bin/clang" ]]
"$clang_dir/bin/clang" --version

tools/bazel run \
    --jobs=2 --local_resources=memory=4096 --lto=thin \
    --//vendor/xiaomi/sm8450-modules/qcom/opensource/audio-kernel:target_product=cupid \
    //vendor/xiaomi/sm8450-build:sm8450_dist -- \
    --destdir="$WORK_DIR/kernel-dist"

python3 "$PROJECT_DIR/scripts/kernel_bundle.py" prepare \
    --dist "$WORK_DIR/kernel-dist" \
    --load-list "$PROJECT_DIR/device-overrides/modules.load.recovery" \
    --output "$WORK_DIR/kernel-prepared"
cp "$PROJECT_DIR/config/sources.json" "$WORK_DIR/kernel-prepared/sources.json"
cp "$WORK_DIR/kernel-sources.xml" "$WORK_DIR/kernel-prepared/resolved-manifest.xml"
cp "$WORK_DIR/kernel-source.patch" "$WORK_DIR/kernel-prepared/kernel-source.patch"
tar -C "$WORK_DIR/kernel-prepared" -czf "$ARTIFACT_DIR/kernel-bundle.tar.gz" .
printf 'Kernel bundle: %s\n' "$ARTIFACT_DIR/kernel-bundle.tar.gz"
