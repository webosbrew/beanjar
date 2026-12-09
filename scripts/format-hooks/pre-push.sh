#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Git's pre-push hook: what is pushed is on stdin. The inherited hook runs first. Then, for an
# update of refs/heads/main going to a GitHub remote, the dry run of what
# .github/workflows/publish.yml does on every main push: scripts/publish/sync.py export builds the
# public commits from the pushed sha and scans them (leak patterns, gitleaks) without pushing. A
# failure blocks the push with sync.py's message, so the publish workflow does not fail afterwards.
# Other branches, deletions, other remotes (source syncs to the project's hosts) and trees without
# scripts/publish (the public repository) are not held up; `git push --no-verify` skips the hook.
#
# gitleaks is the workflow's own: GITLEAKS_VERSION and GITLEAKS_SHA256 are read from publish.yml,
# and build/tools/gitleaks-<version>/gitleaks is downloaded from the URL the workflow uses, checked
# against the checksum (a mismatch refuses and deletes the file) and put first on PATH. On anything
# but Linux x86_64 the hook uses the gitleaks on PATH, and says `install gitleaks` when there is none.
set -eu
hookdir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(git rev-parse --show-toplevel)
input=$(cat)
if [ -x "$hookdir/pre-push.inherited" ]; then
    printf '%s\n' "$input" | "$hookdir/pre-push.inherited" "$@"
fi
case ${2:-} in *github.com[:/]*) ;; *) exit 0 ;; esac
[ -f "$root/scripts/publish/sync.py" ] || exit 0
# the repository pushed to, as the workflow's GITHUB_REPOSITORY (owner/name)
slug=${2#*github.com[:/]}
slug=${slug%.git}

# the workflow's gitleaks, first on PATH; returns 1 where it does not apply
pin_gitleaks() {
    workflow=$root/.github/workflows/publish.yml
    [ "$(uname -sm)" = "Linux x86_64" ] && [ -f "$workflow" ] || return 1
    version=$(sed -n 's/^ *GITLEAKS_VERSION: *//p' "$workflow" | tr -d "\"'")
    sum=$(sed -n 's/^ *GITLEAKS_SHA256: *//p' "$workflow" | tr -d "\"'")
    [ -n "$version" ] && [ -n "$sum" ] || return 1
    dir=$root/build/tools/gitleaks-$version
    if [ ! -x "$dir/gitleaks" ]; then
        mkdir -p "$dir"
        tarball=$(mktemp "$dir/download.XXXXXX")
        echo "pre-push: downloading gitleaks $version" >&2
        curl -fsSL -o "$tarball" \
            "https://github.com/gitleaks/gitleaks/releases/download/v${version}/gitleaks_${version}_linux_x64.tar.gz" || {
            rm -f "$tarball"
            echo "pre-push: could not download gitleaks $version (or --no-verify)" >&2
            exit 1
        }
        echo "$sum  $tarball" | sha256sum -c - >/dev/null 2>&1 || {
            rm -f "$tarball"
            echo "pre-push: the gitleaks $version download does not match the checksum in publish.yml; refused and deleted" >&2
            exit 1
        }
        tar -xzf "$tarball" -C "$dir" gitleaks
        rm -f "$tarball"
    fi
    PATH=$dir:$PATH
    export PATH
}

pinned=
while read -r _ sha remote_ref _; do
    case $sha in ''|0000000000000000000000000000000000000000) continue ;; esac
    [ "$remote_ref" = refs/heads/main ] || continue
    if [ -z "$pinned" ]; then
        pin_gitleaks || true
        pinned=1
    fi
    command -v gitleaks >/dev/null 2>&1 || {
        echo "pre-push: gitleaks not found: install gitleaks (the publish check needs it; or --no-verify)" >&2
        exit 1
    }
    echo "pre-push: checking that $sha publishes (scripts/publish/sync.py export --dry-run)" >&2
    # as the workflow without a token: the public repository is only read
    GIT_TERMINAL_PROMPT=0 python3 "$root/scripts/publish/sync.py" export \
        --source "$root" --ref "$sha" --target https://github.com/webosbrew/beanjar.git \
        --branch main --source-slug "$slug" --require-gitleaks --dry-run --missing-target-ok >&2 || {
        echo "pre-push: $sha would fail the publish workflow; not pushing (or --no-verify)" >&2
        exit 1
    }
done <<EOT
$input
EOT
