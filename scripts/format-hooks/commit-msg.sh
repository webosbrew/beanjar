#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Git's commit-msg hook: the inherited hook, then the commit-msg stage of .pre-commit-config.yaml.
set -eu
hookdir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -x "$hookdir/commit-msg.inherited" ]; then
    "$hookdir/commit-msg.inherited" "$@"
fi
root=$(git rev-parse --show-toplevel)
export PRE_COMMIT_HOME="$root/build/pre-commit"
exec pre-commit hook-impl \
    --config "$root/.pre-commit-config.yaml" --hook-type commit-msg \
    --hook-dir "$hookdir" -- "$@"
