# NetCast-line boot check

`scripts/regress` checks webOS (bootd, Luna, tvservice); the NetCast-line targets have none of
that, so they get their own check: their stock GUI must come up. `run.py` boots one VM of a NetCast 4.5
(`lm14-netcast45`) or SimpleSmart (`m2-simplesmart`) firmware through the beanjar CLI, headless,
and passes only when the stock dashboard is drawn and follows the remote:

```sh
tests/regress/netcast/run.py --firmware /srv/epk/LM14_ATSC_US_URSA9_..._V04.11.18_usb_V2_SECURED.epk
tests/regress/netcast/run.py --firmware <SimpleSmart .epk> --timeout 3600
```

`--firmware` takes what `beanjar create --firmware` does (a `.epk`, extracted paks or a collection
name). It needs the target's guest build published (`build/components/release/<release>`; NetCast
4.5's is set up with `meson/cross/lgtv-sdk.ini`, `scripts/build.sh guest` does this for the
configured firmware's target) and Pillow. The steps, each PASS or FAIL with its time from the
start, are in `run.py`'s docstring; the results are `build/regress/netcast/<name>/result.json`, the
screenshots beside it, and the guest's `webos.log`.

The locale step exists because the pixels cannot tell: a NetCast 4.5 EEPROM with another group's
byte drew an EU build's UI in Swedish, with a stray glyph in its labels, on group KR; the country
group the browser reports can.

The judge (`judge()`) reduces a screenshot to 320x180 (nearest neighbour) and counts its non-black
pixels (luma 16 and above) and its distinct colours, against what each host is expected to show
(`EXPECT`, with the measurements behind it in `run.py`;
`tests/unit/regress/test_netcast_check.py` checks the judge). The timings and the expected
screens are in [NetCast platforms](../../../docs/research/netcast-platforms.md).

Run it on both KVM and TCG. The two hosts' GPUs differ, and a presenter regression that left the PC
black and the Pi working was caught only by the TCG run: there the check fails at home with a black
screen (non-black 0).

Everything up to nav has `--timeout` seconds (2400). The VM is stopped and deleted at the end
(`--keep` keeps it, stopped). Like every VM test, it runs alone on its host.
