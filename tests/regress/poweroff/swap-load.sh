#!/bin/bash
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Power-off and restart of a guest under swap load: does the kernel's device shutdown (virtio
# bus reset) race the disks while pages are swapped in? Each cycle boots the VM until the power stack is up,
# starts tests/regress/poweroff/swapload.c in the initramfs's namespace (the namespace that
# outlives webOS and is the only one running when webos-start ends the machine) sized to fill
# the free RAM and most of the swap, then ends the machine the way a user does:
#   poweroff  beanjar stop NAME --no-fallback (the power-off signal; webOS powers the set off,
#             webos-start syncs, remounts read-only and sysrq o)
#   restart   tvpower's reboot (webOS asks for a restart; webos-start syncs, remounts, sysrq b)
# and scans the console and QEMU output since the request for swap read errors, I/O errors,
# panics and OOM kills, timing the end. A restart cycle's next boot is the next cycle's boot.
#   tests/regress/poweroff/swap-load.sh NAME [CYCLES [poweroff|restart]]
# NAME: a scratch VM of a firmware whose webOS takes the power-off signal (beanjar create ...
# --tag scratch; guest_kernel=x86-64 on the PC). Results: $OUT/results.tsv and one directory of
# logs per cycle (OUT defaults to scratch/k397/NAME-MODE). Exit status 1 if any cycle failed.
set -u
cd "$(dirname "$0")/../../.."
name=$1 cycles=${2:-10} mode=${3:-poweroff}
out=${OUT:-scratch/k397/$name-$mode}
vmdir=$(beanjar show "$name" | sed -n 's/^dir: //p')
logs=$vmdir/logs
errpat='Read-error on swap|I/O error|EXT4-fs.*(I/O error|rea[dding]+ )|Input/output error|Kernel panic|Oops|BUG:|blk_update_request|Buffer I/O error|Out of memory|oom-kill|Killed process|virtio.*(reset|broken)'
mkdir -p "$out"
cc=${CC:-gcc}
$cc -O2 -static -o "$out/swapload" tests/regress/poweroff/swapload.c || exit 1
con() { host/scripts/vm-launcher console --dir "$vmdir" "$1" "${2:-2}" 2>&1; }
now() { date +%s.%N; }
printf 'cycle\tmode\tresult\tseconds\terrors\tended_by\tswap_used_kib\tnote\n' > "$out/results.tsv"
fail=0

boot() {
	# a VM that has just restarted is still starting, not off: do not start it again
	if beanjar show "$name" | grep -q '^state: Off'; then
		beanjar start "$name" --reason "swap-load $mode test" >/dev/null 2>&1 || return 1
	fi
	# the power stack is up (what beanjar stop needs) and webOS's init finished; a scratch VM stays in
	# FirstUse, which has no boot-done
	timeout 900 sh -c "until tail -n 1 $vmdir/run/micom-status 2>/dev/null | grep -q ready=1 &&
		beanjar shell $name -- grep -q SIGNAL_init-boot-done /var/log/bootd.log 2>/dev/null; do sleep 3; done" &&
		sleep 20
}

