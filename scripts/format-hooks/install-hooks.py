#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Install repository hooks while preserving the currently inherited hook directory."""

import os
import shutil
import subprocess
from pathlib import Path

# the hooks of scripts/format-hooks (pre-commit and commit-msg run the pre-commit framework,
# .pre-commit-config.yaml), each after an inherited one
WRAPPED = ("pre-commit", "commit-msg", "pre-push")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def main():
    root = Path(git("rev-parse", "--show-toplevel")).resolve()
    os.chdir(root)
    gitdir = Path(git("rev-parse", "--absolute-git-dir"))
    dispatch = gitdir / "format-hooks"
    inherited = Path(git("rev-parse", "--git-path", "hooks")).expanduser().resolve()
    missing = [name for name in ("pre-commit", "ruff", "clang-format") if not shutil.which(name)]
    if missing:
        raise SystemExit("Install the formatting tools on PATH first: " + ", ".join(missing))
    if inherited != dispatch:
        if dispatch.exists():
            raise SystemExit(f"Refusing to replace existing dispatch directory: {dispatch}")
        dispatch.mkdir()
        if inherited.is_dir():
            for hook in inherited.iterdir():
                if (
                    hook.is_file()
                    and os.access(hook, os.X_OK)
                    and not hook.name.endswith(".sample")
                ):
                    name = hook.name + ".inherited" if hook.name in WRAPPED else hook.name
                    (dispatch / name).symlink_to(hook)
    for name in WRAPPED:
        hook = dispatch / name
        if hook.is_symlink():
            # an inherited hook linked by an earlier install that did not wrap it: it runs as
            # NAME.inherited, and the copy below must not write through the link
            inherited_link = dispatch / (name + ".inherited")
            if inherited_link.exists() or inherited_link.is_symlink():
                hook.unlink()
            else:
                hook.rename(inherited_link)
        shutil.copyfile(root / f"scripts/format-hooks/{name}.sh", hook)
        hook.chmod(0o755)
    subprocess.run(["git", "config", "--local", "core.hooksPath", str(dispatch)], check=True)
    print(
        f"Installed the {', '.join(WRAPPED)} hooks in {dispatch}; inherited hooks remain in {inherited}."
    )


if __name__ == "__main__":
    main()
