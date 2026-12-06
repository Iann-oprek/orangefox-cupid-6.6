#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "$0")/common.sh"

[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || {
    printf 'Build membutuhkan Linux x86_64.\n' >&2
    exit 1
}

sudo apt-get update
sudo apt-get install -y --no-install-recommends \
    bc bison build-essential ca-certificates cpio curl device-tree-compiler \
    flex g++-multilib gcc-multilib git git-lfs gnupg gperf kmod \
    lib32ncurses-dev lib32readline-dev lib32z1-dev libelf-dev liblz4-tool \
    libncurses5 libncurses-dev libsdl1.2-dev libssl-dev libxml2-utils \
    lz4 lzop openjdk-11-jdk python-is-python3 python3 rsync schedtool \
    squashfs-tools unzip xz-utils zip zlib1g-dev

git -c user.name='OrangeFox CI' -c user.email='orangefox-ci@users.noreply.github.com' var GIT_AUTHOR_IDENT
export GIT_AUTHOR_NAME='OrangeFox CI'
export GIT_AUTHOR_EMAIL='orangefox-ci@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
if [[ -n ${GITHUB_ENV:-} ]]; then
    printf '%s\n' \
        "GIT_AUTHOR_NAME=$GIT_AUTHOR_NAME" "GIT_AUTHOR_EMAIL=$GIT_AUTHOR_EMAIL" \
        "GIT_COMMITTER_NAME=$GIT_COMMITTER_NAME" "GIT_COMMITTER_EMAIL=$GIT_COMMITTER_EMAIL" >> "$GITHUB_ENV"
fi
git lfs install --skip-repo

fetch_source repo "$WORK_DIR/tools/git-repo"
mkdir -p "$WORK_DIR/tools/bin"
install -m 0755 "$WORK_DIR/tools/git-repo/repo" "$WORK_DIR/tools/bin/repo"
if [[ -n ${GITHUB_PATH:-} ]]; then
    printf '%s\n' "$WORK_DIR/tools/bin" >> "$GITHUB_PATH"
    printf 'REPO_REV=%s\n' "$(source_value repo tag)" >> "$GITHUB_ENV"
fi
printf 'Repo siap. Untuk build lokal: export PATH="%s:$PATH"\n' "$WORK_DIR/tools/bin"
