#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Git's pre-push hook: what is pushed is on stdin. The inherited hook runs first. Then, for an
# update of refs/heads/main going to a GitHub remote, the dry run of what
# .github/workflows/publish.yml does on every main push: scripts/publish/sync.py export builds the
# public commits from the pushed sha and scans them (leak patterns, gitleaks) without pushing. A
# failure blocks the push with sync.py's message, so the publish workflow does not fail afterwards.
# It needs gitleaks on PATH, as the workflow does. Other branches, deletions, other remotes (source
# syncs to the project's hosts) and trees without scripts/publish (the public repository) are not
# held up; `git push --no-verify` skips the hook.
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
while read -r _ sha remote_ref _; do
    case $sha in ''|0000000000000000000000000000000000000000) continue ;; esac
    [ "$remote_ref" = refs/heads/main ] || continue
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
