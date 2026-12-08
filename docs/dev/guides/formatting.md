# Formatting C and Python

Install the developer tools as normal commands on `PATH`, using Python 3.11 or newer. The pins are
those of `scripts/tests-ci.sh`. On Debian:

```sh
sudo apt install clang-format clang-format-19 pipx
pipx install ruff==0.17.0
pipx install pre-commit==4.7.0
pipx ensurepath
# In a new shell, check that clang-format --version reports 19.1.7.
python3 scripts/format-hooks/install-hooks.py
```

The installer sets this checkout's local `core.hooksPath` to a dispatch directory inside its Git
directory and links the executable hooks of the previously active hook directory into it; an
inherited hook runs first, then the pre-commit framework (its `commit-msg` stage checks the commit
subject, `scripts/format-hooks/commit-subject.py`, where `scripts/publish/` is present). Run it
again to refresh the wrappers. To undo it, `git config --local --unset core.hooksPath` (or restore
the checkout's earlier local value).

```sh
scripts/format all    # Format all tracked files; exits nonzero when files change.
scripts/format check  # Check all tracked files without changing them.
python3 tests/unit/formatting/test_hooks.py
```

The settings are in `pyproject.toml` (`[tool.ruff]`: 100 columns, Python 3.11) and `.clang-format`
(LLVM style, 100 columns, include sorting off). The only Ruff lint rules are `I` and `F401`; an
import kept on purpose, for its side effect or as a re-export, gets `# noqa: F401` and a few words
why. Which files pre-commit selects (tracked Python by extension or shebang, `.c` and `.h`) and
what it excludes are in `.pre-commit-config.yaml`; its cache lives under `build/pre-commit`.

On commit, pre-commit checks the staged content. A formatting change blocks the commit: review it,
stage it and commit again. pre-commit never stages formatter changes or discards unstaged edits;
if restoring unstaged changes conflicts with a formatter edit it rolls the formatting back and
blocks the commit.

## Before a push

Push `main` to GitHub with `scripts/push-main` (usage and behaviour: its header and
`scripts/act-check`, which it runs on the commit in a throwaway clone, in the CI's `debian:trixie`
container through [nektos/act](https://github.com/nektos/act): the public Tests workflow's `lint`
and `unit` jobs, and the Test guest workflow when the commit changes `guest/`, `meson/` or
`packaging/debian/build-deps/`, or with `--guest`). It takes about 7 minutes without the guest
build and 16 with it, and writes a stamp `build/act/passed/<sha>` when the jobs pass. The check is
not a pre-push hook because git opens the connection before running that hook and GitHub drops the
idle connection during the minutes the check takes; the `pre-push` hook only looks for the stamp
and refuses a push of `main` to a GitHub URL without one (other branches and remotes are not held
up; `git push --no-verify` skips it).

The jobs run on a temporary copy of each workflow with only the container image replaced, by
`beanjar-act-node:trixie`: the stock `debian:trixie` plus this machine's `node`, which the
node-based actions need and the real runner supplies. The arm64 unit entry is not covered, and
act's artifact server cannot take the workflows' uploads, so no artifacts are kept.
