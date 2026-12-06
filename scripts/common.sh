#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
WORK_DIR="$PROJECT_DIR/work"
ARTIFACT_DIR="$PROJECT_DIR/artifacts"

source_value() {
    python3 - "$PROJECT_DIR/config/sources.json" "$1" "$2" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as source:
    print(json.load(source)[sys.argv[2]][sys.argv[3]])
PY
}

fetch_source() {
    local name=$1 destination=$2 revision
    revision=$(source_value "$name" revision)
    if [[ -e "$destination" ]]; then
        printf 'Target sudah ada: %s. Gunakan checkout build baru.\n' "$destination" >&2
        return 1
    fi
    printf 'Mengambil %s @ %s\n' "$name" "$revision"
    mkdir -p "$destination"
    git -C "$destination" init --quiet
    git -C "$destination" remote add origin "$(source_value "$name" url)"
    git -C "$destination" fetch --depth=1 origin "$revision"
    git -C "$destination" -c advice.detachedHead=false checkout --quiet --detach FETCH_HEAD
    [[ $(git -C "$destination" rev-parse HEAD) == "$revision" ]]
}

require_space() {
    python3 - "$PROJECT_DIR" "$1" <<'PY'
import shutil
import sys
free = shutil.disk_usage(sys.argv[1]).free / 1024**3
minimum = int(sys.argv[2])
print(f"Ruang kosong: {free:.1f} GiB; minimum awal job: {minimum} GiB", flush=True)
if free < minimum:
    raise SystemExit("Ruang runner tidak cukup. Gunakan runner dengan disk lebih besar.")
PY
}
