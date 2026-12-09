---
name: beanjar
description: Drive the beanjar CLI to run webOS TV firmware in QEMU VMs — create, start, stop, inspect and screenshot VMs, change their config, reach VMs on other hosts, and run ares-TOOL against them. Use whenever a task involves beanjar, a webOS VM/emulator, booting a firmware/target, or ares-* on a VM. Covers the command shape and conventions; always confirm exact options with --help.
---

# beanjar

`beanjar` runs webOS TV firmware in QEMU VMs. Its options change often, so this skill holds only
what `--help` does not say: read `beanjar --help` and `beanjar VERB --help` for the commands, the
command shape, `--json` and the exit status, and `beanjar config set --help` for a VM's settings.
The command-line rules are in `AGENTS.md`.

## Conventions

- `--json` is the stable interface: use it in scripts and tests; human output may change.
- Create scratch VMs with `--tag scratch`; give every `start` a `--reason` (what and why).
- A shell on a running VM is the easiest way in, and preferable to ares for quick checks:
  `beanjar shell NAME -- <command>`.
- Reach a VM with `beanjar ares-TOOL -d NAME` (for example `beanjar ares-install -d NAME app.ipk`),
  never raw ssh or scp. `ares-TOOL` keeps the webOS SDK's own names and options; its ARGS follow
  the tool after `--`.
- `beanjar target list` and `beanjar target show CHIP-RELEASE` give the firmware targets and the
  state of each capability on each.
- One workload per device or VM at a time: serialize installs, launches and measurements; never
  run two against the same target.
- Address a VM on another host as `HOST/NAME` rather than connecting to that host yourself. A
  `warning: host H runs beanjar ...` (with `--json`, a `drift` field) means that host runs another
  commit's code than yours: a failure there may be that, and the warning names the fix.
  `beanjar host show HOST` shows a host's beanjar and guest versions.
- `beanjar host status show HOST` (or `--all`: every host) says who is using a host and since
  when: its reason, and each running VM's reason with the time set; `host status set HOST
  reason=TEXT` / `unset HOST reason` change it (`HOST` is `local` or a registered host).
