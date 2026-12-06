#!/usr/bin/env bash
set -euo pipefail

DEVICE_DIR=$1
export FOX_BUILD_DEVICE=cupid
export LC_ALL=C
export TZ=UTC
export USE_CCACHE=0

set +eu
source build/envsetup.sh
source "$DEVICE_DIR/vendorsetup.sh" || exit "$?"
set -e

lunch twrp_cupid-eng
mka -j2 recoveryimage
