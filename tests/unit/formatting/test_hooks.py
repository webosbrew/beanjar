#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real formatting hooks in isolated repositories."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
# what install-hooks.py needs on PATH (the CI's lint job has them all)
MISSING = [name for name in ("pre-commit", "ruff", "clang-format") if not shutil.which(name)]


@pytest.mark.skipif(bool(MISSING), reason=f"not installed: {', '.join(MISSING)}")
class TestHooks:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        base = tmp_path
        self.repo = base / "repo"
        self.repo.mkdir()
        inherited = base / "inherited-hooks"
        inherited.mkdir()
        commit_msg = inherited / "commit-msg"
        commit_msg.write_text("#!/bin/sh\nprintf 'called\\n' >> .git/commit-msg-calls\n")
        commit_msg.chmod(0o755)
        self.original_hook = commit_msg.read_bytes()
        self.commit_msg = commit_msg
        global_config = base / "gitconfig"
        global_config.write_text(f'[core]\n\thooksPath = "{inherited}"\n')
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=str(global_config), GIT_CONFIG_NOSYSTEM="1")
        self.env.pop("PRE_COMMIT_ALLOW_NO_CONFIG", None)
        for name in (
            ".pre-commit-config.yaml",
            ".clang-format",
            "pyproject.toml",
            "scripts/format-hooks/install-hooks.py",
            "scripts/format-hooks/commit-msg.sh",
            "scripts/format-hooks/commit-subject.py",
            "scripts/format-hooks/pre-commit.sh",
            "scripts/format-hooks/pre-push.sh",
            "scripts/format-hooks/python-format.py",
            "scripts/format",
        ):
            dest = self.repo / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, dest)
        (self.repo / "build").mkdir()
        (self.repo / ".gitignore").write_text("build/\n")
        self.run_cmd("git", "init", "-q")
        self.run_cmd("git", "config", "user.email", "fixture@example.invalid")
        self.run_cmd("git", "config", "user.name", "Formatting fixture")
        self.run_cmd("python3", "scripts/format-hooks/install-hooks.py")
        self.run_cmd("git", "add", ".")
        self.run_cmd("git", "commit", "-qm", "fixture")

    def run_cmd(self, *args, ok=True):
        result = subprocess.run(args, cwd=self.repo, env=self.env, text=True, capture_output=True)
        if ok:
            assert result.returncode == 0, result.stdout + result.stderr
        return result

    def test_reformat_blocks_commit_and_preserves_commit_msg(self):
        source = self.repo / "sample.py"
        source.write_text("x=1\n")
        self.run_cmd("git", "add", "sample.py")
        result = self.run_cmd("git", "commit", "-qm", "unformatted", ok=False)
        assert result.returncode != 0
        assert source.read_text() == "x = 1\n"
        assert self.run_cmd("git", "show", ":sample.py").stdout == "x=1\n"
        self.run_cmd("git", "add", "sample.py")
        self.run_cmd("git", "commit", "-qm", "formatted")
        assert (self.repo / ".git/commit-msg-calls").read_text() == "called\ncalled\n"
        assert self.commit_msg.read_bytes() == self.original_hook
        self.run_cmd("python3", "scripts/format-hooks/install-hooks.py")

    def github_remote(self):
        # the gate applies to main on GitHub only: a path with github.com/ in it stands for it
        bare = self.repo.parent / "github.com" / "remote.git"
        bare.parent.mkdir()
        self.run_cmd("git", "init", "-q", "--bare", str(bare))
        self.run_cmd("git", "remote", "add", "origin", str(bare))
        return bare

    def stub_publish(self, status, gitleaks=True):
        # sync.py stands in for the export: it records its arguments and exits with STATUS
        sync = self.repo / "scripts/publish/sync.py"
        sync.parent.mkdir(parents=True, exist_ok=True)
        sync.write_text(
            "import sys\n"
            "open('sync-calls', 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "import shutil\n"
            "open('sync-gitleaks', 'w').write(str(shutil.which('gitleaks')))\n"
            f"if {status}:\n"
            "    print('sync: stub says no', file=sys.stderr)\n"
            f"sys.exit({status})\n"
        )
        bindir = self.repo.parent / "bin"
        bindir.mkdir(exist_ok=True)
        tool = bindir / "gitleaks"
        tool.unlink(missing_ok=True)
        if gitleaks:
            tool.write_text("#!/bin/sh\n")
            tool.chmod(0o755)
        self.env["PATH"] = f"{bindir}:{os.environ['PATH']}"
        if not gitleaks:
            assert not shutil.which("gitleaks", path=self.env["PATH"]), (
                "a real gitleaks is installed"
            )

    def test_pre_push_dry_runs_the_publish_export_for_main_on_github(self):
        self.github_remote()
        self.stub_publish(0)
        head = self.run_cmd("git", "rev-parse", "HEAD").stdout.strip()
        self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main")
        call = (self.repo / "sync-calls").read_text().split()
        assert call[0] == "export"
        assert call[call.index("--ref") + 1] == head
        assert call[call.index("--target") + 1] == "https://github.com/webosbrew/beanjar.git"
        for flag in ("--dry-run", "--require-gitleaks", "--missing-target-ok"):
            assert flag in call
        assert call[call.index("--source-slug") + 1].endswith("remote")

    def test_pre_push_failure_blocks_with_the_message_and_no_verify_bypasses(self):
        self.github_remote()
        self.stub_publish(1)
        result = self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main", ok=False)
        assert result.returncode != 0
        assert "sync: stub says no" in result.stderr
        assert "would fail the publish workflow" in result.stderr
        self.run_cmd("git", "push", "-q", "--no-verify", "origin", "HEAD:refs/heads/main")

    def test_pre_push_wants_gitleaks(self):
        self.github_remote()
        self.stub_publish(0, gitleaks=False)
        result = self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main", ok=False)
        assert result.returncode != 0
        assert "install gitleaks" in result.stderr
        assert not (self.repo / "sync-calls").exists()

    def stub_pinned_download(self, sum_matches=True, arch="x86_64"):
        # publish.yml names the version and checksum; a stand-in curl "downloads" a tarball
        import hashlib
        import tarfile

        bindir = self.repo.parent / "bin"
        bindir.mkdir(exist_ok=True)
        (bindir / "gitleaks").unlink(missing_ok=True)
        payload = self.repo.parent / "payload"
        payload.mkdir(exist_ok=True)
        (payload / "gitleaks").write_text("#!/bin/sh\n")
        (payload / "gitleaks").chmod(0o755)
        tarball = self.repo.parent / "gitleaks.tar.gz"
        with tarfile.open(tarball, "w:gz") as tar:
            tar.add(payload / "gitleaks", arcname="gitleaks")
        digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
        if not sum_matches:
            digest = "0" * 64
        workflow = self.repo / ".github/workflows/publish.yml"
        workflow.parent.mkdir(parents=True, exist_ok=True)
        workflow.write_text(
            f"env:\n  TARGET_REPO: x/y\n  GITLEAKS_VERSION: 9.8.7\n  GITLEAKS_SHA256: {digest}\n"
        )
        curl = bindir / "curl"
        curl.write_text(
            "#!/bin/sh\n"
            'echo "$@" >> "' + str(self.repo.parent / "curl-calls") + '"\n'
            'while [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
            f'cp "{tarball}" "$out"\n'
        )
        curl.chmod(0o755)
        uname = bindir / "uname"
        uname.write_text(f"#!/bin/sh\necho Linux {arch}\n")
        uname.chmod(0o755)
        self.env["PATH"] = f"{bindir}:{os.environ['PATH']}"
        self.pinned = self.repo / "build/tools/gitleaks-9.8.7"
        self.curl_calls = self.repo.parent / "curl-calls"

    def test_pre_push_downloads_the_pinned_gitleaks_once(self):
        self.github_remote()
        self.stub_publish(0, gitleaks=False)
        self.stub_pinned_download()
        self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main")
        calls = self.curl_calls.read_text().splitlines()
        assert len(calls) == 1
        assert "gitleaks/releases/download/v9.8.7/gitleaks_9.8.7_linux_x64.tar.gz" in calls[0]
        assert (self.pinned / "gitleaks").exists()
        assert (self.repo / "sync-gitleaks").read_text() == str(self.pinned / "gitleaks")
        assert not list(self.pinned.glob("download.*"))
        # the second push uses the cached binary
        self.run_cmd("git", "commit", "-q", "--allow-empty", "-m", "another")
        self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main")
        assert len(self.curl_calls.read_text().splitlines()) == 1

    def test_pre_push_refuses_a_download_that_fails_the_checksum(self):
        self.github_remote()
        self.stub_publish(0, gitleaks=False)
        self.stub_pinned_download(sum_matches=False)
        result = self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main", ok=False)
        assert result.returncode != 0
        assert "checksum" in result.stderr
        assert not (self.pinned / "gitleaks").exists()
        assert not list(self.pinned.glob("download.*"))
        assert not (self.repo / "sync-calls").exists()

    def test_pre_push_uses_the_gitleaks_on_path_off_linux_x86_64(self):
        self.github_remote()
        self.stub_publish(0, gitleaks=False)
        self.stub_pinned_download(arch="aarch64")
        result = self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main", ok=False)
        assert "install gitleaks" in result.stderr
        assert not self.curl_calls.exists()
        self.stub_publish(0)  # a gitleaks on PATH now
        self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main")
        assert not self.curl_calls.exists()
        assert not self.pinned.exists()

    def test_pre_push_does_nothing_without_the_publishing_machinery(self):
        self.github_remote()  # no scripts/publish here, as in the public repository
        self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/main")

    def test_pre_push_skips_a_main_deletion_and_other_branches(self):
        self.github_remote()
        self.run_cmd("git", "push", "-q", "--no-verify", "origin", "HEAD:refs/heads/main")
        self.stub_publish(1)
        self.run_cmd("git", "push", "-q", "origin", "HEAD:refs/heads/topic")
        self.run_cmd("git", "push", "-q", "origin", "--delete", "topic")
        assert not (self.repo / "sync-calls").exists()

    def test_pre_push_skips_other_hosts_and_branches(self):
        sync = self.repo.parent / "host-sync.git"  # a source sync to one of the project's hosts
        self.run_cmd("git", "init", "-q", "--bare", str(sync))
        self.run_cmd("git", "push", "-q", str(sync), "HEAD:refs/heads/main")
        github = self.repo.parent / "github.com" / "other.git"
        github.parent.mkdir()
        self.run_cmd("git", "init", "-q", "--bare", str(github))
        self.run_cmd("git", "push", "-q", str(github), "HEAD:refs/heads/topic")

    def test_partial_staging_restores_unstaged_edits(self):
        source = self.repo / "sample.py"
        padding = "\n" + "\n".join(f"# padding {n}" for n in range(20)) + "\n"
        source.write_text("x = 1\n" + padding + "y = 1\n")
        self.run_cmd("git", "add", "sample.py")
        self.run_cmd("git", "commit", "-qm", "base")
        staged = "x=2\n" + padding + "y = 1\n"
        source.write_text(staged)
        self.run_cmd("git", "add", "sample.py")
        source.write_text("x=2\n" + padding + "y = 3  # unstaged\n")
        result = self.run_cmd("git", "commit", "-qm", "partial", ok=False)
        assert result.returncode != 0
        assert self.run_cmd("git", "show", ":sample.py").stdout == staged
        assert source.read_text() == "x = 2\n" + padding + "y = 3  # unstaged\n"

    def test_partial_staging_conflict_rolls_back_formatter(self):
        source = self.repo / "sample.py"
        source.write_text("x = 1\n")
        self.run_cmd("git", "add", "sample.py")
        self.run_cmd("git", "commit", "-qm", "base")
        source.write_text("x=2\n")
        self.run_cmd("git", "add", "sample.py")
        source.write_text("x=3 # unstaged\n")
        result = self.run_cmd("git", "commit", "-qm", "conflict", ok=False)
        assert result.returncode != 0
        assert "Rolling back fixes" in result.stdout + result.stderr
        assert source.read_text() == "x=3 # unstaged\n"
        assert self.run_cmd("git", "show", ":sample.py").stdout == "x=2\n"

    def test_import_rules_fixed_at_commit_and_failed_by_check(self):
        source = self.repo / "sample.py"
        messy = "import sys\nimport os\n\nprint(os.name)\n"
        source.write_text(messy)
        self.run_cmd("git", "add", "sample.py")
        result = self.run_cmd("scripts/format", "check", ok=False)
        assert result.returncode != 0
        assert source.read_text() == messy
        result = self.run_cmd("git", "commit", "-qm", "unsorted", ok=False)
        assert result.returncode != 0
        assert source.read_text() == "import os\n\nprint(os.name)\n"
        self.run_cmd("git", "add", "sample.py")
        self.run_cmd("git", "commit", "-qm", "sorted")
        kept = "import sys  # noqa: F401  side effect\n"
        source.write_text(kept)
        self.run_cmd("scripts/format", "check")

    def test_scope_and_nonmutating_check(self):
        files = {
            "sample.h": "int f(void){return 1;}\n",
            "runner": "#!/usr/bin/env python3\nx=1\n",
            "nonexec-runner": "#!/usr/bin/python\nx=1\n",
            "vendor/sample.py": "x=1\n",
            "build/sample.py": "x=1\n",
            "scratch/sample.c": "int f(void){return 1;}\n",
            "host/ui/beanjar_ui/viewer/_core_abi.py": "x=1\n",
        }
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        (self.repo / "runner").chmod(0o755)
        self.run_cmd("git", "add", "-f", *files)
        result = self.run_cmd("scripts/format", "check", ok=False)
        assert result.returncode != 0
        for name, content in files.items():
            assert (self.repo / name).read_text() == content
        result = self.run_cmd("scripts/format", "all", ok=False)
        assert result.returncode != 0
        assert (self.repo / "runner").read_text() == "#!/usr/bin/env python3\nx = 1\n"
        assert "int f(void)\n{" in (self.repo / "sample.h").read_text()
        assert (self.repo / "nonexec-runner").read_text() == "#!/usr/bin/python\nx = 1\n"
        for name in list(files)[3:]:
            assert (self.repo / name).read_text() == files[name]
        self.run_cmd("scripts/format", "check")

    @pytest.mark.skipif(
        not (ROOT / "scripts/publish/sync.py").exists(), reason="no publishing machinery here"
    )
    def test_commit_subject_checked_with_the_publishing_machinery(self):
        ref = "#" + "12"  # spelt so that the published tree has no issue reference
        # without scripts/publish (the public repository) any subject goes, as above
        self.run_cmd("git", "commit", "-q", "--allow-empty", "-m", "fix " + ref)
        sync = self.repo / "scripts/publish/sync.py"
        sync.parent.mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/publish/sync.py", sync)
        leaks = self.repo / ".github/publish/leaks.txt"
        leaks.parent.mkdir(parents=True)
        leaks.write_text("fixture-host\n")
        calls = self.repo / ".git/commit-msg-calls"
        before = calls.read_text()
        for subject in ("fix " + ref, "ui: fixture-host only", "x" * 101, "notes from Claude"):
            result = self.run_cmd("git", "commit", "-q", "--allow-empty", "-m", subject, ok=False)
            assert result.returncode != 0, subject
            assert "commit subject: " in result.stdout + result.stderr, subject
        # the body and trailers are not checked
        self.run_cmd(
            "git", "commit", "-q", "--allow-empty", "-m", "ui: a subject that reads well",
            "-m", f"Refs {ref} on fixture-host.\n\nCo-Authored-By: Claude <x@example.invalid>",
        )  # fmt: skip
        assert calls.read_text().count("called") == before.count("called") + 5

    def test_reinstall_wraps_an_inherited_commit_msg_link(self):
        # an install from before commit-msg was wrapped linked the inherited hook as commit-msg
        dispatch = self.repo / ".git/format-hooks"
        for name in ("commit-msg", "commit-msg.inherited"):
            (dispatch / name).unlink()
        (dispatch / "commit-msg").symlink_to(self.commit_msg)
        self.run_cmd("python3", "scripts/format-hooks/install-hooks.py")
        assert self.commit_msg.read_bytes() == self.original_hook
        assert (dispatch / "commit-msg.inherited").resolve() == self.commit_msg.resolve()
        assert not (dispatch / "commit-msg").is_symlink()
        self.run_cmd("git", "commit", "-q", "--allow-empty", "-m", "again")
        assert (self.repo / ".git/commit-msg-calls").read_text() == "called\ncalled\n"