for n in $(seq 1 "$cycles"); do
	cd=$out/cycle-$n; mkdir -p "$cd"
	boot || { printf '%s\t%s\tNOBOOT\t-\t-\t-\t-\t\n' "$n" "$mode" >> "$out/results.tsv"; fail=1; break; }
	host/scripts/vm-launcher put-out --dir "$vmdir" "$out/swapload" swapload >/dev/null
	con 'rm -f /run/swapload.out; cp /host/out/swapload /run/swapload && chmod +x /run/swapload && (setsid /run/swapload $(awk "/MemAvailable/{a=\$2}/SwapFree/{s=\$2}END{print int((a+s*0.85)/1024)}" /proc/meminfo) >/run/swapload.out 2>&1 &)' 3 >/dev/null
	i=0
	until con 'cat /run/swapload.out' 2 | grep -q 'MiB touched'; do
		i=$((i + 1)); [ $i -lt 60 ] || break; sleep 2
	done
	sleep 5
	used=$(con 'awk "/SwapTotal/{t=\$2}/SwapFree/{f=\$2}END{print \"SWAPUSED=\" t-f}" /proc/meminfo' 2 | tr -d '\r' | sed -n 's/^SWAPUSED=//p' | tail -1)
	sizes=$(wc -c < "$logs/console.log"; wc -c < "$logs/webos.log"; wc -c < "$logs/qemu.out")
	set -- $sizes; c0=$1 w0=$2 q0=$3
	boots0=$(grep -a -c 'Linux version' "$logs/webos.log" "$logs/console.log" | tr '\n' ' ')
	t0=$(now)
	note=
	case $mode in
	poweroff)
		beanjar stop "$name" --force --no-fallback >"$cd/stop.out" 2>&1 || note="stop failed"
		t1=$(now)
		;;
	restart)
		# webOS's own restart: reboot in its namespace; the reset starts the next boot, which
		# rotates the logs (this boot's become console.prev.log and webos.prev.log)
		touch "$cd/requested"
		timeout 30 beanjar shell "$name" -- reboot >"$cd/reboot.out" 2>&1
		i=0
		until [ "$logs/console.prev.log" -nt "$cd/requested" ] || [ $i -ge 400 ]; do
			sleep 0.5; i=$((i + 1))
		done
		t1=$(now)
		[ $i -lt 400 ] || note="no restart in 200 s"
		;;
	esac
	sleep 3
	cl=$logs/console.log wl=$logs/webos.log
	[ "$mode" != restart ] || { cl=$logs/console.prev.log; wl=$logs/webos.prev.log; }
	tail -c +$((c0 + 1)) "$cl" > "$cd/console.log"
	tail -c +$((w0 + 1)) "$wl" > "$cd/webos.log"
	tail -c +$((q0 + 1)) "$logs/qemu.out" > "$cd/qemu.out"
	errs=$(cat "$cd/console.log" "$cd/webos.log" "$cd/qemu.out" | tr -d '\r' | grep -a -E -c "$errpat")
	cat "$cd"/console.log "$cd"/webos.log | tr -d '\r' | grep -a -E "$errpat" | head -5 > "$cd/errors.txt"
	# how the machine ended: sysrq o (the kernel's power-off) or b (a reset, which the host
	# takes for a power-off when the guest announced it)
	end=none
	grep -a -q 'sysrq: Power Off' "$cd/console.log" "$cd/webos.log" && end=sysrq-o
	grep -a -q 'sysrq: Resetting' "$cd/console.log" "$cd/webos.log" && end=sysrq-b
	if [ "$mode" = poweroff ] && ! beanjar show "$name" | grep -q '^state: Off'; then
		sleep 5  # the unit ends a moment after QEMU
		beanjar show "$name" | grep -q '^state: Off' || note="$note VM not off after the power-off"
	fi
	secs=$(echo "$t1 - $t0" | bc)
	res=OK
	[ "$errs" -eq 0 ] || res=ERRORS
	[ "$end" != none ] || { res=ERRORS; note="$note no sysrq end seen"; }
	[ -z "$note" ] || [ "$res" != OK ] || res=ERRORS
	[ "$res" = OK ] || fail=1
	printf '%s\t%s\t%s\t%.1f\t%s\t%s\t%s\t%s\n' "$n" "$mode" "$res" "$secs" "$errs" "$end" "${used:--}" "$note" | tee -a "$out/results.tsv"
	if [ "$mode" = poweroff ]; then
		# the unit ends by itself; make sure it is down before the next boot
		beanjar show "$name" | grep -q '^state: Off' || beanjar stop "$name" --force --unplug >/dev/null 2>&1
	fi
done
[ "$mode" = poweroff ] || beanjar stop "$name" --force --unplug >/dev/null 2>&1
echo "results: $out/results.tsv"
exit $fail
