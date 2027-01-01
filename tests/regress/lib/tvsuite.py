# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The TV feature suite of scripts/regress --tv (docs/dev/guides/build.md, "TV feature suite"): the checks, and
their judging on the host from the facts tests/regress/tv.sh gathers in the guest.

Five steps (draw in graphics only), each a list of checks; every check is PASS or FAIL, or SKIP where the target's row of the
expected table, tests/regress/tv-expect/<target>.toml (made by tests/regress/tv-expect-gen.py from
the firmware; load_expect), says the API, method or key is absent from that firmware and cites the file that shows
it. There is no WARN. A capability's checks (CAPABILITY_KEYS of the target's file: the lanes below,
histogram, gles and the media APIs) follow its state: works runs and a FAIL is a regression;
unsupported SKIPs citing its evidence; unknown and unimplemented run as a gap, their FAIL a GAP,
which never fails the run (verdict: FAIL, then GAP, then PASS), or for a presentation lane without
--try-gaps are not run at all (a GAP item). Each gap is listed in the run's Gaps (gap_entry).

  luna-info  the public Luna APIs LG documents for apps (CATALOGUE: TV Device Information, Settings
             Service, Connection Manager, Device Unique ID, System Service, Application Manager,
             Magic Remote, Camera, BLE GATT), each method and documented key called on its own and
             its answer's documented fields checked, the values against the board and firmware the
             target runs (VALUE checks: model name, firmware version, SDK version, board type, region);
             tvservice's own identity keys; nyx-cmd OSInfo and DeviceInfo, every key
  network    eth0's DHCP lease (10.0.2.15, router .2, DNS .254) and the connection manager's word on
             it, DNS through the guest's resolver against the VM host's own answer, an HTTP fetch
             from a server in the VM's own network namespace (tests/regress/http-token.py at
             10.0.2.254, the guest's request seen from 10.0.2.15), and the
             connection manager's online state against what the VM host itself reaches of the
             firmware's online check (connman's Ipv4StatusUrl)
  apps       each stock app of the target's table (APP_ROLES) launched, in front, the remote's keys,
             still in front in the same process, its screenshot not black, closed (judge_app); our
             test web app (tvapp) installed with dev/install, the same (never removed: the run's state goes)
  tee        where the firmware has a TEE client (the expected table's tee: an ELF naming /dev/tee; SKIP
             with that evidence elsewhere): /dev/tee0, and through the firmware's own libteec
             (tests/regress/tee/tee-probe in webOS) a session of rtk.ko's secure-store TA and of each TA the
             firmware ships (ITEM_NOT_FOUND by design), each secure-store command its clients use
             with its round trip, the answers checked against tests/regress/lib/teeref.py from the VM's
             own identity/tee-huk (only generated keys), and no crash report of a TEE client from
             the boot on (judge_tee)
  draw       the test app's pattern (tvapp/pattern.js) with canvas 2D and WebGL, on the screenshot
             where the pattern puts it (image_facts on the VM host, judge_draw here)
  histogram  graphics: libvtcapture's histogram calls (1.0.0-56 on) through the firmware's own
             library, preloaded into its vtCaptureTestSuite (tests/regress/histogram/hist-probe.so), on
             the test app's histogram picture: every preset's blocks, totals and bins against a real
             set's region map (vthist.py, judge_histogram), by the histogram state (histogram_plan):
             SKIP only where it is unsupported; a gap not run where the expected table's histogram
             row says the firmware has no working calls (none, or -54's stub init); headless not run
             (the composed picture needs a front end)
  capture-screen
             graphics: the release's screenshot API (screen_api: tvservice's tv.capture SCREEN, or
             captureservice's BLENDED) asked as root for the composed screen at CAPTURE_SIZE while
             the test app shows its canvas pattern; the file against the pattern
             (judge_capture_screen), by the capture.screen state (capture_plan)
  capture-vt graphics: one frame of the same screen through libvtcapture's own calls
             (tests/regress/capture/vt-probe.so preloaded into vtCaptureTestSuite), made RGB on the
             VM host (vt_image) and judged against the pattern (judge_capture_vt), by capture.vt
  gles      graphics: the OpenGL ES version an app gets (the gl layer's tests/gl/gles-version):
             the launch log names the host's GL renderer, no context above the TV's own version
             (the gl layer's gles-version), and the level min(the TV's, the host's) where
             tests/regress/gles-hosts.toml has a measured level for the host's renderer, else SKIP
             with what was measured; with the extensions Mesa's ES 3.2 rule wants that are missing
             (judge_gles). The gles state's works names the version (gles.claim); unknown and
             unimplemented run as a gap
  audio      tones through the firmware's sound path, recorded by QEMU (judge_audio)
  web        graphics: the test app plays, in one launch, each of WEB_CASES of the run's
             codecs (WEB_DEFAULT: H.264 and MP3; --codecs; clips made at test time,
             tests/regress/video/make-clips.sh --web, a QR code in every picture and DTMF in the
             sound) with <video> and with its Media Source player, MP3 with <audio>, while a viewer on the VM host
             decodes what the guest's sinks send (media_facts there, judge_web here): the clip's
             codes on screen in the captures, advancing to its end, its track heard every second; SKIP where the expected table's web row has no evidence that the
             firmware's stack takes the codec on that path, or (run) where its "plays" says the
             firmware's own engine cannot play the case and the page fails as it says (any other
             outcome a FAIL); headless SKIP (no web engine)
  smp        graphics: the SMP check app (tests/regress/smp: a StarfishMediaAPIs client as ss4s's player,
             a developer-mode native app) feeds an 8 s H.264 clip at 30 fps; its FRAMEREADY
             callbacks (the shown frame's PTS) must come while it plays, advance and reach the
             clip's end, and the clip's QR codes must be on screen, advancing (judge_smp); on webOS 3+ the same
             run pauses at 3 s, seeks back while paused and plays on, and the PAUSED callback and the
             seek's picture on screen while paused are judged too (judge_smp_pause); SKIP where the expected
             table's smp row says the firmware's libplayerAPIs.so.1 exports none of the names of
             one of the app's lookups, or it has no such library; headless SKIP (no viewer of the step's own)
  ndl        graphics: the direct media check app (tests/regress/ndl: a native app as moonlight-tv's
             player) plays a 10 s H.264 clip with its sound as PCM through the newest direct media
             API the firmware has (NDL_APIS: NDL DirectMedia v2 or v1, NDL Esplayer, LGNC), and
             through LGNC too where it has that as well (ndl_plan); on a stockaudio VM (dout_plan)
            5.1 Opus too, its digital output judged (judge_ndl_dout); the clip's QR codes must be on
             screen, advancing to its end, and its DTMF heard (judge_ndl; an Esplayer run failing with
             LG's MessageLooper startup race's signature, ndl_looper_race, is retried once); SKIP where the expected
             table's ndl row finds none of the APIs' libraries with what the app looks up; headless SKIP
  tuner, soundbar, mic
             the presentation lanes (lane_plan): tuner.<the board's standard>, soundbar.cec and
             soundbar.earc (each bus its own), mic. works runs; unknown and unimplemented are gaps,
             not run (GAP, "--try-gaps runs it"), with --try-gaps run as gaps (an unimplemented
             one presented through the VM's TRY_CAPABILITIES); unsupported or not wired SKIP. tuner:
             the lineup's channels mapped (tests/regress/tuner/map-channels.py), then run-tune.py
             (the scan, run-scan.py, where the firmware has not its calls), run-watch.py
             (graphics), run-tracks.py (ATSC), run-bml.py (graphics, ARIB); soundbar: run-soundbar.py
             for each bus that runs ("cec", "earc"); mic: run-hey-lg.py. Each is a hand-run check, run
             on the VM host against the instance's VM (check_command), PASS when its last line is PASS
"""

import json
import math
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REGRESS = os.path.dirname(HERE)  # tests/regress: the suite's data, the app, the guest scripts
TOP = os.path.dirname(os.path.dirname(REGRESS))
EXPECT_DIR = os.path.join(REGRESS, "tv-expect")  # the expected table: a <target>.toml each
STEPS = (
    "luna-info",
    "network",
    "apps",
    "tee",
    "draw",
    "histogram",
    "capture-screen",
    "capture-vt",
    "gles",
    "audio",
    "web",
    "smp",
    "ndl",
    "tuner",
    "soundbar",
    "mic",
    "soak",
)
SOAK_HEADLESS = "the soak needs the front ends' picture: a graphics run"
SOAK_NO_CASE = "the soak loops the web step's H.264 file case, which this target does not have"
# The guest's network, link=nat's namespace (host/core/beanjar/network/netns.py, which a unit test holds these
# to): the lease (GUEST), slirp4netns's router (ROUTER), the name server DHCP hands out (NET_DNS:
# lg_mock.py at the TAP's own address, MOCK_DNS, with LG's services mocked, the default), and the
# suite's test server (TEST_SERVER: tests/regress/http-token.py in the VM's own namespace at the
# TAP's address, DHCP_SERVER, the way the guest reaches the mock; never the host's loopback)
NET_GUEST, NET_ROUTER, NET_DNS = "10.0.2.15", "10.0.2.2", "10.0.2.254"
TEST_SERVER = "10.0.2.254"
DNS_NAME = "example.com"
# what the VM host itself resolves and fetches: the reference for the guest's DNS and online state
HOST_PROBE = (
    "echo \"dns=$(getent ahostsv4 {name} | awk '{{print $1}}' | sort -u | tr '\\n' ' ')\"; "
    "echo \"online_dns=$(getent ahostsv4 {host} | awk '{{print $1}}' | sort -u | tr '\\n' ' ')\"; "
    'echo "online_http=$(python3 tests/regress/http-status.py {url} 10 2>&1)"'
)
BROADCASTS = ("dvb", "atsc", "arib")
REGION_GROUPS = {"atsc": {"US", "KR", "CA", "MX"}, "arib": {"JP", "JA"}}
REGION_COUNTRIES = {"atsc": {"USA", "CAN", "MEX", "KOR"}, "arib": {"JPN"}}

# LG's webOS TV developer site (webostv.developer.lge.com, "API reference", the Introduction's
# compatibility matrix, webOS TV device row): each API's support on webOS TV 1.x to 6.x (Y yes,
# P partially, N no, D deprecated)
REFERENCE = {
    "TV Device Information": "PYYYYY",
    "Settings Service": "YYYYYY",
    "Connection Manager": "YYYYYY",
    "Application Manager": "YYYYYY",
    "Device Unique ID": "NNYYYY",
    "Magic Remote": "PPPPPP",
    "System Service": "YYYYYY",
    "BLE GATT": "NNNNNN",
    "Camera": "YYYDDD",
}
# method-level notes of the same pages
REFERENCE_NOTES = {
    "sam.getAppLoadStatus": "available on webOS TV 4.0 or higher",
    "mrcu.getAPIVersion": "sensor2 and getAPIVersion: webOS TV 24 or higher",
    "mrcu.getSensorState": "sensor2 and getAPIVersion: webOS TV 24 or higher",
    "blegatt.getState": "webOS TV 24 or higher",
    "sm.getIDs": "webOS TV 3.0 or later",
}

SERVICES = {
    "tvsp": "com.webos.service.tv.systemproperty",
    "settings": "com.webos.settingsservice",
    "connman.palm": "com.palm.connectionmanager",
    "connman.webos": "com.webos.service.connectionmanager",
    "sm": "com.webos.service.sm",
    "systemservice": "com.palm.systemservice",
    "sam": "com.webos.applicationManager",
    "mrcu": "com.webos.service.mrcu",
    "camera": "com.webos.service.camera",
    "blegatt": "com.webos.service.blegatt",
}
SYSINFO_KEYS = ("boardType", "firmwareVersion", "modelName", "sdkVersion", "UHD", "_3d")
TVSP_KEYS = (
    "otaId",
    "hardwareVersion",
    "serialNumber",
    "tvSystemName",
    "contiLangCountry",
    "platformName",
)
OPTION_KEYS = ("country", "smartServiceCountryCode2", "audioGuidance")
CAPTION_KEYS = (
    "captionEnable",
    "captionAnalog",
    "captionDigital",
    "captionStyle",
    "captionSize",
    "captionFont",
    "captionTextColor",
    "captionTextOpacity",
    "captionBgColor",
    "captionBgOpacity",
    "captionEdgeType",
    "captionEdgeColor",
    "captionWindowColor",
    "captionWindowOpacity",
)
LOCALES = ("UI", "TV", "FMT", "NLP", "STT", "AUD", "AUD2")
# nyx's query types (nyx-lib's nyx_device_info_common.h, NYX_DEVICE_INFO_*, in order): the index a
# module's device_info_query switches on
NYX_DEVICE_INFO = (
    "batt_ch",
    "batt_rsp",
    "board_type",
    "bt_addr",
    "device_name",
    "hardware_revision",
    "installer",
    "keyboard_type",
    "last_reset_type",
    "modem_present",
    "nduid",
    "product_id",
    "radio_type",
    "ram_size",
    "serial_number",
    "storage_free",
    "storage_size",
    "wifi_addr",
    "hardware_id",
    "manufacture_date",
    "msn",
    "uptime",
    "wired_addr",
)
NYX_OS_INFO = (
    "core_os_kernel_config",
    "core_os_kernel_version",
    "core_os_name",
    "core_os_release",
    "core_os_release_codename",
    "encryption_key_type",
    "webos_api_version",
    "webos_build_datetime",
    "webos_build_id",
    "webos_imagename",
    "webos_manufacturing_version",
    "webos_name",
    "webos_prerelease",
    "webos_release",
    "webos_release_codename",
    "webos_release_platformcode",
)


# Bluetooth is absent by design (no adapter; out of scope), and so is Wi-Fi where the VM has no
# radio: these checks expect the guest to report them not available, and fail if they ever answer
# a value. The guest has a Wi-Fi radio (mac80211_hwsim) where the release has one and the userland
# is not qemu-user (context()'s "wifi"); there nyx's wifi_addr is expected to answer a MAC.
DESIGN_ABSENT = {"nyx.DeviceInfo.wifi_addr": "Wi-Fi", "nyx.DeviceInfo.bt_addr": "Bluetooth"}
DESIGN_REASON = "absent by design: no Bluetooth hardware (out of scope)"
DESIGN_REASON_WIFI = (
    "absent by design: no Wi-Fi radio in this mode (qemu-user, or a release without one)"
)
WIFI_ADDR = "nyx.DeviceInfo.wifi_addr"
MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$", re.I)


def design_absent(cid, ctx):
    """Whether check cid is expected not available in this run: Bluetooth always, nyx's wifi_addr
    only where the VM has no radio (ctx["wifi"])."""
    return cid in DESIGN_ABSENT and not (cid == WIFI_ADDR and ctx.get("wifi"))


# nyx queries whose value is many lines (the kernel's config)
MULTILINE = ("core_os_kernel_config",)

# the init text libkadaptor.so (MStar's KADP: its TEE client and MSOS/utopia linked in statically, or
# the CA session library) and the HAL_CRYPTO path (MediaTek's libhal_crypto and the SeStore code of
# libmtal) print on stdout in every process that loads them, nyx-cmd's before or after its value, by
# their stock code (tv-expect-gen's kadp_init rows): per kind, the libraries (a file name regex) with
# the strings that say they have it (bytes) and the patterns of the lines, each one line of the
# joined text with its colour codes removed
KADP_COLOUR = re.compile(r"\x1b?\[[0-9;]*m|\x01")
KADP_INIT = {
    "mstar": (
        ((r"libkadaptor\.so[.0-9]*", (b"libTEEClient.so ", b"[MSOS_PRINT]")),),
        tuple(
            re.compile(x)
            for x in (
                r"lib\w+\.so Label: ?[^\x1b]*?(?=\x1b\[|$)",
                r"get mmap:/tee/mmap\.ini\s+SHMPhyAddr =\w+\s+SHMPhyBufLen =\w+\s+IsSHMBufMIU0 =\d+",
                r"\[MSOS_PRINT\]\[\d+\]\s+(?:~!~mappd sharemem\s+@|pthread_mutex_init|CHIP_InitISR"
                r"|\[MsOS_Init\] already inited!)",
                r"\[utopia info\] (?:utopia init|register module: MODULE_\w+)",
                r"Function = \w+, Line = \d+, (?:PWS Register finished|SEM_Init is opened"
                r"|SEM Register finished)",
                r"\[SEM USER DEBUG\]\[\d+\]\s+_s32SEMMutex\[\d+\] = \d+",
                r"Memory attached at \d+",
                r"\[SECURE\]\[ERROR\]\[MAdp_Secure_Init\]MstarCustomerTEEInit Fail",
                r"\[CRYPTO\]\[ERROR\]\[HAL_CRYPTO_ReadMskToSecureStore\]"
                r"MAdp_Secure_GetSecureDataEMMC fail",
            )
        ),
    ),
    "ca": (
        ((r"libkadaptor\.so[.0-9]*", (b"[CA]session does exist",)),),
        (re.compile(r"\[CA\]session does exist"),),
    ),
    "mediatek": (
        (
            (
                r"libhal_crypto\.so[.0-9]*",
                (b"Debug: inside HAL_CRYPTO_ReadSecureData.", b"[HAL_Crypto][SE_CHECK]"),
            ),
            (
                r"libmtal\.so[.0-9]*",
                (
                    b"[SESTORE] Debug: read sestore partition.",
                    b"[SESTORE] Debug: wrong magic string in %s",
                    b"[SESTORE] Debug: in MTTZ_SESTORE_ReadSecureData, SeStore init fail.",
                ),
            ),
        ),
        tuple(
            re.compile(x)
            for x in (
                r"\[>{7} HAL_CRYPTO_\w+\(\), Line : \d+\]\s+(?:Debug: (?:inside|finish) "
                r"HAL_CRYPTO_ReadSecureData\.|\[HAL_Crypto\]\[SE_CHECK\] src/crypto/hal_crypto\.c\(\d+\))",
                r"\[SESTORE\] Debug: (?:read (?:sestore partition(?: \(backup_area\))?|sedata partition)\."
                r"|wrong magic string in /dev/\w+"
                r"|fail to read sedata partition, please check sedata partition\."
                r"|in MTTZ_SESTORE_ReadSecureData, SeStore init fail\.)",
            )
        ),
    ),
}


def kadp_init_rest(text, kinds):
    """(text without the init lines of the kinds, how many lines were removed)."""
    n = 0
    for colour in (False, True):
        if colour:
            text = KADP_COLOUR.sub(" ", text)
        for kind in kinds:
            for pat in KADP_INIT[kind][1]:
                # a pattern naming the colour code that ends its text runs before they are removed
                if ("\\x1b" in pat.pattern) != colour:
                    text, k = pat.subn(" ", text)
                    n += k
    return text, n


def catalogue():
    """{check id: dict(api, service, method, key, category)} of luna-info's Luna checks, in order;
    tv.sh calls each one with the fact name of its id. key: the documented key the call asks for
    (getSystemInfo's, a settings category's); category: the settings category ("" for none)."""
    c = {}
    for k in SYSINFO_KEYS:
        c[f"sysinfo.{k}"] = dict(
            api="TV Device Information", service="tvsp", method="getSystemInfo", key=k
        )
    for k in TVSP_KEYS:
        c[f"tvsp.getSystemInfo.{k}"] = dict(api=None, service="tvsp", method="getSystemInfo", key=k)
    c["tvsp.getCurrentCountryGroup"] = dict(
        api=None, service="tvsp", method="getCurrentCountryGroup"
    )
    for k in OPTION_KEYS:
        c[f"settings.option.{k}"] = dict(
            api="Settings Service",
            service="settings",
            method="getSystemSettings",
            key=k,
            category="option",
        )
    for k in CAPTION_KEYS:
        c[f"settings.caption.{k}"] = dict(
            api="Settings Service",
            service="settings",
            method="getSystemSettings",
            key=k,
            category="caption",
        )
    c["settings.localeInfo"] = dict(
        api="Settings Service",
        service="settings",
        method="getSystemSettings",
        key="localeInfo",
        category="",
    )
    c["connman.palm"] = dict(api="Connection Manager", service="connman.palm", method="getStatus")
    c["connman.webos"] = dict(api="Connection Manager", service="connman.webos", method="getStatus")
    c["sm.getIDs"] = dict(api="Device Unique ID", service="sm", method="deviceid/getIDs")
    c["systime"] = dict(api="System Service", service="systemservice", method="time/getSystemTime")
    c["sam.getAppLoadStatus"] = dict(
        api="Application Manager", service="sam", method="getAppLoadStatus"
    )
    c["mrcu.getAPIVersion"] = dict(api="Magic Remote", service="mrcu", method="getAPIVersion")
    c["mrcu.getSensorState"] = dict(
        api="Magic Remote", service="mrcu", method="sensor2/getSensorState"
    )
    c["camera.getList"] = dict(api="Camera", service="camera", method="getList")
    c["blegatt.getState"] = dict(api="BLE GATT", service="blegatt", method="getState")
    return c


def webos_major(release):
    """webOS's major version from etc/starfish-release's version (1.4.0-2341 -> 1; webOS TV 22's
    mullet is 7)."""
    return int(release.split(".")[0])


def reference(api, major):
    """The developer site's word on api for webOS TV <major>.x, or None (not a public API, or a
    release past the matrix's 1.x to 6.x columns: from webOS 22 on (release 7), the rows cite the firmware
    alone)."""
    if api is None or not 1 <= major <= len(REFERENCE[api]):
        return None
    word = {"Y": "Yes", "P": "Partially", "N": "No", "D": "Deprecated"}[REFERENCE[api][major - 1]]
    return f"LG API reference: {api} on webOS TV {major}.x: {word}"


# --- the facts ---


def parse(text, name_re=r"[A-Za-z0-9_.]+"):
    """{name: value} of tv.sh's "name=value" lines (the first of a name)."""
    facts = {}
    for line in text.splitlines():
        name, sep, value = line.partition("=")
        if sep and re.fullmatch(name_re, name) and name not in facts:
            facts[name] = value
    return facts


def dout_mode(facts, when):
    """The digital output's mode a Realtek audio CPU stand-in kept (tv.sh dout_fact: "dout.WHEN=" and
    /proc/rtk/dout's name=value words) as {format, nonpcm, channels, pcm_port, changes,
    stream_channels} (the numbers as int); None where the guest has none (other chips) or the line
    is not that."""
    words = dict(w.split("=", 1) for w in facts.get(f"dout.{when}", "").split() if "=" in w)
    if set(words) != {"format", "nonpcm", "channels", "pcm_port", "changes", "stream_channels"}:
        return None
    try:
        return {k: v if k == "format" else int(v) for k, v in words.items()}
    except ValueError:
        return None


def dout_note(facts, when):
    """The mode in words for a check's reason ("" where there is none): the format, its channels,
    and the mixer port that forced PCM."""
    m = dout_mode(facts, when)
    if not m:
        return ""
    return (
        f"digital out {m['format']} {m['channels']} ch {'non-PCM' if m['nonpcm'] else 'PCM'}"
        + (f" (port {m['pcm_port']} forced PCM)" if m["pcm_port"] >= 0 else "")
        + f", {m['changes']} changes"
    )


def answer(value):
    """A luna-send answer as a dict ({} when not JSON)."""
    if not value:
        return {}
    try:
        v = json.loads(value)
    except ValueError:
        m = re.search(r"\{.*\}", value)
        try:
            v = json.loads(m.group()) if m else {}
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def nyx(value):
    """(exit status, first line) of a nyx-cmd fact "rc=N value"."""
    m = re.match(r"rc=(\d+) ?(.*)", value or "")
    return (int(m.group(1)), m.group(2).strip()) if m else (None, "")


def error_of(a, raw):
    if not a:
        return f"no answer: {raw[:160]!r}" if raw else "no answer"
    return (
        f"{a.get('errorCode', '')} {a.get('errorText', '')}".strip()
        or f"returnValue {a.get('returnValue')}"
    )


# --- the context: what the target is ---


def expect_targets():
    """The targets of the expected table (tests/regress/tv-expect), by name."""
    return sorted(f[:-5] for f in os.listdir(EXPECT_DIR) if f.endswith(".toml"))


def load_expect(target):
    """A target's row of the expected table (tests/regress/tv-expect/<target>.toml), the evidence of
    its checks resolved from the file's [sources]; {} where the target has no file."""
    import tomllib

    path = os.path.join(EXPECT_DIR, f"{target}.toml")
    try:
        with open(path, "rb") as f:
            row = tomllib.load(f)
    except FileNotFoundError:
        return {}
    sources = row.pop("sources", {})
    for cid, spec in row.get("checks", {}).items():
        if "source" in spec:
            if spec["source"] not in sources:
                raise ValueError(f"{path}: {cid}: no [sources] entry {spec['source']}")
            spec["source"] = sources[spec["source"]]
    return row


def context(target, fw, env, expect=None, tree=None, userland=None):
    """What the checks compare with: the target's board (its board.cmdline: model name, serial, MAC,
    chip, RAM), its firmware (the name: version; the OTA id is the guest's, tv.sh's ota_id), its broadcast standard, and its row of
    the expected table (expect, else load_expect). wifi: whether the VM has a Wi-Fi radio, which the
    launcher gives where the release has one (targets.Release.wifi) and the userland is not qemu-user
    (targets.boot_conf); userland: the run's, else env's USERLAND, else qemu-user for GUEST_KERNEL
    x86-64."""
    import sys

    sys.path.insert(0, os.path.join(TOP, "host", "core"))
    import checklist  # noqa: E402
    from beanjar.board import nvm  # noqa: E402
    from beanjar.firmware import (
        probe,  # noqa: E402
        targets,  # noqa: E402
    )

    p = targets.by_name(target)
    row = load_expect(target) if expect is None else expect
    fw_dir = probe.find_firmware(fw)  # in the host's collections (firmware_dirs)
    board_model = targets.board_model(p, fw_dir)  # the firmware line's own board (C22L's)
    board_broadcast = targets.board_broadcast(p, fw_dir, model=board_model)
    board = nvm.board_params(p, broadcast=board_broadcast, model=board_model)
    if userland is None:
        userland = env.get("USERLAND") or "auto"
        if userland == "auto" and env.get("GUEST_KERNEL") == "x86-64":
            userland = "qemu-user"
    broadcast = checklist.broadcast_of_firmware(fw_dir, targets.pak_files(p, fw_dir)) or row.get(
        "broadcast"
    )
    return dict(
        target=target,
        fw=fw,
        model=board.get("modelName", ""),
        serial=env.get("SERIAL") or board.get("serialNum", ""),
        mac=(env.get("MAC") or board.get("ethaddr", "")).lower(),
        chip=board.get("chip", ""),
        ram=nvm.board_ram(p, broadcast=board_broadcast, model=board_model),
        broadcast=broadcast,
        expect=row,
        wifi=bool(targets.release(p, fw_dir).wifi) and userland != "qemu-user",
    )


def fw_version(fw):
    """The firmware's version as tvservice gives it: 05.06.10.01-HE_DTV_WT1H_AFAAABAA -> 05.06.10."""
    return ".".join(fw.split("-")[0].split(".")[:3])


def want_ota_id(ctx):
    """(OTA id, what it is) the firmware's own files give (tv.sh's ota_id); never the firmware
    collection's name, which may be another build's."""
    ota = ctx.get("ota_id")
    if ota:
        return ota, f"the firmware's {ota} (its model_id.json, model_id or RELEASE.cfg)"
    return (
        None,
        "the firmware's OTA id, which tv.sh did not report (no model_id.json, model_id or RELEASE.cfg)",
    )


def region_broadcast(value, kind):
    table = REGION_GROUPS if kind == "groups" else REGION_COUNTRIES
    for broadcast, values in table.items():
        if value.upper() in values:
            return broadcast
    return "dvb"


# The country groups (group codes of tvservice's getCurrentCountryGroup) that the DeviceInfo
# module's board_type turns into a broadcast suffix, by release family. The dreadlocks-generation
# module (nyxDeviceInfoMain.module of W16P and W16K, read in the firmware) names only group 1 (KR)
# _ATSC and 18 (JP) _ARIB, every other group, the US (2) included, _DVB; the later modules map the
# US to _ATSC as well, so a release not listed here follows the target's broadcast. dreadlocks is
# verified in the module; dreadlocks2 by its stock module's answer on a US board (m16plite-dreadlocks2,
# groupCode 2: M16P_DVB, regress run wave-1214b). The codenames are checked against
# targets.WEBOS_ORDER by the unit tests.
NYX_GROUP_SUFFIX_RELEASES = {"dreadlocks", "dreadlocks2"}
NYX_GROUP_SUFFIX = {1: "ATSC", 18: "ARIB"}


def release_family(codename):
    """The codename family of a release's name ("dreadlocks-digya": dreadlocks)."""
    return (codename or "").split("-")[0]


def nyx_board_suffix(codename, group_code, broadcast):
    """The _SUFFIX the DeviceInfo module's board_type ends in: by the country group where the
    release's module maps groups (NYX_GROUP_SUFFIX_RELEASES) and the group is known, else by the
    target's broadcast standard."""
    if release_family(codename) in NYX_GROUP_SUFFIX_RELEASES and group_code is not None:
        return NYX_GROUP_SUFFIX.get(group_code, "DVB")
    return (broadcast or "?").upper()


def chip_name(chip):
    """The board's chip without its revision: H13B0 -> H13, K5LPA0 -> K5LP."""
    return re.sub(r"[A-Z]\d$", "", chip)


def uhd_of_model(model):
    """LG's model names: inch digits, then the series letter, U for an UHD set (49UB850V, 43UP77009LB)."""
    m = re.match(r"\d+([A-Z])", model)
    return "true" if m and m.group(1) == "U" else "false"


# --- luna-info ---


def _value_sysinfo(key, v, ctx):
    rel = ctx["expect"].get("release", {})
    if key == "modelName":
        return v == ctx["model"], f"board's {ctx['model']}"
    if key == "firmwareVersion":
        return v == fw_version(ctx["fw"]), f"the firmware's {fw_version(ctx['fw'])}"
    if key == "sdkVersion":
        want = ".".join(rel.get("version", "?").split(".")[:2])
        return ".".join(v.split(".")[:2]) == want, f"release {rel.get('version')} ({want}.x)"
    if key == "boardType":
        spec = ctx["expect"].get("checks", {}).get("sysinfo.boardType", {})
        if "value" in spec:
            # the firmware's own name for the board, where it breaks the naming rule below
            # (tv-expect-gen.py board_type_of: W15H's H15_ATSC_EU for a DVB board)
            return v == spec["value"], f"{spec['value']} ({spec['value_source']})"
        # webOS 5+: the SoC name of the firmware's tv.hw.json (tv.sh's soc_chip); before it, tvservice
        # takes the board's chip= without its revision
        soc = ctx.get("soc_chip") or chip_name(ctx["chip"])
        parts = v.split("_")
        ok = (
            len(parts) == 3
            and parts[0] == soc
            and parts[1].lower() == ctx["broadcast"]
            and region_broadcast(parts[2], "groups") == ctx["broadcast"]
        )
        return (
            ok,
            f"{soc}_{(ctx['broadcast'] or '?').upper()}_<a {ctx['broadcast']} area>",
        )
    if key == "UHD":
        # tvservicemock's releases: the board's panel, as the firmware decodes it (tv-expect-gen.py
        # uhd_of); tvservice's: the model name
        spec = ctx["expect"].get("checks", {}).get("sysinfo.UHD", {})
        if "value" in spec:
            want = spec["value"]
            return want is not None and v == want, f"{want} ({spec['value_source']})"
        if "value_source" in spec:
            # the table could not give the board's panel (a None value is not stored): not a case
            # for the model-name guess, which is tvservice's rule
            return False, f"expectation unresolved: {spec['value_source']}"
        return v == uhd_of_model(ctx["model"]), f"{uhd_of_model(ctx['model'])} for a {ctx['model']}"
    if key == "_3d":
        return v in ("true", "false"), "true or false"
    if key == "otaId":
        want, why = want_ota_id(ctx)
        return want is not None and v == want, why
    if key == "serialNumber":
        return v == ctx["serial"], f"the VM's {ctx['serial']}"
    if key == "tvSystemName":
        return v == ctx["broadcast"], f"the firmware's broadcast {ctx['broadcast']}"
    if key == "contiLangCountry":
        return region_broadcast(v, "groups") == ctx["broadcast"], f"a {ctx['broadcast']} group"
    return bool(v), "not empty"


def _check_luna(cid, spec, raw, ctx):
    """(ok, reason) of one Luna check's answer."""
    a = answer(raw)
    # webOS 1 and 2's LunaSysService answers getSystemTime without returnValue
    bare = cid == "systime" and "returnValue" not in a and "errorCode" not in a and "utc" in a
    if a.get("returnValue") is not True and not bare:
        return False, error_of(a, raw)
    key = spec.get("key")
    if spec["method"] == "getSystemInfo":
        if key not in a:
            return False, f"no {key} in {raw[:160]}"
        v = a[key]
        ok, want = _value_sysinfo(key, v, ctx)
        return ok, f"{key} {v!r}" + ("" if ok else f", expected {want}")
    if spec["method"] == "getSystemSettings":
        s = a.get("settings") or {}
        if key not in s:
            return False, f"no settings.{key} in {raw[:160]}"
        v = s[key]
        if key == "localeInfo":
            loc = v.get("locales") if isinstance(v, dict) else None
            miss = [f"locales.{x}" for x in LOCALES if not (loc or {}).get(x)] + [
                x
                for x in ("clock", "keyboards", "timezone")
                if not isinstance(v, dict) or x not in v
            ]
            return not miss, (
                f"missing {', '.join(miss)}"
                if miss
                else f"UI {loc['UI']}, keyboards {v['keyboards']}"
            )
        if not isinstance(v, str) or not v:
            return False, f"{key} {v!r}"
        if key == "country":
            ok = region_broadcast(v, "countries") == ctx["broadcast"]
            return ok, f"country {v}" + ("" if ok else f", not a {ctx['broadcast']} country")
        if key == "smartServiceCountryCode2":
            ok = (
                v.lower() != "other"
                and region_broadcast(re.sub(r"\d+$", "", v), "groups") == ctx["broadcast"]
            )
            return ok, f"{key} {v}" + ("" if ok else f", not of the {ctx['broadcast']} standard")
        if key == "audioGuidance":
            return v in ("on", "off"), f"{key} {v}"
        return True, f"{key} {v}"
    if cid == "tvsp.getCurrentCountryGroup":
        g = a.get("shortName", "")
        ok = (
            bool(g)
            and region_broadcast(g, "groups") == ctx["broadcast"]
            and isinstance(a.get("groupCode"), int)
        )
        return ok, f"group {a.get('groupCode')} {g}" + (
            "" if ok else f", expected a {ctx['broadcast']} group"
        )
    if cid.startswith("connman."):
        miss = [
            k
            for k in ("isInternetConnectionAvailable", "wired", "wifi", "wifiDirect")
            if k not in a
        ]
        miss += [
            f"{k}.state"
            for k in ("wired", "wifi", "wifiDirect")
            if isinstance(a.get(k), dict) and "state" not in a[k]
        ]
        if miss:
            return False, f"missing {', '.join(miss)}"
        return (
            True,
            f"wired {a['wired'].get('state')}, internet {a['isInternetConnectionAvailable']}",
        )
    if cid == "sm.getIDs":
        ids = a.get("idList") or []
        ok = (
            bool(ids)
            and ids[0].get("idType") == "LGUDID"
            and re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                ids[0].get("idValue", ""),
            )
        )
        return bool(ok), "LGUDID, a UUID" if ok else f"idList {ids!r}"
    if cid == "systime":
        miss = [
            k
            for k in ("utc", "localtime", "offset", "timezone", "TZ", "timeZoneFile")
            if k not in a
        ]
        if miss:
            return False, f"missing {', '.join(miss)}"
        skew = abs(a["utc"] - ctx.get("now", time.time()))
        return skew < 900, (
            f"utc {skew:.0f} s from the VM host's clock, {a['timezone']} {a['TZ']}"
            + (" (no returnValue, as LunaSysService of webOS 1 and 2 answers)" if bare else "")
        )
    if cid == "sam.getAppLoadStatus":
        # the probe's app is Live TV: exist false where the table has it absent (a board whose sam
        # hides it: configd's blockedAppList)
        app = ctx["expect"].get("apps", {}).get("livetv") or {}
        want = app.get("present", True) or not app.get("id")
        why = "" if want else f", as the table has it ({app.get('source', '')})"
        return a.get("exist") is want, f"exist {a.get('exist')} for com.webos.app.livetv{why}"
    if cid == "mrcu.getAPIVersion":
        return "version" in a, f"version {a.get('version')}"
    if cid == "mrcu.getSensorState":
        return "isAlive" in a, f"isAlive {a.get('isAlive')}"
    if cid == "camera.getList":
        return isinstance(a.get("uriList"), list), f"uriList {a.get('uriList')}"
    if cid == "blegatt.getState":
        return "isScan" in a, f"isScan {a.get('isScan')}"
    return True, "returnValue true"


def _check_nyx(module, key, value, err, ctx):
    rc, v = nyx(value)
    if rc:
        v = " ".join(x for x in (v, err) if x)
    rel = ctx["expect"].get("release", {})
    if rc is None:
        return False, "no answer"
    if rc != 0:
        gap = ctx["expect"].get("checks", {}).get(f"nyx.{module}.{key}", {}).get("stock_error")
        if gap and "Error 8 " in v:
            return True, f"{v.strip()}: expected, {gap}"
        return False, v.strip() or f"exit {rc}"
    if v.startswith("Unknown item:"):
        return False, v  # webOS 26's nyx-cmd: no such key, exit 0 all the same
    want = None
    if module == "OSInfo":
        version = rel.get("version", "")
        want = {
            "core_os_name": rel.get("name"),
            "core_os_release": version,
            "core_os_release_codename": rel.get("codename"),
            "webos_release_codename": rel.get("codename"),
            "webos_release": version.split("-")[0],
            "webos_build_id": version.partition("-")[2],
            "webos_manufacturing_version": fw_version(ctx["fw"]),
            "core_os_kernel_version": ctx.get("uname"),
        }.get(key)
        if key == "webos_prerelease":
            return True, f"{v!r} (empty for a release build)"
    else:
        if key == "product_id":
            want = ctx["model"]
        elif key == "serial_number":
            want = ctx["serial"]
        elif key == "hardware_id":
            want, why = want_ota_id(ctx)
            if want is None:
                return False, why
        elif key == "wired_addr":
            want = ctx["mac"]
            v = v.lower()
        elif key == "board_type":
            suffix = nyx_board_suffix(rel.get("codename"), ctx.get("group_code"), ctx["broadcast"])
            ok = f"_{suffix}" in v
            return ok, f"{v}" + ("" if ok else f", expected a _{suffix} name")
        elif key == "ram_size":
            m = re.fullmatch(r"([\d.]+) GB", v)
            ok = bool(m) and float(m.group(1)) * 1024 == ctx["ram"]
            return ok, f"{v}" + ("" if ok else f", the board has {ctx['ram']} MiB")
        elif key == "nduid":
            return bool(re.fullmatch(r"[0-9a-f]{40}", v)), v
    if want is not None:
        return v == want, f"{v!r}" + ("" if v == want else f", expected {want!r}")
    return bool(v), f"{v!r}"


def kadp_values(facts, checks):
    """The stock KADP init lines (the table's kadp_init of nyx.DeviceInfo.output) around a nyx-cmd
    value are not the value: where the first line of stdout is one of them, the value is what is
    left of the other lines (MStar prints them first, the value last), in facts."""
    kinds = (checks.get("nyx.DeviceInfo.output") or {}).get("kadp_init")
    for name, fact in list(facts.items()):
        m = re.fullmatch(r"nyx\.DeviceInfo\.([a-z_0-9]+)", name)
        if not (kinds and m):
            continue
        rc, first = nyx(fact)
        if rc is None:
            continue
        if not kadp_init_rest(first, kinds)[0].strip():
            more = facts.get(name + ".more", "")
            value = " ".join(kadp_init_rest(more, kinds)[0].split())
            facts[name] = f"rc={rc} {value}"
            if value and more.rstrip().endswith(value):  # the value is the last line of it
                facts[name + ".more"] = more.rstrip()[: -len(value)]
        elif first:
            facts[name] = f"rc={rc} {' '.join(kadp_init_rest(first, kinds)[0].split())}"


def judge_luna(text, ctx):
    """[(check, PASS/FAIL/SKIP, reason)] of luna-info's facts."""
    facts = parse(text)
    if "TV FACTS END" not in text:
        return [("luna-info", "FAIL", "the guest's facts are incomplete")]
    group = answer(facts.get("tvsp.getCurrentCountryGroup", "")).get("groupCode")
    ctx = dict(
        ctx,
        uname=facts.get("uname"),
        soc_chip=facts.get("soc_chip"),
        ota_id=facts.get("ota_id"),
        group_code=group if isinstance(group, int) else None,
    )
    if facts.get("bootdone_wait") == "none":
        out_first = [("boot-done", "FAIL", "no boot-done from bootd before the calls")]
    else:
        out_first = []
    if not ctx.get("broadcast") and (facts.get("nyx_system") or "").lower() in BROADCASTS:
        ctx["broadcast"] = facts["nyx_system"].lower()  # a global firmware: the board's broadcast
    checks = ctx["expect"].get("checks", {})
    out = out_first
    kadp_values(facts, checks)

    def skip_or(cid, judge):
        exp = checks.get(cid)
        if cid == WIFI_ADDR and ctx.get("wifi"):
            # the VM has the radio (mac80211_hwsim): a MAC answers, whatever the table's row says
            rc, v = nyx(facts.get(cid))
            ok = rc == 0 and bool(MAC_RE.match(v or ""))
            out.append(
                (
                    cid,
                    "PASS" if ok else "FAIL",
                    f"{v}, the VM's Wi-Fi radio"
                    if ok
                    else f"the VM has a Wi-Fi radio, but it answered: rc={rc} {v!r}",
                )
            )
        elif exp is not None and exp.get("design"):
            rc, v = nyx(facts.get(cid))
            v = " ".join(x for x in (v, facts.get(cid + ".err", "")) if x)
            ok = rc not in (None, 0) and "not available" in v
            # webOS 26's nyx-cmd, whose help lists no keys: the key is not among those its query
            # of them all answers (the tv.sh facts' nyx.MODULE.keys), which is how it says so
            module, _, key = cid[len("nyx.") :].partition(".")
            listed = (facts.get(f"nyx.{module}.keys") or "").split()
            if cid.startswith("nyx.") and rc is None and listed and key not in listed:
                ok, v = True, f"not among the {len(listed)} keys its query of them all answers"
            out.append(
                (
                    cid,
                    "PASS" if ok else "FAIL",
                    f"{'not available' if rc else v}, as expected ({exp['source']})"
                    if ok
                    else f"{exp['source']}, but it answered: rc={rc} {v!r}",
                )
            )
        elif exp is None:
            out.append(
                (
                    cid,
                    "FAIL",
                    "not in the target's tests/regress/tv-expect file (run tv-expect-gen.py)",
                )
            )
        elif not exp["present"]:
            out.append((cid, "SKIP", f"absent: {exp['source']}"))
        else:
            ok, why = judge()
            out.append((cid, "PASS" if ok else "FAIL", why))

    def either_bus(cid, spec):
        # two hubs (webOS 1 and 2): the public hub's answer, else the private one's
        ok, why = _check_luna(cid, spec, facts.get(cid, ""), ctx)
        if ok or f"{cid}.prv" not in facts:
            return ok, why + (" (public hub)" if f"{cid}.prv" in facts and ok else "")
        ok2, why2 = _check_luna(cid, spec, facts[f"{cid}.prv"], ctx)
        return ok2, (
            f"{why2} (private hub; the public answered: {why})"
            if ok2
            else f"public hub: {why}; private hub: {why2}"
        )

    for cid, spec in catalogue().items():
        skip_or(cid, lambda cid=cid, spec=spec: either_bus(cid, spec))
    for module, keys in (("OSInfo", NYX_OS_INFO), ("DeviceInfo", NYX_DEVICE_INFO)):
        listed = (facts.get(f"nyx.{module}.keys") or "").split()
        for key in keys:
            cid = f"nyx.{module}.{key}"
            exp = checks.get(cid)
            if exp is None:
                continue  # not a key of any firmware's nyx-cmd
            if exp["present"] and key not in listed:
                out.append((cid, "FAIL", f"nyx-cmd -h {module} does not list it"))
                continue
            skip_or(
                cid,
                lambda m=module, k=key, c=cid: _check_nyx(
                    m, k, facts.get(c), facts.get(c + ".err", ""), ctx
                ),
            )
        # nyx-cmd prints nothing but the value: anything else (a library's messages on stdout after
        # it, or on stderr) is the firmware's libraries meeting something they lack; a design-absent
        # key's own messages (the module's hcitool) aside
        noisy = [
            (k, " ".join(facts.get(f"nyx.{module}.{k}.{w}", "") for w in ("more", "err")).strip())
            for k in listed
            if not design_absent(f"nyx.{module}.{k}", ctx)
            and nyx(facts.get(f"nyx.{module}.{k}"))[0] == 0
            and k not in MULTILINE
        ]
        # the firmware's own lines the table names (W16R's KADP teardown), exactly, and nothing else
        exp = checks.get(f"nyx.{module}.output") or {}
        accepted = 0
        for line in exp.get("accept", ()):
            accepted += sum(n.count(line) for _, n in noisy)
            noisy = [(k, n.replace(line, " ")) for k, n in noisy]
        if exp.get("kadp_init"):
            stock = 0
            rest = []
            for k, n in noisy:
                n, cnt = kadp_init_rest(n, exp["kadp_init"])
                stock += cnt
                rest.append((k, n))
            noisy = rest
            accepted += stock
        noisy = [(k, n) for k, n in noisy if n.strip()]
        out.append(
            (
                f"nyx.{module}.output",
                "FAIL" if noisy else "PASS",
                f"{len(noisy)} of {len(listed)} queries printed more than their value, e.g. "
                f"{noisy[0][0]}: {noisy[0][1].strip()[:160]}"
                if noisy
                else f"{len(listed)} queries, values only"
                + (
                    f" but the firmware's own {accepted} lines ({exp['source']})"
                    if accepted
                    else ""
                ),
            )
        )
    return out


# --- network ---


def _hex_ip(h):
    """/proc/net/route's little-endian hex address."""
    return ".".join(str(int(h[i : i + 2], 16)) for i in (6, 4, 2, 0))


def judge_network(text, ctx, token="", served="", host=""):
    """[(check, PASS/FAIL, reason)] of the network step's facts; served: the VM host's server's
    log, host: HOST_PROBE's output there."""
    facts = parse(text)
    if "TV FACTS END" not in text:
        return [("network", "FAIL", "the guest's facts are incomplete")]
    hostf = parse(host)
    out = []
    addr = facts.get("addr", "")
    m = re.search(r"inet (?:addr:)?([\d.]+)(?:/(\d+))?", addr)
    ip = m.group(1) if m else None
    routes = re.findall(r"eth0\s+([0-9A-F]{8})\s+([0-9A-F]{8})\s+\d+", facts.get("route", ""))
    gw = next((_hex_ip(g) for d, g in routes if d == "00000000"), None)
    ok = ip == NET_GUEST and gw == NET_ROUTER
    out.append(
        (
            "dhcp-lease",
            "PASS" if ok else "FAIL",
            f"eth0 {ip or 'has no IPv4 address'}, default route via {gw}"
            + ("" if ok else f" (the namespace leases {NET_GUEST}, router {NET_ROUTER})"),
        )
    )
    # the connection manager under the name the firmware has (webOS 1 and 2: com.palm's getstatus)
    cm, which = {}, None
    for name in ("connman.webos.getStatus", "connman.palm.getStatus", "connman.palm.getstatus"):
        a = answer(facts.get(name, ""))
        if a.get("returnValue") is True:
            cm, which = a, name
            break
    wired = cm.get("wired") if isinstance(cm.get("wired"), dict) else {}
    if not cm:
        out.append(("connman-wired", "FAIL", "no connection manager answered getStatus/getstatus"))
    else:
        want = {
            "state": "connected",
            "interfaceName": "eth0",
            "ipAddress": ip,
            "method": "dhcp",
            "gateway": NET_ROUTER,
            "dns1": NET_DNS,
        }
        bad = [f"{k} {wired.get(k)!r}" for k, v in want.items() if wired.get(k) != v]
        out.append(
            (
                "connman-wired",
                "FAIL" if bad else "PASS",
                f"{which}: "
                + (
                    "; ".join(bad) + f" (expected {want})"
                    if bad
                    else f"wired connected on eth0 {ip} by DHCP, gateway {NET_ROUTER}, DNS {NET_DNS}"
                ),
            )
        )
    # DNS: the guest's resolver (connman's proxy on the loopback) against the VM host's answer
    dns = facts.get("dns", "")
    host_ips = set(hostf.get("dns", "").split())
    got = set(re.findall(r"\b(\d+\.\d+\.\d+\.\d+)\b", re.sub(r"Server:.*?Name:", "", dns)))
    got.discard("127.0.0.1")
    if not host_ips:
        out.append(("dns", "FAIL", f"the VM host cannot resolve {DNS_NAME} itself: no reference"))
    else:
        ok = bool(got & host_ips)
        out.append(
            (
                "dns",
                "PASS" if ok else "FAIL",
                f"{DNS_NAME}: guest {sorted(got) or dns[:120]}, VM host {sorted(host_ips)}",
            )
        )
    # HTTP from the guest's own test server, which logs the guest's address (verified on the user-mode network)
    http = facts.get("http", "")
    seen = re.search(
        rf"REQUEST {re.escape(NET_GUEST)} \"GET /{token} HTTP/1\.[01]\" 200", served or ""
    )
    ok = bool(token) and http.split(" ", 1)[-1].strip() == token and bool(seen)
    out.append(
        (
            "http",
            "PASS" if ok else "FAIL",
            f"GET http://{TEST_SERVER}:<port>/<token>: {http[:120]!r}"
            + ("" if seen else f"; the server saw no such request from {NET_GUEST}"),
        )
    )
    # online: what connman's own check (the firmware's Ipv4StatusUrl; TakeDnsIpResolutionAsOnline:
    # its host resolving is enough) gets from here, through the same NAT
    online = ctx["expect"].get("online", {})
    if not cm:
        out.append(("online", "FAIL", "no connection manager answer"))
    else:
        http_ok = hostf.get("online_http", "").strip()[:1] in ("2", "3")
        dns_ok = bool(hostf.get("online_dns", "").split())
        want = http_ok or (online.get("dns_as_online") and dns_ok)
        have_w = wired.get("onInternet") == "yes"
        have_i = cm.get("isInternetConnectionAvailable") is True
        ok = have_w == bool(want) and have_i == bool(want)
        out.append(
            (
                "online",
                "PASS" if ok else "FAIL",
                f"onInternet {wired.get('onInternet')!r}, isInternetConnectionAvailable "
                f"{cm.get('isInternetConnectionAvailable')}; the VM host gets HTTP "
                f"{hostf.get('online_http', '?').strip()} from {online.get('url')}"
                f"{', resolves it' if dns_ok else ''}: expected {'online' if want else 'offline'}",
            )
        )
    return out


# --- apps and draw ---

# The stock apps the apps step launches: (role, the app ids that play it, the first the firmware
# has, what it is). tv-expect-gen.py records each role's app from the firmware's appinfo.json (its
# type and main), or the evidence that the firmware has none. webOS 1 and 2's Home is no app: the
# compositor's StarfishLauncher (LAUNCHER_QML), which HOME opens ("kind": "key").
APP_ROLES = (
    ("settings", ("com.palm.app.settings",), "Settings"),
    ("browser", ("com.webos.app.browser",), "Web Browser"),
    ("livetv", ("com.webos.app.livetv",), "Live TV"),
    (
        "inputpicker",
        ("com.webos.app.inputpicker", "com.webos.app.inputmgr"),
        "the input picker (Input Hub)",
    ),
    ("hdmi1", ("com.webos.app.hdmi1",), "HDMI1"),
    ("home", ("com.webos.app.home", "com.webos.app.mystarter"), "Home (the launcher)"),
    ("dashboard", ("com.webos.app.homeconnect",), "Home Dashboard"),
    ("userguide", ("com.webos.app.tvuserguide",), "User Guide"),
)
LAUNCHER_QML = "usr/lib/qt5/qml/StarfishLauncher/LauncherView.qml"
# the input apps, which show their no-signal screen in the suite (no broadcast, no HDMI source):
# where that screen is webOS 26's photo screensaver without its photos, the expected table's
# "blank" (tv-expect-gen.py, no_signal_blank) says the screenshot is black
NO_SIGNAL_ROLES = ("livetv", "hdmi1")
# LG's terms screen: sam opens it in place of an app whose appinfo.json has requiredEULA when the
# set's user has not agreed to those terms (K8HP's W22H: the browser's generalTerms; emulator-firstuse
# agrees to none, as FirstUse without Internet shows no EULA). It returns to the app once agreed.
TERMS_SCREEN = "com.webos.app.firstuse-overlay"
# headless has no compositor and no WebAppMgr (guest/layers/headless), and its stand-in for the input
# apps' binary ends at once: no app can stay up there. Each is launched all the same, Settings
# first, and must not stay running with sam still answering ("absent by design", as Wi-Fi in
# luna-info), its reason in the expected table (headless_of)
HEADLESS_MAINS = ("file:///usr/bin/com.webos.app.inputcommon",)
HEADLESS_REASON = {
    "web": "a web app: no WebAppMgr headless (guest/layers/headless: WebAppMgr.override manual, "
    "webapp-mgr.service.d ConditionPathExists=!/)",
    "qml": "a QML app: no compositor headless (guest/layers/headless: surface-manager is a stand-in without Wayland)",
}
HEADLESS_DEFAULT = "a Wayland client: no compositor headless (guest/layers/headless: surface-manager is a stand-in)"


def headless_of(row):
    """{"runs": bool, "source": why} of an app row in the headless lane."""
    if row.get("main") in HEADLESS_MAINS:
        return dict(
            runs=False,
            source="the headless layer's stand-in for its binary sends bootd's banner-ready and "
            "ends (guest/layers/headless/rootfs/usr/bin/com.webos.app.inputcommon)",
        )
    return dict(
        runs=False,
        source=HEADLESS_REASON.get(row.get("type"), HEADLESS_DEFAULT) + f" ({row.get('type')})",
    )


# our test web app (tests/regress/tvapp, packed with ares-package, installed with appinstalld's
# dev/install: the graphics lane's devmode layer)
TEST_APP = "com.example.tvsuite"
TEST_APP_DIR = os.path.join(REGRESS, "tvapp")
# LG IR codes (custom 0x04, tests/regress/ir-key.py): the remote's DOWN DOWN RIGHT LEFT UP, the
# apps' navigation; HOME
NAV_KEYS = (0x41, 0x41, 0x06, 0x07, 0x40)
HOME_KEY = 0x7C
NONBLACK_LEVEL, NONBLACK_MIN = (
    24,
    0.005,
)  # a screenshot is black below 0.5 % of pixels over 24 (W20L's
# Live TV: a no-signal dialog over black, 1.4 %)
SPLASH_RGB, SPLASH_TOL = (115, 118, 121), 6  # the launch splash: uniform grey, a small spinner
DRAW_SHOWN_LIMIT = 20  # s the draw step waits for the app to replace the splash on the display
DRAW_TOL, DRAW_MIN = 48, 0.9  # a patch: 90 % of its samples within 48 of each channel


def pattern(path=None):
    """The test app's draw pattern (tvapp/pattern.js: "var PATTERN = {...};")."""
    with open(path or os.path.join(TEST_APP_DIR, "pattern.js")) as f:
        text = f.read()
    return json.loads(re.search(r"var PATTERN = (\{.*\});", text, re.S).group(1))


def app_plan(expect, lane):
    """[(role, row)] the apps step runs in lane, Settings first (headless: every app with an id;
    those that cannot run there are expected not to come up), and [(check, SKIP, evidence)] of the
    roles the firmware has no app for."""
    run, skips = [], []
    for role, _, what in APP_ROLES:
        row = (expect.get("apps") or {}).get(role)
        if not row:
            run.append((role, dict(present=True, id=None, what=what)))  # not in the table: fails
        elif not row["present"]:
            skips.append((f"app.{role}", "SKIP", row["source"]))
        elif lane == "graphics" or row.get("id"):
            run.append((role, row))
    return run, skips


def terms_first(row, launch):
    """The terms screen's id where the launch's facts (tv.sh app-launch) show it in front in the
    app's place: the app needs terms (the expected table's eula) the set has not agreed to; else None."""
    screen = (row.get("eula") or {}).get("screen")
    if screen and parse(launch).get("front_id") == screen:
        return screen
    return None


def banner_wait(row, launch):
    """Seconds the input apps' banner stays after the remote's last key (the expected table's
    banner), so that the screenshot is of the no-signal screen under it; 0 where the row has none
    or the terms screen came up in the app's place (terms_first)."""
    if terms_first(row, launch):
        return 0
    return int((row.get("banner") or {}).get("s") or 0)


def terms_wait(row, launch):
    """Seconds to wait before the terms screen's screenshot where it is in front (terms_first) and
    waits for LG's terms download until its own timeout (the expected table's eula.wait), else 0."""
    if not terms_first(row, launch):
        return 0
    return int((row["eula"].get("wait") or {}).get("s") or 0)


def running_entry(value, app_id):
    """sam's running list's entry for app_id, or None."""
    for e in answer(value).get("running") or []:
        if isinstance(e, dict) and e.get("id") == app_id:
            return e
    return None


def in_front(facts, app_id, kind="app"):
    """Whether facts (app-state's) show app_id in front: sam's foreground app, or a compositor
    window of its; kind "key" (webOS 1 and 2's launcher): the compositor's home state."""
    if kind == "key":
        st = answer(facts.get("lsm_state", "")).get("currentState")
        return st == "home" or "_WEBOS_WINDOW_TYPE_HOME" in facts.get("lsm_fg", "")
    return answer(facts.get("sam_fg", "")).get("appId") == app_id or f'"{app_id}"' in facts.get(
        "lsm_fg", ""
    )


def crashes(facts):
    """{process.pid} of the crash reports app-state found (crashd's librdx)."""
    return set(facts.get("crashes", "").split())


def crash_sig(facts, cid):
    """(signal, [frame...]) of crash report cid (process.pid) from app-state's crashsig.<pid> line:
    the report's signal and its crashing thread's frames as symbol+offset; None if not there."""
    v = facts.get(f"crashsig.{cid.rsplit('.', 1)[-1]}", "").split()
    if len(v) < 2 or v[0] != cid.rsplit(".", 1)[0]:
        return None
    return v[1], v[2:]


def front_cause(facts):
    """Why the test app is not in front, when the facts show it: the stock processes that crashed
    (crashd's reports, with their signals) and an alert up in the compositor (debug mode's crash
    popup), else ""; the launch fails either way, this only names the cause."""
    parts = []
    for cid in sorted(crashes(facts)):
        sig = crash_sig(facts, cid)
        proc = cid.rsplit(".", 1)[0]
        parts.append(f"{proc} crashed (signal {sig[0]})" if sig else f"{proc} crashed")
    if answer(facts.get("lsm_state", "")).get("currentState") == "alertView":
        return ", ".join(parts) + ("; " if parts else "") + "an alert is up"
    return ", ".join(parts)


def not_in_front(launch):
    """The FAIL text of a test app launch that is not in front: the cause front_cause finds in the
    launch's facts, else the launch text's tail."""
    return f"the test app is not in front: {front_cause(parse(launch)) or launch.strip()[-160:]}"


# LG's own crashes of a stock app, each confirmed on the target and matched narrowly: the targets, the
# role, the lane, the signal and frames of the report (each of "frames" among its crashing
# thread's, as symbol+offset; "top" its first).
# Any other crash report of the app's process fails as before.
EXPECTED_CRASHES = (
    dict(
        # Confirmed on k6hp-jhericurl: its browser (the same libcbe frames, Rockhopper 5.6.2-21)
        # aborted at the close with the first-use dialog open, as in the suite's run; with both
        # first-use dialogs answered (the error-report consent, Block Ads) the close left no report.
        targets=("k6lp-jhericurl", "k6hp-jhericurl"),
        role="browser",
        lane="graphics",
        signal="6",
        frames=(
            "__cxa_pure_virtual+0x12",
            "_ZN7Browser12CloseBrowserEb+0x1be",
            "_ZN7Browser33OnFirstUseErrorReportDialogClosedEbRKNSt7__cxx1112basic_stringItN4base18"
            "string16_internals20string16_char_traitsESaItEEE+0x6e",
        ),
        why="W20L's browser calls a pure virtual when closed with its first-use dialog open "
        "(Browser::CloseBrowser -> OnFirstUseErrorReportDialogClosed; LG's, not on K5 or K7)",
    ),
    dict(
        targets=("k5lp-goldilocks2",),
        role="browser",
        lane="headless",
        signal="11",
        top="_ZN7display7DisplayC2ERKS0_+0x3",
        frames=("_ZN5views26DesktopFactoryOzoneWayland19CreateDesktopScreenEv+0x82",),
        why='no compositor: Ozone\'s FATAL "failed to initialize display hardware" does not end the '
        "release build, which copies a display that is not there",
    ),
    dict(
        targets=("k6lp-jhericurl", "k6hp-jhericurl"),
        role="browser",
        lane="headless",
        signal="11",
        top="_ZNSt6vectorISt4pairIN2ui7DomCodeEjESaIS3_EE13_M_insert_auxIS3_EEvN9__gnu_cxx17"
        "__normal_iteratorIPS3_S5_EEOT_+0x11a4d",
        why='no compositor: Ozone\'s FATAL "failed to initialize display hardware" does not end the '
        "release build, which copies a display that is not there (libcbe+0x1f876b6, from NULL)",
    ),
    dict(
        # kisscurl's browser (Rockhopper 6.4.2 on N21D, its own libcbe build): the same copy at
        # the same symbol+offset; 3 of 3 headless launches on lm21u-kisscurl, none graphics.
        targets=("k7lp-kisscurl", "lm21u-kisscurl"),
        role="browser",
        lane="headless",
        signal="11",
        top="_ZNSt6vectorIN2gl16GLImplementationESaIS1_EE17_M_realloc_insertIJS1_EEEvN9__gnu_cxx17"
        "__normal_iteratorIPS1_S3_EEDpOT_+0xf19",
        why='no compositor: Ozone\'s FATAL "failed to initialize display hardware" does not end the '
        "release build, which copies a display that is not there (libcbe+0x2896aba on W21P, "
        "+0x288f2aa on N21D, from NULL)",
    ),
)


def expected_crash(target, role, lane, sig):
    """The EXPECTED_CRASHES entry a report's signature (crash_sig) matches, or None."""
    if not sig:
        return None
    signal, frames = sig
    for e in EXPECTED_CRASHES:
        if target not in e["targets"]:
            continue
        if (e["role"], e["lane"], e["signal"]) != (role, lane, signal):
            continue
        if "top" in e and (not frames or frames[0] != e["top"]):
            continue
        if all(f in frames for f in e.get("frames", ())):
            return e
    return None


def app_processes(row):
    """The process names a crash report of the app would carry: its executable's (sam's main, or
    the binary its launcher script execs: the expected table's process), the runtime's for web
    (WebAppMgr) and QML (qml-runner) apps, and the compositor's."""
    names = {"surface-manager"}
    t, main = row.get("type"), row.get("main") or ""
    if t == "web":
        names.add("WebAppMgr")
    elif t == "qml":
        names.add("qml-runner")
    elif row.get("process"):
        names.add(row["process"]["name"])
    elif main:
        names.add(os.path.basename(main.replace("file://", "")))
    return names


def crashed(row, new):
    """The crash reports of new that are the app's (or the compositor's): process names compared
    on their first 15 characters, as the kernel keeps them."""
    mine = {n[:15] for n in app_processes(row)}
    return sorted(c for c in new if c.rsplit(".", 1)[0][:15] in mine)


def app_crashes(row, role, lane, target, facts, before=None):
    """([report...], {report: EXPECTED_CRASHES entry}) of the app's crash reports (crashed) that
    came after before (default: the launch's, facts[0]): those not expected, and the expected ones."""
    seen = set().union(*(crashes(x) for x in facts))
    new = seen - (crashes(facts[0]) if before is None else set(before))
    mine, known = [], {}
    for c in crashed(row, new):
        sig = next((s for s in (crash_sig(x, c) for x in reversed(facts)) if s), None)
        e = expected_crash(target, role, lane, sig)
        if e:
            known[c] = e
        else:
            mine.append(c)
    return mine, known


def known_note(known):
    """The PASS reason's note of expected crash reports."""
    return "".join(f"; expected crash report {c}: {e['why']}" for c, e in sorted(known.items()))


def shot_ok(img, row=None):
    """(ok, why) of a screenshot's image_facts: not black; black where the app's row says the
    firmware draws nothing there (its "blank")."""
    if not img or "error" in img:
        return False, f"no screenshot ({(img or {}).get('error', 'none')})"
    blank = (row or {}).get("blank")
    if blank:
        black = img["nonblack"] < NONBLACK_MIN
        return (
            black,
            f"the screenshot is {'' if black else 'not '}black "
            f"({img['nonblack'] * 100:.1f} % of pixels over {NONBLACK_LEVEL})"
            + (", as expected" if black else ", where the firmware draws nothing")
            + f": {blank['source']}",
        )
    if img["nonblack"] < NONBLACK_MIN:
        return (
            False,
            f"the screenshot is black ({img['nonblack'] * 100:.1f} % of pixels over {NONBLACK_LEVEL})",
        )
    return (
        True,
        f"screenshot {img['size'][0]}x{img['size'][1]}, {img['nonblack'] * 100:.0f} % not black",
    )


def judge_app(role, row, launch, after, close, img=None, lane="graphics", before=None, target=None):
    """(app.ROLE, PASS/FAIL, why) of one app: known to sam before the launch (getAppInfo; else
    "app not present", a FAIL: the table has it in the firmware), launched (in front, graphics; running, headless),
    still so after the remote's keys (graphics) or a pause (headless) in the same process (no crash
    or respawn: its pid, WebAppMgr's for a web app, the compositor's), its screenshot not black
    (graphics), and gone after closeByAppId (the launcher: HOME again hides it); no crash report
    of its process from before the launch (before: the crash reports then; default the launch's)
    to the close, but one of LG's EXPECTED_CRASHES of the target (headless too, where the app cannot
    run)."""
    terms = terms_first(row, launch)
    if terms:
        # the terms screen came up in the app's place: it is what is in front, gets the keys and
        # is closed (tv_app follows it), a web app of WebAppMgr's
        row = dict(
            row,
            id=terms,
            type="web",
            main=None,
            process=None,
            eula=dict(row["eula"], app=row.get("id")),
        )
    check, app_id, kind = f"app.{role}", row.get("id"), row.get("kind", "app")
    if kind == "app" and not app_id:
        return (
            check,
            "FAIL",
            "not in the target's tests/regress/tv-expect file: regenerate it (tv-expect-gen.py)",
        )
    name = app_id or "StarfishLauncher"
    L, A, C = parse(launch), parse(after), parse(close)
    bad = []
    if "TV FACTS END" not in launch:
        return check, "FAIL", f"{name}: the launch's facts are incomplete"
    if kind == "app" and L.get("present") == "no":
        # the table has it in the firmware (an absent role is a SKIP and never launched), but sam
        # does not know it at run time (not installed, or filtered by region or model)
        return (
            check,
            "FAIL",
            (
                f"{name}: app not present: sam's getAppInfo {L.get('appinfo', '')[:120] or 'no answer'}, "
                f"where the expected table has it in the firmware ({row.get('source', '')})"
            ),
        )
    if lane == "headless" and not (row.get("headless") or {}).get("runs", True):
        # it cannot stay up headless: after the look it must be gone (a process that started and
        # ended, or none), and sam still answering
        why, last = row["headless"]["source"], A if "TV FACTS END" in after else L
        if answer(last.get("running", "")).get("returnValue") is not True:
            return (
                check,
                "FAIL",
                f"{name}: sam's running list did not answer after the launch: {last.get('running', '')[:120]}",
            )
        e = running_entry(last.get("running"), app_id)
        mine, known = app_crashes(row, role, lane, target, (L, A, C), before)
        if mine:
            return (
                check,
                "FAIL",
                f"{name}: crash reports {', '.join(mine)} (not LG's expected ones of the target)",
            )
        if not e:
            return (
                check,
                "PASS",
                (
                    f"{name}: launch {L.get('launch', '')[:60] or 'no answer'}; not running headless, "
                    f"absent by design: {why}" + known_note(known)
                ),
            )
        return (
            check,
            "FAIL",
            (
                f"{name}: still running headless (pid {e.get('processid')}), which the expected table "
                f"says it cannot ({why}): correct the table"
            ),
        )
    if kind == "app" and answer(L.get("launch", "")).get("returnValue") is not True:
        return (
            check,
            "FAIL",
            f"{name}: launch refused: {error_of(answer(L.get('launch', '')), L.get('launch', ''))}",
        )
    if lane == "headless":
        e1, e2 = running_entry(L.get("running"), app_id), running_entry(A.get("running"), app_id)
        if not e1:
            return check, "FAIL", f"{name}: not running {L.get('front_wait')} s after the launch"
        if not e2:
            bad.append("gone from sam's running list after the pause (crashed)")
        elif str(e1.get("processid")) != str(e2.get("processid")):
            bad.append(f"respawned (pid {e1.get('processid')} -> {e2.get('processid')})")
    else:
        if L.get("front_wait") == "none" or not in_front(L, app_id, kind):
            cause = front_cause(L)
            return (
                check,
                "FAIL",
                (
                    f"{name}: not in front after the launch{f' ({cause})' if cause else ''}: "
                    f"sam {L.get('sam_fg', '')[:120]}, "
                    f"compositor {L.get('lsm_fg', '')[:120] or L.get('lsm_state', '')[:120]}"
                ),
            )
        if "TV FACTS END" not in after:
            bad.append("no facts after the keys")
        elif not in_front(A, app_id, kind):
            bad.append(f"not in front after the keys: sam {A.get('sam_fg', '')[:120]}")
        if kind == "app" and "TV FACTS END" in after:
            e1, e2 = (
                running_entry(L.get("running"), app_id),
                running_entry(A.get("running"), app_id),
            )
            if not e2:
                bad.append("gone from sam's running list after the keys (crashed)")
            elif e1 and str(e1.get("processid")) != str(e2.get("processid")):
                bad.append(f"respawned (pid {e1.get('processid')} -> {e2.get('processid')})")
            if row.get("type") == "web" and L.get("pid.wam") != A.get("pid.wam"):
                bad.append(f"WebAppMgr restarted ({L.get('pid.wam')} -> {A.get('pid.wam')})")
        if L.get("pid.lsm") != A.get("pid.lsm"):
            bad.append(f"the compositor restarted ({L.get('pid.lsm')} -> {A.get('pid.lsm')})")
        ok, why = shot_ok(img, row)
        if not ok:
            bad.append(why)
    if kind == "key":
        if "TV FACTS END" not in close or in_front(C, None, kind):
            bad.append("still shown after HOME again")
    elif row.get("stays"):
        # the Home of webOS 4.5 on answers closeByAppId and stays up (the expected table's "stays")
        e0, e1 = answer(C.get("close_before", "")), running_entry(C.get("running"), app_id)
        if "TV FACTS END" not in close or answer(C.get("close", "")).get("returnValue") is not True:
            bad.append(f"closeByAppId failed: {C.get('close', '')[:120]}")
        elif not e1:
            bad.append(
                "gone after closeByAppId, where the firmware keeps it up ("
                + row["stays"]["source"]
                + ")"
            )
        elif str(e0.get("processid")) != str(e1.get("processid")):
            bad.append(
                f"respawned at closeByAppId (pid {e0.get('processid')} -> {e1.get('processid')})"
            )
    elif "TV FACTS END" not in close or C.get("gone_wait") == "none":
        bad.append(
            f"still running in the same process after closeByAppId: {C.get('close', '')[:120]}"
        )
    seen = set().union(*(crashes(x) for x in (L, A, C)))
    new = seen - (crashes(L) if before is None else set(before))
    mine, known = app_crashes(row, role, lane, target, (L, A, C), before)
    if mine:
        bad.append(f"crash reports {', '.join(mine)}")
    others = sorted(new - set(mine) - set(known))
    if bad:
        return (
            check,
            "FAIL",
            f"{name}: "
            + "; ".join(bad)
            + (f" (other crash reports meanwhile: {', '.join(others)})" if others else ""),
        )
    if terms:
        wait = row["eula"].get("wait")
        return (
            check,
            "PASS",
            f"{row['eula'].get('app', name)}: the terms first, {name} ({row['eula']['source']}, "
            "not agreed on this set): "
            f"in front after {L.get('front_wait')} s, still after the keys, same process; "
            + (
                f"looked at after its {wait['s']} s download timeout ({wait['source']}); "
                if wait
                else ""
            )
            + f"{shot_ok(img, row)[1]}; closed in {C.get('gone_wait')} s",
        )
    back = running_entry(C.get("running"), app_id) if kind == "app" else None
    how = (
        f"in front after {L.get('front_wait')} s, still after the keys, same process; "
        f"{shot_ok(img, row)[1]}; "
        if lane == "graphics"
        else f"running after {L.get('front_wait')} s, still after the pause, same pid; "
    )
    if row.get("stays"):
        return (
            check,
            "PASS",
            f"{name}: {how}stays up after closeByAppId, same pid ({row['stays']['source']})",
        )
    return (
        check,
        "PASS",
        f"{name}: {how}"
        + (
            "hidden by HOME"
            if kind == "key"
            else f"closed in {C.get('gone_wait')} s"
            + (f", back as pid {back.get('processid')} (the base app)" if back else "")
        )
        + (f" (other crash reports meanwhile: {', '.join(others)})" if others else "")
        + known_note(known),
    )


def judge_install(text, app_id=TEST_APP):
    """(app.install, PASS/FAIL, why): dev/install reached "installed" and sam knows the app."""
    f = parse(text)
    st = re.findall(r'"state": *"([^"]*)"', f.get("install", ""))
    info = answer(f.get("appinfo", ""))
    ok = "installed" in st and info.get("returnValue") is True
    return (
        "app.install",
        "PASS" if ok else "FAIL",
        f"dev/install {' -> '.join(dict.fromkeys(st)) or f.get('install', '')[:160]!s}"
        f" (developer mode {f.get('devmode_enabled', '?')}); "
        + (
            "the app manager never listed the app"
            + f" ({f.get('appinfo.wait', '?')} s after installed); getAppInfo "
            if f.get("app_listed") == "never"
            else "getAppInfo " + (f"after {f['appinfo.wait']} s " if f.get("appinfo.wait") else "")
        )
        + ("has it" if info.get("returnValue") is True else error_of(info, f.get("appinfo", ""))),
    )


def image_facts(path, pat=None):
    """What a screenshot shows, for the judges: its size, the share of pixels not black, and for
    each patch of the test app's pattern and for its background (the gaps between patches) the
    median colour and the share of samples within DRAW_TOL of each mode's colour."""
    from PIL import Image

    try:
        im = Image.open(path).convert("RGB")
    except OSError as e:
        return dict(error=str(e))
    pat = pat or pattern()
    W, H = im.size
    px = im.load()
    small = im.resize((160, 90))
    sp = list(small.getdata())
    nonblack = sum(1 for p in sp if max(p) > NONBLACK_LEVEL) / len(sp)

    def samples(rect, n=12):
        x, y, w, h = rect
        return [
            px[
                min(W - 1, int((x + w * (0.2 + 0.6 * i / (n - 1))) * W)),
                min(H - 1, int((y + h * (0.2 + 0.6 * j / (n - 1))) * H)),
            ]
            for i in range(n)
            for j in range(n)
        ]

    def near(p, c):
        return all(abs(p[k] - c[k]) <= DRAW_TOL for k in range(3))

    def median(ps):
        return [sorted(p[k] for p in ps)[len(ps) // 2] for k in range(3)]

    out = dict(size=[W, H], nonblack=round(nonblack, 4), patches={}, bg={})
    for p in pat["patches"]:
        ss = samples(p["rect"])
        out["patches"][p["name"]] = dict(
            median=median(ss), match=round(sum(near(q, p["rgb"]) for q in ss) / len(ss), 3)
        )
    # the background: the bands above, between and below the patch rows, and the columns between
    gaps = [
        (0.0, 0.0, 1.0, 0.1),
        (0.0, 0.43, 1.0, 0.14),
        (0.0, 0.9, 1.0, 0.1),
        (0.31, 0.12, 0.07, 0.76),
        (0.62, 0.12, 0.07, 0.76),
    ]
    bs = [q for g in gaps for q in samples(g, 8)]
    for mode, c in pat["modes"].items():
        out["bg"][mode] = round(sum(near(q, c) for q in bs) / len(bs), 3)
    out["bg_median"] = median(bs)
    every = [q for g in ((0, 0, 1, 1),) for q in samples(g, 16)]
    out["nowebgl"] = round(sum(near(q, pat["nowebgl"]) for q in every) / len(every), 3)
    out["splash"] = round(
        sum(all(abs(q[k] - SPLASH_RGB[k]) <= SPLASH_TOL for k in range(3)) for q in every)
        / len(every),
        3,
    )
    return out


def is_splash(img):
    """Whether a screenshot's facts (image_facts) show the launch splash, not the app."""
    return bool(img) and "error" not in img and img.get("splash", 0) >= DRAW_MIN


def wait_shown(grab, limit=DRAW_SHOWN_LIMIT, clock=None, sleep=None):
    """The screenshot (image_facts) of the first grab() that no longer shows the launch splash,
    grabbed again until limit s have passed (clock: time.monotonic, sleep: time.sleep); the last
    one where the splash stays, with its "never_shown" set to limit. An error or None ends the
    wait: there is nothing to look at again."""
    import time

    clock, sleep = clock or time.monotonic, sleep or time.sleep
    start = clock()
    while True:
        img = grab()
        if not is_splash(img):
            return img
        if clock() - start >= limit:
            img["never_shown"] = limit
            return img
        sleep(1)


def judge_draw(mode, img, pat=None):
    """(draw.MODE, PASS/FAIL, why) of the test app's screenshot in mode (canvas, webgl): every
    patch and the mode's background where the pattern puts them."""
    check = f"draw.{mode}"
    if not img or "error" in img:
        return check, "FAIL", f"no screenshot ({(img or {}).get('error', 'none')})"
    pat = pat or pattern()
    if img.get("never_shown") or is_splash(img):
        return (
            check,
            "FAIL",
            "app never shown on the display: still the launch splash "
            f"{list(SPLASH_RGB)} after {img.get('never_shown', 0):g} s",
        )
    if mode == "webgl" and img.get("nowebgl", 0) >= DRAW_MIN:
        return (
            check,
            "FAIL",
            "the page found no WebGL context (it filled the window with PATTERN.nowebgl)",
        )
    if img["nonblack"] < NONBLACK_MIN:
        return (
            check,
            "FAIL",
            f"the screen is black ({img['nonblack'] * 100:.1f} % of pixels over {NONBLACK_LEVEL})",
        )
    bad = [
        f"{n} median {v['median']} ({v['match'] * 100:.0f} % match)"
        for n, v in img["patches"].items()
        if v["match"] < DRAW_MIN
    ]
    bg = img["bg"].get(mode, 0)
    if bg < DRAW_MIN:
        bad.append(
            f"background median {img['bg_median']} ({bg * 100:.0f} % match {pat['modes'][mode]})"
        )
    if bad:
        return check, "FAIL", f"{img['size'][0]}x{img['size'][1]}: " + "; ".join(bad)
    return (
        check,
        "PASS",
        (
            f"{img['size'][0]}x{img['size'][1]}: {len(img['patches'])} patches and the background "
            f"within {DRAW_TOL} (worst patch {min(v['match'] for v in img['patches'].values()) * 100:.0f} %"
            f", background {bg * 100:.0f} %)"
        ),
    )


# --- histogram ---

HISTOGRAM_HEADLESS = "headless: no front end composes the picture the histogram counts"


def histogram_plan(row, lane="graphics", state=None):
    """(the firmware's vtCaptureTestSuite or None, items, mode) of the histogram step, by its state
    (state: the target's histogram CapState; None: unknown) and the expected table's histogram row
    (tv-expect-gen.py histogram_of). mode "run" (works), "try" (unknown or unimplemented: run as a
    gap), "skip" (unsupported, SKIP citing its evidence), "gap" (not run: the table says the
    firmware has no working calls, record unsupported) or "not run" (headless: the composed picture
    needs a front end, outside the lane; no items). The table and the state must agree: works where
    it says absent, or unsupported where it says present, FAILs."""
    c = state
    st = c.state if c is not None else "unknown"
    h = (row or {}).get("histogram") or {}
    if st == "unsupported" and h.get("present") is not True:
        return None, [("histogram.calls", "SKIP", f"histogram: {state_words(c)}")], "skip"
    if lane != "graphics":
        return None, [], "not run"
    if not h:
        return (
            None,
            [
                (
                    "histogram.calls",
                    "FAIL",
                    "the expected table has no histogram row: tv-expect-gen.py --table histogram",
                )
            ],
            "run",
        )
    source = h.get("source", "")
    if h.get("present") is False:
        if st == "works":
            why = f"histogram works, but the expected table says absent ({source})"
            return None, [("histogram.calls", "FAIL", why)], "run"
        why = f"the expected table says absent ({source}): record unsupported"
        return None, [("histogram.calls", "GAP", why)], "gap"
    if st == "unsupported":
        why = f"histogram is unsupported, but the expected table says present ({source})"
        return None, [("histogram.calls", "FAIL", why)], "run"
    if not h.get("suite"):
        why = f"no vtCaptureTestSuite to run them in: {source}"
        return (
            None,
            [("histogram.calls", "FAIL" if st == "works" else "GAP", why)],
            ("run" if st == "works" else "gap"),
        )
    return h["suite"], [], "run" if st == "works" else "try"


def judge_histogram(text, pat=None):
    """The histogram step's checks (vthist.judge) on PATTERN.histogram, and no crash report from the
    probe's run (histogram.crash)."""
    import sys

    sys.path.insert(0, HERE)
    import vthist  # noqa: E402

    pat = pat or pattern()
    items = vthist.judge(text, pat["histogram"])
    f = parse(text)
    before = set(f.get("crashes_before", "").split())
    new = [c for c in f.get("crashes", "").split() if c not in before]
    items.append(
        ("histogram.crash", "FAIL", f"crash reports: {' '.join(new)}")
        if new
        else ("histogram.crash", "PASS", "no crash report from the run")
    )
    if f.get("vt_devmode_after") == "yes" and f.get("vt_devmode") == "made":
        items.append(("histogram.cleanup", "FAIL", "vt_devmode, made for the run, is still there"))
    return items


# --- capture-screen and capture-vt ---

# The size both capture steps ask for: small, 16:9, even (tv.capture rounds to even and keeps
# 16:9; captureservice and video60 take any even size up to the screen's)
CAPTURE_SIZE = (320, 180)
# The screenshot API by release: tvservice's tv.capture up to goldilocks2 (afro to W19P), then
# captureservice (screen-capture-webos, jhericurl on). Each: (service, method of the composed
# screen, format). The two name the blended screen differently (tv.capture's SCREEN is OSD over
# video, captureservice's BLENDED the same through libvtcapture); tv.capture takes its formats in
# any case (docs/research/tvservice-api-contracts.md, "tv.capture"), captureservice's own table
# names them in lower case
CAPTURESERVICE_FROM = "jhericurl"
SCREEN_APIS = {
    "tv.capture": ("com.webos.service.tv.capture", "SCREEN", "BMP"),
    "capture": ("com.webos.service.capture", "BLENDED", "bmp"),
}
# the executable whose luna role allows libvtcapture's client names (hist-probe.c, vt-probe.c)
VT_SUITE = "/usr/bin/vtCaptureTestSuite"
# libvtcapture's calls in the order vt-probe.c makes them (the firmware's vtCaptureTestSuite's)
VT_CALLS = (
    "create",
    "init",
    "preprocess",
    "capability",
    "plane",
    "process",
    "buff",
    "stop",
    "postprocess",
    "finalize",
    "release",
)
CAPTURE_HEADLESS = "headless: no front end composes the picture a capture reads"


def screen_api(target):
    """The target's screenshot API (SCREEN_APIS' key) by its release, None for a release outside
    webOS (NetCast, SimpleSmart: no capture service)."""
    t = _targets()
    p = t.by_name(target)
    release = p[1] if p else target.split("-", 1)[-1]
    if release not in t.WEBOS_ORDER:
        return None
    order = list(t.WEBOS_ORDER)
    return "capture" if order.index(release) >= order.index(CAPTURESERVICE_FROM) else "tv.capture"


def capture_plan(key, lane="graphics", state=None):
    """(items, mode) of a capture step (key: capture.screen or capture.vt) by its state (None:
    unknown): "skip" (unsupported: SKIP citing its evidence), "not run" (headless: the picture
    needs a front end; no items), "run" (works) or "try" (unknown, unimplemented: run as a gap)."""
    c = state
    st = c.state if c is not None else "unknown"
    if st == "unsupported":
        return [(f"{key}.blended", "SKIP", f"{key}: {state_words(c)}")], "skip"
    if lane != "graphics":
        return [], "not run"
    return [], "run" if st == "works" else "try"


def new_crashes(f):
    """The crash reports a step's facts (tv.sh: crashes_before, crashes) end with and began without."""
    before = set(f.get("crashes_before", "").split())
    return [c for c in f.get("crashes", "").split() if c not in before]


def crash_item(check, f):
    new = new_crashes(f)
    if new:
        return check, "FAIL", f"crash reports: {' '.join(new)}"
    return check, "PASS", "no crash report from the run"


def picture_item(check, img, what, pat=None):
    """check's (PASS/FAIL, why) of a captured picture (image_facts) against the test app's canvas
    pattern, as the draw step judges its screenshot (judge_draw), and of its size (CAPTURE_SIZE)."""
    if not img or "error" in img:
        return check, "FAIL", f"{what}: no picture ({(img or {}).get('error', 'none')})"
    if tuple(img["size"]) != CAPTURE_SIZE:
        got, want = "x".join(map(str, img["size"])), "x".join(map(str, CAPTURE_SIZE))
        return check, "FAIL", f"{what}: {got}, not the {want} asked"
    _, status, why = judge_draw("canvas", img, pat)
    return check, status, f"{what}: {why}"


def judge_capture_screen(text, img, api, pat=None):
    """The capture-screen step's checks: the screenshot API's (SCREEN_APIS[api]) one-shot of the
    composed screen while the test app shows its canvas pattern answers true, its file is the size
    asked and shows the pattern (capture.screen.blended); no crash report from the call
    (capture.screen.crash)."""
    svc, method, fmt = SCREEN_APIS[api]
    f = parse(text)
    what = f"{svc.removeprefix('com.webos.service.')} {method} {fmt}"
    raw = f.get("answer", "")
    ans = answer(raw)
    check = "capture.screen.blended"
    if "TV FACTS END" not in text:
        item = (check, "FAIL", f"the step did not end: {text.strip()[-160:]}")
    elif ans.get("returnValue") is not True:
        item = (check, "FAIL", f"{what}: {raw[:200] or 'no answer'}")
    else:
        item = picture_item(check, img, what, pat)
        took = f.get("took_ms")
        if took:
            item = (item[0], item[1], f"{item[2]}; answered in {took} ms")
    return [item, crash_item("capture.screen.crash", f)]


def vt_calls_item(text):
    """capture.vt.calls of a capture-vt run's facts: every call of VT_CALLS returned 0, else the
    first that did not (or that the probe never reached)."""
    f = parse(text)
    if "TV FACTS END" not in text:
        return "capture.vt.calls", "FAIL", f"the step did not end: {text.strip()[-160:]}"
    if f.get("suite") == "absent":
        return "capture.vt.calls", "FAIL", f"no {VT_SUITE} to run the calls in"
    said = [(c, f.get(f"vt.{c}")) for c in VT_CALLS]
    bad = next(((c, v) for c, v in said if v is None or v.split()[0] != "0"), None)
    tries = f" after {f['tries']} runs" if f.get("tries", "1") != "1" else ""
    if bad and bad[1] is None:
        ran = [c for c, v in said if v is not None]
        why = f"no vt.{bad[0]} line (the probe's last call: {ran[-1] if ran else 'none'})"
        why += f", probe_rc={f.get('probe_rc', '?')}{tries}"
        if f.get("error"):
            why += f": {f['error'][:160]}"
        return "capture.vt.calls", "FAIL", why
    if bad:
        return "capture.vt.calls", "FAIL", f"vtCapture_{bad[0]} returned {bad[1].split()[0]}{tries}"
    plane = f.get("vt.plane", "").split(None, 1)[1:] or ["?"]  # stride=... plane=...
    return (
        "capture.vt.calls",
        "PASS",
        f"{len(VT_CALLS)} calls returned 0 (location {f.get('vt.dump', '?').split()[0]}); "
        f"plane {plane[0]}; frame {f.get('vt.frame', '?')}",
    )


def vt_no_blended(f):
    """Whether the probe's library cannot select the blended location (1.0.0-29 and -38: their
    preprocess takes 0 to 2 and keeps 2, video, for 3): the probe then asked video."""
    dump = f.get("vt.dump", "").split()
    return dump[:1] == ["2"] and "no-initEx" in dump


def judge_capture_vt(text, img, pat=None, video=None):
    """The capture-vt step's checks: libvtcapture's frame calls (vt-probe.c, in VT_CALLS' order)
    all return 0 (capture.vt.calls), the frame is the size asked and shows the test app's canvas
    pattern (capture.vt.blended, the probe's frame made RGB on the VM host: vt_image); no crash
    report from the run (capture.vt.crash). Where the library cannot select the blended location
    (vt_no_blended), video: (facts, codes) of the run on the video location while the test app
    plays a clip (vt_codes): the calls of that run, and one of the clip's QR codes read from its
    frame (capture.vt.video); without it, capture.vt.blended says it cannot be checked."""
    f = parse(text)
    if vt_no_blended(f) and video is not None:
        vtext, codes = video
        vf = parse(vtext)
        items = [vt_calls_item(vtext)]
        if codes is None:
            items.append(("capture.vt.video", "FAIL", "no frame: the calls failed"))
        else:
            items.append(video_item(codes))
        both = dict(crashes_before=f.get("crashes_before", ""), crashes=vf.get("crashes", ""))
        items.append(crash_item("capture.vt.crash", both))
        return items
    items = [vt_calls_item(text)]
    if vt_no_blended(f):
        items.append(
            (
                "capture.vt.blended",
                "FAIL",
                "libvtcapture before 1.0.0-56 has no blended location (its preprocess keeps 2, "
                "video, for 3) and the step played no video: not checkable here; "
                + "; ".join(f"{n} {s}" for n, s, _ in items),
            )
        )
    elif img is not None:
        # the frame is judged wherever the probe wrote one: a teardown call's failure is the
        # calls item's
        items.append(picture_item("capture.vt.blended", img, "libvtcapture's blended frame", pat))
    else:
        items.append(("capture.vt.blended", "FAIL", "no frame: the calls failed"))
    items.append(crash_item("capture.vt.crash", f))
    return items


def video_item(codes):
    """capture.vt.video of vt_codes' facts: one of the clip's QR codes (mediacode) on the frame."""
    check = "capture.vt.video"
    if not codes or "error" in codes:
        return check, "FAIL", f"no frame: {(codes or {}).get('error', 'none')}"
    size = "x".join(map(str, codes.get("size", [])))
    if not codes.get("codes"):
        return (
            check,
            "FAIL",
            f"{size}: no QR code of the clip on the video location's frame "
            f"({codes.get('nonblack', 0) * 100:.0f} % of it not black)",
        )
    stream, frame = codes["codes"][0][:2]
    return check, "PASS", f"{size}: the clip's QR code read, stream {stream} frame {frame}"


def yuv_to_rgb(data, w, h, fmt):
    """A PIL RGB image of a semi-planar frame as vt-probe.c writes it (packed, no stride): the Y
    plane, then the interleaved Cb, Cr plane, NV12 (4:2:0) or NV16 (4:2:2), BT.601 limited range
    (video60's conversion, lgemu capture.c lgemu_capture_to_yc)."""
    from PIL import Image

    rows = h // 2 if fmt == "nv12" else h
    need = w * h + w * rows
    if len(data) < need:
        raise ValueError(f"{len(data)} bytes, a {w}x{h} {fmt} frame is {need}")
    y, c = data[: w * h], data[w * h : need]
    out = bytearray(w * h * 3)
    for j in range(h):
        crow = (j // 2 if fmt == "nv12" else j) * w
        for i in range(w):
            k = crow + (i & ~1)
            yy = 1.164 * (y[j * w + i] - 16)
            cb, cr = c[k] - 128, c[k + 1] - 128
            o = (j * w + i) * 3
            out[o] = max(0, min(255, round(yy + 1.596 * cr)))
            out[o + 1] = max(0, min(255, round(yy - 0.392 * cb - 0.813 * cr)))
            out[o + 2] = max(0, min(255, round(yy + 2.017 * cb)))
    return Image.frombytes("RGB", (w, h), bytes(out))


def vt_image(raw, w, h, fmt):
    """image_facts of the probe's frame (yuv_to_rgb), kept beside it as RAW.png."""
    try:
        with open(raw, "rb") as f:
            im = yuv_to_rgb(f.read(), int(w), int(h), fmt)
    except (OSError, ValueError) as e:
        return dict(error=str(e))
    png = os.path.splitext(raw)[0] + ".png"
    im.save(png)
    return image_facts(png)


def vt_codes(raw, w, h, fmt):
    """The video location's frame (vt_image's RAW.png): its size, the share not black, and the
    clip's QR codes on it ([[stream, frame]], mediacode.read_qr, zbarimg)."""
    img = vt_image(raw, w, h, fmt)
    if "error" in img:
        return img
    mc = _mediacode()
    png = os.path.splitext(raw)[0] + ".png"
    try:
        read = mc.read_qr([png])
    except (mc.Error, OSError) as e:
        return dict(error=f"zbarimg: {e}")
    return dict(
        size=img["size"], nonblack=img["nonblack"], codes=[list(c[:2]) for c in read.get(png, [])]
    )


# --- gles ---

GLES_HOSTS = os.path.join(REGRESS, "gles-hosts.toml")
# What Mesa's compute_version_es2 (src/mesa/main/version.c) wants for ES 3.2 beyond ES 3.1, by the
# names an ES context lists (src/mesa/main/extensions_table.h); image, atomic counter and SSBO
# support are core ES 3.1 and have no name here
ES32_EXTENSIONS = (
    "GL_EXT_color_buffer_float",
    "GL_KHR_blend_equation_advanced",
    "GL_KHR_robustness",
    "GL_KHR_texture_compression_astc_ldr",
    "GL_OES_copy_image",
    "GL_OES_draw_buffers_indexed",
    "GL_OES_draw_elements_base_vertex",
    "GL_OES_geometry_shader",
    "GL_OES_primitive_bounding_box",
    "GL_OES_sample_variables",
    "GL_OES_tessellation_shader",
    "GL_OES_texture_buffer",
    "GL_OES_texture_cube_map_array",
    "GL_OES_texture_stencil8",
)
GLES_LEVELS = ("2.0", "3.0", "3.1", "3.2")


def gles_hosts(path=GLES_HOSTS):
    """{host GL_RENDERER: (ES version, source)} of the measured table."""
    import tomllib

    with open(path, "rb") as f:
        rows = tomllib.load(f).get("host", [])
    return {h["renderer"]: (h["es"], h["source"]) for h in rows}


def _level(v):
    return tuple(int(x) for x in v.split("."))


def gles_facts(text):
    """The gles step's facts: the cap (the TV's version), each request's answer, the highest
    context's GL_VERSION level, renderer (and the host's in it) and extensions."""
    f = dict(cap=None, requests={}, level=None, renderer=None, host=None, extensions=None)
    for line in text.splitlines():
        m = re.match(r"^cap=(\S*)", line)
        if m:
            f["cap"] = m.group(1) or None
        m = re.match(r"^request (\d\.\d): (.*)$", line)
        if m:
            f["requests"][m.group(1)] = m.group(2)
            v = re.search(r'GL_VERSION "OpenGL ES (\d)\.(\d)', m.group(2))
            if v and (f["level"] is None or _level(f["level"]) < (int(v[1]), int(v[2]))):
                f["level"] = f"{v[1]}.{v[2]}"
        m = re.match(r"^renderer: (.*)$", line)
        if m:
            f["renderer"] = m.group(1).strip()
            h = re.match(r"^virgl \((.*)\)$", f["renderer"])
            f["host"] = h.group(1) if h else f["renderer"]
        m = re.match(r"^extensions: (.*)$", line)
        if m:
            f["extensions"] = m.group(1).split()
    return f


def judge_gles(text, launch="", hosts=None, claim=None):
    """[(check, PASS/FAIL/SKIP, why)] of the gles step: gles.renderer-log (the launch log's "gl
    renderer:" line names one), gles.cap (no context above the TV's version) and gles.host (the
    level min(TV, host) where the host's renderer has a measured level in gles-hosts.toml; SKIP
    with the numbers where it has none). claim, the target's gles claim: the TV's version the gl
    layer must give as its cap (gles.claim), and the level the lane expects is min(claim, host)."""
    hosts = gles_hosts() if hosts is None else hosts
    items = []
    m = re.search(r"gl renderer: (.*?)\s*$", launch, re.M)
    if not m:
        items.append(("gles.renderer-log", "FAIL", 'the launch log has no "gl renderer:" line'))
    elif m.group(1).startswith(("unknown", "not probed")):
        items.append(("gles.renderer-log", "FAIL", f"gl renderer: {m.group(1)}"))
    else:
        items.append(("gles.renderer-log", "PASS", f"gl renderer: {m.group(1)}"))
    f = gles_facts(text)
    if f["level"] is None:
        tail = "; ".join(ln for ln in text.splitlines() if ln.strip())[-200:]
        items.append(("gles.cap", "FAIL", f"gles-version made no ES context: {tail}"))
        return items
    cap = f["cap"]
    if cap not in GLES_LEVELS:
        items.append(("gles.cap", "FAIL", f"the gl layer's gles-version is {cap!r}, not a version"))
        return items
    if claim is not None:
        items.append(
            (
                "gles.claim",
                "PASS" if cap == claim else "FAIL",
                f"the gles state works with ES {claim}; the gl layer's TV version is {cap}",
            )
        )
    above = [
        r
        for r in f["requests"]
        if _level(r) > _level(cap) and not f["requests"][r].startswith("refused")
    ]
    if _level(f["level"]) > _level(cap) or above:
        items.append(
            (
                "gles.cap",
                "FAIL",
                f"ES {f['level']} over the TV's {cap}"
                + (f"; {', '.join(above)} made" if above else ""),
            )
        )
    else:
        items.append(("gles.cap", "PASS", f"ES {f['level']}, the TV's {cap} at most"))
    exts = set(f["extensions"] or ())
    missing = [e for e in ES32_EXTENSIONS if e not in exts]
    facts = (
        f"guest ES {f['level']} (TV {cap}) on {f['host']!r}; for ES 3.2 Mesa lacks "
        + (" ".join(e[3:] for e in missing) if missing else "nothing")
        + f"; {len(exts)} extensions"
    )
    if f["host"] not in hosts:
        items.append(("gles.host", "SKIP", f"no measured level for this host: {facts}"))
        return items
    es, source = hosts[f["host"]]
    want = min(cap, es, key=_level)
    items.append(
        (
            "gles.host",
            "PASS" if f["level"] == want else "FAIL",
            f"{facts}; expected ES {want} (host {es}: {source})",
        )
    )
    return items


# --- capability lanes (tuner, soundbar, mic) ---

CAPABILITY_STEPS = ("tuner", "soundbar", "mic")
LANE_TITLES = {"tuner": "a tuner", "soundbar": "a sound bar connection", "mic": "a microphone"}
# the lanes that get the rootssh layer added to the run's
ROOT_LANES = ("tuner",)


def _targets():
    sys.path.insert(0, os.path.join(TOP, "host", "core"))
    from beanjar.firmware import targets

    return targets


def lane_wiring(target):
    """{step: the buses or True/False} of what the target's board is wired for in each capability
    lane (capability.wired: dtv_soc, lgemu's cec=1 and earc=1, Soc.mic_wired); soundbar is the list
    of buses it is wired for."""
    sys.path.insert(0, os.path.join(TOP, "host", "core"))
    from beanjar.firmware import capability

    t = _targets()
    p = t.by_name(target) or tuple(target.split("-", 1))
    return {
        "tuner": capability.wired(p, "tuner"),
        "soundbar": [b for b in ("cec", "earc") if capability.wired(p, f"soundbar.{b}")],
        "mic": capability.wired(p, "mic"),
    }


def lane_states(target):
    """{key: CapState} of every capability of the target (targets.capability_states): its file's
    [capabilities], unknown where it writes none."""
    t = _targets()
    return t.capability_states(t.by_name(target))


def state_words(c):
    """A person's words for a CapState (targets.state_text)."""
    return _targets().state_text(c)


def tuner_key(states, broadcast):
    """The tuner's state key on a board of standard broadcast: tuner.<broadcast>, or where the board
    names none the best of its standards' (works, unknown, unimplemented, unsupported)."""
    if broadcast:
        return f"tuner.{broadcast}"
    rank = ("works", "unknown", "unimplemented", "unsupported")
    keys = [k for k in states if k.startswith("tuner.")]
    return min(keys, key=lambda k: rank.index(states[k].state))


GAP_HINT = "--try-gaps runs it"


def key_plan(key, c, has, try_gaps, presented, target, title):
    """(mode, why) of one capability key of state c (CapState): "run" (works: a failure is a
    regression), "skip" (unsupported, or the board is not wired: has false), "try" (run as a gap,
    its failure a GAP) or "gap" (not run). presented: a presentation lane (tuner, a sound bar bus,
    mic), whose unknown and unimplemented states run only with try_gaps; a default-run lane's run as
    a gap anyway."""
    if not has:
        return "skip", f"{target}'s board has no {title} of ours"
    if c.state == "works":
        return "run", f"{key}: works"
    if c.state == "unsupported":
        return "skip", f"{key}: {state_words(c)}"
    if try_gaps or not presented:
        return "try", f"{key}: {state_words(c)}; run as a gap"
    return "gap", f"{key}: {state_words(c)}; {GAP_HINT}"


def lane_plan(step, target, states, wired, try_gaps=False, broadcast=None):
    """What the lane of step does on target: (mode, buses, why, keys). mode "run" (works: a failure
    is a regression), "try" (run as a gap: its FAIL is a GAP), "gap" (a gap not run) or "skip"; why
    says so. keys: {state key: (mode, why)} of the lane (tuner.<broadcast>, mic; a sound bar's
    soundbar.<bus>, one each); buses, a sound bar's buses to run (else None). The lane's mode is the
    first of run, try, gap, skip that one of its keys has."""
    if step == "soundbar":
        keys = {
            f"soundbar.{b}": key_plan(
                f"soundbar.{b}",
                states[f"soundbar.{b}"],
                b in wired["soundbar"],
                try_gaps,
                True,
                target,
                f"{b.upper() if b == 'cec' else 'eARC'} sound bar connection",
            )
            for b in ("cec", "earc")
        }
        buses = [k.split(".", 1)[1] for k, (m, _) in keys.items() if m in ("run", "try")]
    else:
        key = tuner_key(states, broadcast) if step == "tuner" else step
        keys = {
            key: key_plan(
                key, states[key], wired[step], try_gaps, True, target, LANE_TITLES[step][2:]
            )
        }
        buses = None
    order = ("run", "try", "gap", "skip")
    mode = min((m for m, _ in keys.values()), key=order.index)
    why = "; ".join(w for m, w in keys.values() if m == mode)
    return mode, buses, why, keys


def needs_root(target, states, wired, try_gaps=False, steps=None):
    """True where the tuner lane of the target runs (ROOT_LANES): any of its tuner.* works, or with
    try_gaps on a board wired for the tuner."""
    if steps is not None and not any(s in steps for s in ROOT_LANES):
        return False
    if not wired["tuner"]:
        return False
    return try_gaps or any(c.state == "works" for k, c in states.items() if k.startswith("tuner."))


def instance_command(layers=None, display=None, broadcast=None):
    """tests/regress/instance.py's command line (its LAYERS and DISPLAY_BACKEND, those the VM started
    with, if given; BROADCAST, the board's standard the run chose, "" for none: its vm.toml's
    firmware.broadcast, which the tuner commands read, follows it; None leaves vm.toml's)."""
    return (
        (f"LAYERS={layers} " if layers else "")
        + (f"DISPLAY_BACKEND={display} " if display else "")
        + (f"BROADCAST={broadcast} " if broadcast is not None else "")
        + "python3 tests/regress/instance.py"
    )


def check_command(script, args=(), env=(), limit=None, layers=None, display=None, broadcast=None):
    """The shell command that runs a hand-run check (tests/regress/tuner/run-scan.py, ...) on the
    VM host against the instance's VM. tests/regress/instance.py prints the instance's library and
    VM name (runtime/development.py locations); the check gets BEANJAR_LIBRARY, and BEANJAR, the
    checkout's own CLI (tests/regress/beanjar), in its own environment only, never the runner's
    (locations would nest development-<hash>), and the VM's name first on its command line.
    limit: seconds, after which the check is ended on the VM host (status 124; an ssh that gives
    up would leave it running). layers, display: the LAYERS and DISPLAY_BACKEND the VM was started
    with, and broadcast, the board's standard the run chose (instance_command), which instance.py
    puts into its vm.toml."""
    import shlex

    extra = "".join(f"{k}={shlex.quote(v)} " for k, v in env)
    if limit:
        extra += f"timeout -k 10 {int(limit)} "
    return (
        f"IV=$({instance_command(layers, display, broadcast)}) && "
        'BEANJAR_LIBRARY="${IV%% *}" BEANJAR="$PWD/tests/regress/beanjar" '
        f'{extra}python3 {shlex.quote(script)} "${{IV#* }}"'
        + "".join(" " + shlex.quote(str(x)) for x in args)
    )


def judge_check(name, rc, text):
    """(check, PASS/FAIL/SKIP, why) of a hand-run check's exit status and output: PASS only when it
    exited 0 and its last line starts with PASS, SKIP when it exited 0 and its last line starts
    with SKIP (it could not look at what it is for, and says why); why is that last line (a
    timeout, 124, says so)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    last = lines[-1] if lines else ""
    if rc == 124:
        return name, "FAIL", f"timed out; last line: {last[:200]}"
    if rc == 0 and last.startswith("PASS"):
        return name, "PASS", last[:200]
    if rc == 0 and last.startswith("SKIP"):
        return name, "SKIP", last[:300]
    return name, "FAIL", f"status {rc}: {last[:300] or 'no output'}"


def judge_lane(items, mode, c=None):
    """The lane's items as the run reports them: as they are where it runs ("run": its state works);
    run as a gap ("try") a FAIL is a GAP, nothing regressed, and every why says the state (c, a
    CapState): "gap (not checked yet): ..."."""
    if mode != "try":
        return list(items)
    head = f"gap ({state_words(c)})" if c is not None else "gap"
    return [(n, "GAP" if s == "FAIL" else s, f"{head}: {w}") for n, s, w in items]


# The media steps' items by the API each judges (the target's media.<api> states): audio.* the audio step's,
# web.* the web step's (<video> and Media Source: web), smp.* the SMP app's, ndl.<api> one of
# the direct APIs' (NDL_APIS); app.install and ndl.direct (no API to play through) belong
# to none and always count as they are.
def media_api(item):
    """The media API of a media step's item name (targets.MEDIA_APIS), None for one of no API."""
    head, _, rest = item.partition(".")
    if head in ("audio", "smp"):
        return head
    if head == "web":
        return "web" if rest.split(".")[0] in ("file", "mse") else None
    if head == "ndl" and rest in dict(NDL_APIS):
        return rest
    return None


def judge_apps(items, states, terms=()):
    """The apps step's items as the run reports them: an input app's (NO_SIGNAL_ROLES) where the
    target's photo state is unimplemented runs as a gap, its FAIL a GAP: its no-signal screen is the
    photo screensaver, which our stand-in cannot draw; not one whose terms screen came up in its
    place (terms: those roles, terms_first). Unknown leaves it as it is (most releases draw a "No
    Signal" text without the photo path); everything else as it is."""
    c = states.get("photo")
    if c is None or c.state != "unimplemented":
        return list(items)
    gaps = {f"app.{r}" for r in NO_SIGNAL_ROLES if r not in terms}
    return [judge_lane([it], "try", c)[0] if it[0] in gaps else it for it in items]


def judge_media(items, states):
    """The media step's items as the run reports them: an API whose state (states: lane_states)
    works keeps its FAIL (a regression); one that is unknown or unimplemented runs as a gap, its
    FAIL a GAP (judge_lane's "try"); unsupported stays as it is. Items of no API are left as they are."""
    out = []
    for it in items:
        api = media_api(it[0])
        c = states.get(f"media.{api}") if api else None
        if c is None or c.state in ("works", "unsupported"):
            out.append(it)
        else:
            out.append(judge_lane([it], "try", c)[0])
    return out


def media_gaps(items, states):
    """{media.<api>: its items} of the APIs a media step ran as gaps (unknown or unimplemented),
    each with an item that ran (not only SKIPs)."""
    out = {}
    for it in items:
        api = media_api(it[0])
        key = f"media.{api}" if api else None
        if key and states.get(key) and states[key].state in ("unknown", "unimplemented"):
            out.setdefault(key, []).append(it)
    # an API the firmware has not (all its items SKIP) did not run
    return {k: its for k, its in out.items() if any(s != "SKIP" for _, s, _ in its)}


def expect_capability(row, key):
    """(present, source) of a capability key (targets.CAPABILITY_KEYS) by the expected table's row
    (load_expect): capture.histogram its histogram row; media.audio the audio API; media.web the web step's
    H.264 cases (<video> or Media Source); media.smp the smp row; the direct APIs the ndl row's.
    present is None where the row does not say (another key, or no such row)."""
    row = row or {}

    def one(e):
        return (e.get("present"), e.get("source", "")) if isinstance(e, dict) else (None, "")

    if key == "capture.histogram":
        return one(row.get("histogram"))
    if key == "media.audio":
        return one((row.get("audio") or {}).get("api"))
    if key == "media.web":
        cases = [one((row.get("web") or {}).get(c)) for c in ("file.h264", "mse.h264")]
        said = [c for c in cases if c[0] is not None]
        if not said:
            return None, ""
        if any(p for p, _ in said):
            return True, next(src for p, src in said if p)
        return False, "; ".join(src for _, src in said)
    if key == "media.smp":
        return one(row.get("smp"))
    if key.startswith("media."):
        return one((row.get("ndl") or {}).get(key.split(".", 1)[1]))
    return None, ""


def media_verdict(items):
    """FAIL if any item failed, else GAP if a gap's did, else PASS (verdict)."""
    return verdict(items)


# --- gaps ---

GAP_ISSUES = os.path.join(TOP, "tests", "unit", "gaps", "gap-issues.toml")


def gap_issues(path=GAP_ISSUES):
    """{target: {key: issue URL}} of the private gap-issues file, {} where it is not there (a public
    tree has none)."""
    import tomllib

    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except OSError:
        return {}


def gap_entry(target, key, c, items=None, issues=None):
    """A Gaps entry of a key run as a gap (items: its judged items) or not run (None): {"capability",
    "state", "reason", "issue", "ran", "outcome", "why"}; outcome "not run", "passed" (record
    works) or "failed"."""
    issue = (issues or {}).get(target, {}).get(key)
    entry = dict(capability=key, state=c.state, reason=c.reason, issue=issue, ran=items is not None)
    if items is None:
        entry.update(outcome="not run", why=GAP_HINT)
    else:
        bad = [w for _, s, w in items if s in ("GAP", "FAIL")]
        if bad:
            entry.update(outcome="failed", why=bad[0][:300])
        else:
            entry.update(outcome="passed", why="record works in its target file")
    return entry


def gap_line(target, e):
    """summary.txt's Gaps line of an entry (gap_entry), in a person's words."""
    t = _targets()
    said = t.STATE_TEXT[e["state"]] + (
        f": {e['issue'] or e['reason']}" if e["issue"] or e["reason"] else ""
    )
    outcome = {"not run": "not run", "passed": "passed: record works", "failed": "failed"}[
        e["outcome"]
    ]
    tail = f"{e['why']}" if e["outcome"] != "passed" else ""
    return f"  {target} {e['capability']}: {said}; {outcome}" + (f": {tail}" if tail else "")


# --- audio ---

# The audio step's tones (tests/regress/audio/check-audio.py --make-tone, played in the guest): each phase its
# own frequency, so the recording tells them apart however the guest's timing falls; level -12 dBFS
# the phases with a tone: the set's volume, after AUDIO_STEPS volumeDown, muted; then unmuted and
# AUDIO_STEPS volumeUp put the set back, with no tone (the steps after this one play at its volume)
AUDIO_PHASES = (("native", 1000), ("down", 750), ("muted", 1250))
AUDIO_SECONDS = 2.0
AUDIO_LEVEL = -12
WEBAUDIO_HZ = 660  # tvapp's {"mode":"audio"}: its WebAudio oscillator
# at the native phase's volume, through ALSA: aplay to pcm_output's own PCM (hw:0,6, PulseAudio
# bypassed: our sound driver)
ALSA_TONES = (("hw", 1125),)
AUDIO_STEPS = 5  # volumeDown presses, then as many volumeUp
AUDIO_WINDOW = 2048  # frames per analysis window (46 ms at 44.1 kHz)
AUDIO_FLOOR = -90.0  # dBFS: a quieter window is silence
AUDIO_PURE = 0.8  # share of a window's energy in its tone, to count as that tone
AUDIO_MIN_DROP = 1.0  # dB: AUDIO_STEPS presses of volumeDown must lower the level by
AUDIO_RESTORE_TOL = 0.5  # dB: the WebAudio tone at the first level's plus its row's, within twice


def _goertzel(x, k_hz, rate):
    w = 2 * math.pi * k_hz / rate
    c = 2 * math.cos(w)
    s1 = s2 = 0.0
    for v in x:
        s1, s2 = v + c * s1 - s2, s1
    return (s1 * s1 + s2 * s2 - c * s1 * s2) * 2 / len(x) ** 2


def tone_facts(path, freqs):
    """What a recording (QEMU's wavcapture, 44100 Hz s16 stereo) holds of each frequency: per
    AUDIO_WINDOW window, the loudest channel's level and which of freqs carries AUDIO_PURE of its
    energy; per frequency the seconds of windows it held and their median level (dBFS)."""
    import struct
    import wave

    try:
        with wave.open(path, "rb") as w:
            rate, ch, width, n = (
                w.getframerate(),
                w.getnchannels(),
                w.getsampwidth(),
                w.getnframes(),
            )
            data = w.readframes(n)
    except (OSError, EOFError, wave.Error) as e:
        return dict(error=f"{path}: {e}")
    if width != 2:
        return dict(error=f"{path}: {8 * width}-bit, not s16")
    n = len(data) // (2 * ch)
    s = struct.unpack(f"<{n * ch}h", data[: n * ch * 2])
    out = dict(
        rate=rate, channels=ch, seconds=round(n / rate, 3), tones={}, other=0.0, peak_dbfs=None
    )
    levels = {f: [] for f in freqs}
    other, peak = 0, -math.inf
    for i in range(0, n - AUDIO_WINDOW + 1, AUDIO_WINDOW):
        chans = [s[(i * ch) + c : (i + AUDIO_WINDOW) * ch : ch] for c in range(ch)]
        x = max(chans, key=lambda c: sum(v * v for v in c))
        ms = sum(v * v for v in x) / len(x)
        db = 10 * math.log10(ms) - 20 * math.log10(32768) if ms > 0 else -math.inf
        if db < AUDIO_FLOOR:
            continue
        peak = max(peak, db)
        powers = {f: _goertzel(x, f, rate) for f in freqs}
        f = max(powers, key=powers.get)
        if powers[f] >= AUDIO_PURE * ms:
            levels[f].append(db)
        else:
            other += 1
    for f, ls in levels.items():
        ls.sort()
        out["tones"][str(f)] = dict(
            seconds=round(len(ls) * AUDIO_WINDOW / rate, 3),
            dbfs=round(ls[len(ls) // 2], 2) if ls else None,
        )
    out["other"] = round(other * AUDIO_WINDOW / rate, 3)
    out["peak_dbfs"] = round(peak, 2) if peak > -math.inf else None
    return out


AUDIO_SERVICE = "luna://com.webos.audio"  # LG's Audio API (setMuted, volumeUp, volumeDown)
# webOS 5 on: audiod's master volume, which its root getVolume does not answer (the scenario's)
AUDIO_MASTER = "luna://com.webos.service.audio/master/getVolume"


def volume_of(answer_):
    """(volume, muted) of a getVolume answer: the root one's volume and muted, or master/getVolume's
    volumeStatus (volume, muteStatus)."""
    s = answer_.get("volumeStatus")
    if isinstance(s, dict):
        return s.get("volume"), s.get("muteStatus")
    return answer_.get("volume"), answer_.get("muted")


def _tone(tf, hz):
    t = (tf or {}).get("tones", {}).get(str(hz)) or {}
    return t.get("seconds") or 0.0, t.get("dbfs")


def _heard(tf, hz):
    """Whether a phase's tone is in the recording: at least half its length."""
    sec, db = _tone(tf, hz)
    return sec >= AUDIO_SECONDS / 2 and db is not None


def player_tones(tf, f):
    """tone_facts of the card's recording (full scale: the guest's card applies no volume) as a
    player that follows the TV's volume plays it (host/viewer/core/sound-status.c, follow): each
    phase's tone at the gain lgemu.ko reported while it played (tv.sh's sound.NAME, its
    /dev/lgemu-sound line, the one the players read from sound-status), silence at gain 0 (muted or
    level 0) or below AUDIO_FLOOR. A phase without the line stays as recorded (no volume known)."""
    if not tf or "error" in tf:
        return tf
    out = dict(tf, tones=dict(tf.get("tones", {})))
    for name, hz in AUDIO_PHASES + ALSA_TONES:
        status = sound_status((f.get(f"sound.{name}") or "") + "\n")
        t = out["tones"].get(str(hz))
        if status is None or not t:
            continue
        gain = status[0]
        db = t.get("dbfs")
        if db is not None and gain > 0 and db + gain_db(gain) >= AUDIO_FLOOR:
            out["tones"][str(hz)] = dict(t, dbfs=round(db + gain_db(gain), 2))
        else:
            out["tones"][str(hz)] = dict(seconds=0.0, dbfs=None)
    return out


def judge_audio(facts, web, row, lane="graphics"):
    """The audio step's checks. facts: (tv.sh audio's output, tone_facts of its recording), None
    where the firmware has no Audio API (row's api); web: (the test app's launch facts, tone_facts
    of the WebAudio recording), None headless. row: the expected table's audio. The levels are
    judged as a player following the TV's volume plays them (player_tones)."""
    items, phases = [], dict(AUDIO_PHASES)
    api = row.get("api") or {}
    checks = ("audio.native", "audio.volumeDown", "audio.muted", "audio.alsa-hw")
    if facts is None:
        why = f"SKIP: {api.get('source', 'no Audio API')}"
        return [(c, "SKIP", why) for c in checks] + (
            [] if web is None else judge_webaudio(web, row)
        )
    text, card = facts
    f = parse(text)
    tf = player_tones(card, f)
    if not tf or "error" in tf:
        err = (tf or {}).get("error", "no recording")
        return [(c, "FAIL", f"no recording: {err}") for c in checks] + (
            [] if web is None else judge_webaudio(web, row)
        )
    vols = {k: answer(f.get(f"vol.{k}")) for k in phases}

    def level(name):
        sec, db = _tone(tf, phases[name])
        return f"{db:.2f} dBFS for {sec:.2f} s" if db is not None else "not heard"

    def played(name):
        v = f.get(f"play.{name}", "")
        return v.endswith("rc=0"), v

    ok, how = played("native")
    if not ok:
        items.append(
            (
                "audio.native",
                "FAIL",
                f"paplay: {how[:160] or 'no answer'} (pulse {f.get('pulse') or 'not running'}, "
                f"sinks {f.get('sinks', '')[:80]})",
            )
        )
    elif not _heard(tf, phases["native"]):
        items.append(
            (
                "audio.native",
                "FAIL",
                f"{phases['native']} Hz {level('native')} in the recording "
                f"(pulse {f.get('pulse') or 'not running'}, default sink {f.get('default_sink')})",
            )
        )
    else:
        items.append(
            (
                "audio.native",
                "PASS",
                f"paplay's {phases['native']} Hz at {level('native')}, volume "
                f"{volume_of(vols['native'])[0]}"
                + "".join(f"; {n}" for n in [dout_note(f, "after")] if n),
            )
        )
    v = {k: volume_of(vols[k])[0] for k in phases}
    setters = [k for k in f if re.fullmatch(r"(down|up)\.\d+|warm\.(down|up)|mute|unmute", k)]
    refused = [f"{k} {f[k][:80]}" for k in setters if answer(f[k]).get("returnValue") is not True]
    if refused:
        items.append(("audio.calls", "FAIL", "; ".join(refused)[:240]))
    n0, n1 = _tone(tf, phases["native"])[1], _tone(tf, phases["down"])[1]
    if n0 is None or not _heard(tf, phases["down"]):
        items.append(
            (
                "audio.volumeDown",
                "FAIL",
                f"native {level('native')}, after {AUDIO_STEPS} volumeDown {level('down')}",
            )
        )
    else:
        drop = n0 - n1
        items.append(
            (
                "audio.volumeDown",
                "PASS" if drop >= AUDIO_MIN_DROP else "FAIL",
                f"{AUDIO_STEPS} volumeDown ({v['native']} -> {v['down']}): {drop:.2f} dB lower "
                f"(at least {AUDIO_MIN_DROP})",
            )
        )
    sec, db = _tone(tf, phases["muted"])
    items.append(
        (
            "audio.muted",
            "PASS" if sec < 0.1 else "FAIL",
            f"muted: silence (no {phases['muted']} Hz above {AUDIO_FLOOR:g} dBFS)"
            if sec < 0.1
            else f"muted, the tone still plays: {db} dBFS for {sec:.2f} s",
        )
    )
    items += judge_alsa(f, tf, row)
    if web is not None:
        # the WebAudio tone as recorded, at the native tone's TV volume (put back): both at full
        # scale, so the player's gain cancels
        items += judge_webaudio(web, row, _tone(card, phases["native"])[1])
    return items


def judge_alsa(f, tf, row):
    """audio.alsa-hw: aplay's tone straight to pcm_output's hw PCM, heard (PulseAudio's volume
    model bypassed, so not compared). SKIP where row's alsa_hw has the route absent, citing it; FAIL
    where the row is missing."""
    hz = dict(ALSA_TONES)
    items = []
    for check, name, key in (("audio.alsa-hw", "hw", "alsa_hw"),):
        exp = row.get(key)
        if not exp:
            items.append((check, "FAIL", f"the expected table's audio has no {key} row"))
            continue
        if exp.get("present") is not True:
            items.append((check, "SKIP", exp.get("source", f"no {key}")))
            continue
        v = f.get(f"play.{name}", "")
        sec, db = _tone(tf, hz[name])
        dev = exp.get("device")
        if not v.endswith("rc=0"):
            wait = f", after {f.get('hw.suspend_wait')} s waiting for pcm_output's suspend"
            items.append((check, "FAIL", f"aplay -D {dev}: {v[:160] or 'not run'}{wait}"))
        elif not _heard(tf, hz[name]):
            items.append(
                (
                    check,
                    "FAIL",
                    f"aplay -D {dev} returned 0, its {hz[name]} Hz "
                    f"{'not heard' if db is None else f'only {sec:.2f} s'} in the recording",
                )
            )
        else:
            items.append(
                (check, "PASS", f"aplay -D {dev}: {hz[name]} Hz at {db:.2f} dBFS for {sec:.2f} s")
            )
    return items


def judge_webaudio(web, row, native=None):
    """audio.webaudio: the test app's WebAudio oscillator in the recording, at the native tone's
    level plus the row's level_db (the same -12 dBFS peak at the same master volume, on a sink whose
    policy volume the firmware sets: W21P's pfeedback; within AUDIO_RESTORE_TOL * 2) where that was
    heard; or SKIP where the firmware's web engine has no WebAudio (row's webaudio, with
    its evidence)."""
    wa = row.get("webaudio") or {}
    if wa.get("present") is False:
        return [("audio.webaudio", "SKIP", wa.get("source", "no WebAudio"))]
    launch, tf = web
    if not tf or "error" in tf:
        return [("audio.webaudio", "FAIL", f"no recording: {(tf or {}).get('error', 'none')}")]
    sec, db = _tone(tf, WEBAUDIO_HZ)
    if launch and ("front_wait=none" in launch or "TV FACTS END" not in launch):
        return [("audio.webaudio", "FAIL", not_in_front(launch))]
    if _heard(tf, WEBAUDIO_HZ):
        how = (
            f"the test app's WebAudio {WEBAUDIO_HZ} Hz at {db:.2f} dBFS on the card (before the "
            f"TV's volume) for {sec:.2f} s"
        )
        if native is None:
            return [("audio.webaudio", "PASS", how)]
        # the stream's own PulseAudio volume where the firmware gives its stream type one (row's
        # webaudio level_db, with its evidence)
        want = wa.get("level_db", 0.0)
        ok = abs(db - native - want) <= 2 * AUDIO_RESTORE_TOL
        return [
            (
                "audio.webaudio",
                "PASS" if ok else "FAIL",
                f"{how}, {db - native:+.2f} dB from paplay's tone on the card (expected {want:+.2f}, within "
                f"{2 * AUDIO_RESTORE_TOL:g})",
            )
        ]
    log = parse(launch or "").get("console", "")
    return [
        (
            "audio.webaudio",
            "FAIL",
            f"{WEBAUDIO_HZ} Hz for {sec:.2f} s in the recording (peak "
            f"{tf.get('peak_dbfs')} dBFS); the page logged: {log[:160] or 'nothing'}",
        )
    ]


# --- verdicts ---

# rtk.ko's stand-in secure-store TA (guest/kernel/modules/rtk/tee-ta.c): LG's sstore UUID, the same in
# W19P's, W20L's and W21P's libkadaptor
SSTORE_UUID = "a1bc890f-21dc-f54b-9745-d6f6a0e768f6"
RTK_TAS = os.path.join(TOP, "guest", "kernel", "modules", "rtk", "tee-ta.c")


def stand_in_tas(path=RTK_TAS):
    """{UUID: name} of the TAs rtk.ko stands in for, read from its table (tee-ta.c's tas[]): the
    ones whose sessions open, where every other UUID is TEEC_ERROR_ITEM_NOT_FOUND."""
    with open(path) as f:
        text = f.read()
    tas = {}
    for name, body in re.findall(r'\.name\s*=\s*"([^"]+)",\s*\.uuid\s*=\s*\{([^}]*)\}', text):
        b = bytes(int(x, 0) for x in body.replace(",", " ").split())
        if len(b) != 16:
            raise ValueError(f"{path}: TA {name}: a UUID of {len(b)} bytes")
        u = b.hex()
        tas[f"{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}"] = name
    return tas


TEEC_SUCCESS, ITEM_NOT_FOUND, NOT_SUPPORTED, MAC_INVALID = 0, 0xFFFF0008, 0xFFFF000A, 0xFFFF3071
TEEC_ORIGIN_TEE = 3
TEE_LIB = re.compile(r"/lib/lib[^/]*\.so[.0-9]*$")
# what tests/regress/tee/tee-probe passes (its constants)
PROBE = dict(
    clearkey=b"tee-probe clear key",
    key=b"tee-probe protected key",
    inputs=b"tee-probe inputs",
    header=(1, 12),
    hmac=b"tee-probe hmac data",
    hmac_p2=b"\x5a" * 32,
    hmac_sub=4,
    newdata=b"tee-probe new",
    newdata_value=7,
    image=4096,
)


def tee_plan(row, target, fw=None):
    """(the guest path of the firmware's libteec, the TAs' UUIDs) from the target's expected row's tee
    (tv-expect-gen.py tee_of), or None where the firmware has no TEE client (the step SKIPs). fw:
    the firmware's name, whose paks (a firmware line's own, ATSC's bsppart-atsc.pak) the client's
    pak is looked up among; ValueError naming the pak and path where the table names a client in
    a pak the target does not attach."""
    import sys

    sys.path.insert(0, os.path.join(TOP, "host", "core"))
    from beanjar.firmware import probe, targets  # noqa: E402

    tee = row.get("tee") or {}
    libs = [c for c in tee.get("clients", []) if TEE_LIB.search(c)]
    if not libs:
        return None
    pak, _, path = libs[0].partition(":")
    p = targets.by_name(target)
    fw_dir = probe.find_firmware(fw) if fw else None
    paks = targets.paks(p, fw_dir)
    pk = next((x for x in paks if x.file + ".pak" == pak), None)
    if pk is None:
        raise ValueError(
            f"the table's TEE client {path} is in {pak}, which {target}'s VM"
            f"{' of ' + fw if fw else ''} does not attach (its paks: "
            f"{', '.join(x.file + '.pak' for x in paks)})"
        )
    for low in targets.release(p, fw_dir).pak_lowers:
        if low.serial == pk.serial and path.startswith(f"/{low.subdir}/"):
            path = path[len(low.subdir) + 1 :]
    if pk.mount not in ("/", None):
        path = pk.mount.rstrip("/") + path
    return path, tee.get("tas", [])


def _words(v):
    """The numbers of a probe answer ("0x0 75", "0 75"), or [] if it is not one."""
    try:
        return [int(w, 0) for w in v.split()]
    except ValueError:
        return []


def _hex(v):
    try:
        return bytes.fromhex(v)
    except ValueError:
        return None


def judge_tee(text, row, huk=None):
    """The tee step's checks of tv.sh tee's facts (tee_plan's row; huk: the VM's identity/tee-huk,
    hex). Each answer is the one rtk.ko's stand-in gives by design, its outputs those
    tests/regress/lib/teeref.py makes from the HUK (so made from nothing but the VM's own key)."""
    import teeref

    tee = row.get("tee") or {}
    if not [c for c in tee.get("clients", []) if TEE_LIB.search(c)]:
        return [
            (
                "tee",
                "SKIP",
                tee.get("source") or "no tee row in the expected table (run tv-expect-gen.py)",
            )
        ]
    f = parse(text, r"[A-Za-z0-9_.-]+")  # open.UUID
    if tee.get("node") is False:
        return judge_tee_no_node(f, text, tee)
    if tee.get("node_tas") is False:
        return judge_tee_no_ta(f, text, tee)
    items = []

    def check(name, ok, why_ok, why_bad):
        items.append((f"tee.{name}", "PASS" if ok else "FAIL", why_ok if ok else why_bad))

    def code(name, want, what):
        v = f.get(f"sstore.{name}")
        got = _words(v or "")
        check(
            name,
            bool(got) and got[0] == want,
            f"{what}: {want:#x}",
            f"{what}: wanted {want:#x}, got {v if v is not None else 'nothing'}",
        )
        return got

    check(
        "device",
        f.get("tee_dev") == "char",
        "/dev/tee0 is a character device (rtk.ko tee=1)",
        f"/dev/tee0: {f.get('tee_dev', 'not looked at')}",
    )
    if "lib" not in f or not f["lib"].startswith("/"):
        check(
            "client",
            False,
            "",
            f"tee-probe could not use the firmware's libteec: {f.get('lib', text.strip()[-200:])}",
        )
        return items
    if f.get("tee_dev") != "char":
        # the firmware has a TEE client and the VM no TEE: every answer after is the same failure
        # (the client's own TEEC_ERROR_GENERIC), so the device's FAIL stands for them
        return items
    v = _words(f.get(f"open.{SSTORE_UUID}", ""))
    check(
        "open.sstore",
        v[:1] == [TEEC_SUCCESS],
        "the secure-store TA's session opens",
        f"open of {SSTORE_UUID}: {f.get(f'open.{SSTORE_UUID}', 'no answer')}",
    )
    stood_in = stand_in_tas()
    for ta in tee.get("tas", []):
        v = _words(f.get(f"open.{ta}", ""))
        if ta == SSTORE_UUID:
            continue  # open.sstore above
        if ta in stood_in:
            check(
                f"open.{stood_in[ta]}",
                v[:1] == [TEEC_SUCCESS],
                f"rtk.ko's stand-in {stood_in[ta]} TA's session opens",
                f"open of {ta}: {f.get(f'open.{ta}', 'no answer')}",
            )
            continue
        check(
            f"open.{ta}",
            v == [ITEM_NOT_FOUND, TEEC_ORIGIN_TEE],
            "the firmware's TA has no stand-in: TEEC_ERROR_ITEM_NOT_FOUND from the TEE, by design (its "
            "clients take it as they took no TEE)",
            f"open: {f.get(f'open.{ta}', 'no answer')}",
        )
    key = bytes.fromhex(huk) if huk else None

    def derived(name, ok_fn, what):
        if key is None:
            check(name, False, "", "the VM's identity/tee-huk could not be read")
            return
        try:
            ok = ok_fn()
        except KeyError as e:
            check(name, False, "", f"{what}: tee-probe printed no {e.args[0]}")
            return
        except (TypeError, ValueError):
            ok = False
        check(name, ok, f"{what}, from the VM's own HUK", f"{what}: not what the VM's HUK gives")

    code("checkvalid", TEEC_SUCCESS, "CheckValid (0x200)")
    v = code("reencrypt", TEEC_SUCCESS, "ReEncrypt at init (0x4)")
    check(
        "reencrypt.roundtrip",
        f.get("sstore.reencrypt.roundtrip") == "ok",
        "ReEncrypt keeps the store",
        "ReEncrypt changed the store",
    )
    v = code("newdata", TEEC_SUCCESS, "MakeNewSecureData (0x800)")
    derived(
        "newdata.out",
        lambda: (
            _hex(f["sstore.newdata.out"])
            == teeref.new_data(key, PROBE["newdata_value"], PROBE["newdata"])
        ),
        "MakeNewSecureData's container",
    )
    for cmd in (0x1619, 0x400, 0x401, 0x10000):
        code(
            f"unsupported.{cmd:#x}",
            NOT_SUPPORTED,
            f"command {cmd:#x}, not modelled (RPMB, DRM key, MFi)",
        )
    for name, data, cmds in (
        ("clearkey", PROBE["clearkey"], "MakeClearKey 0x203, 0x206, 0x204"),
        ("key", PROBE["key"], "MakeKey 0x201, 0x205, 0x202"),
    ):
        if name == "key":
            v = code("key.probe", TEEC_SUCCESS, "MakeKey's length probe")
            check(
                "key.probe.size",
                v[1:] == [len(data) + teeref.BLOB_EXTRA],
                "the length probe gets the blob's size",
                f"length probe: {f.get('sstore.key.probe')}",
            )
        v = code(name, TEEC_SUCCESS, cmds.split(",")[0])
        check(
            f"{name}.size",
            v[1:] == [len(data) + teeref.BLOB_EXTRA],
            "the blob is the data + 176 bytes, as LG's",
            f"size: {f.get('sstore.' + name)}",
        )
        derived(
            f"{name}.blob",
            lambda: teeref.unwrap(key, _hex(f[f"sstore.{name}.blob"])) == data,
            "the blob opens to the data",
        )
        v = code(f"{name}.len", TEEC_SUCCESS, "the length command")
        check(
            f"{name}.len.value",
            v[1:] == [len(data)],
            "the data's length",
            f"length: {f.get(f'sstore.{name}.len')}",
        )
        code(f"{name}.get", TEEC_SUCCESS, "the get command")
        check(
            f"{name}.roundtrip",
            f.get(f"sstore.{name}.roundtrip") == "ok",
            f"{cmds}: the data back",
            "not the data back",
        )
        code(f"{name}.altered", MAC_INVALID, "an altered blob")
    header = struct_header(PROBE["header"], len(PROBE["inputs"]))
    code("cipher.encrypt", TEEC_SUCCESS, "Encryption (0x2)")
    derived(
        "cipher.enc",
        lambda: (
            _hex(f["sstore.cipher.enc"])
            == teeref.cipher(key, header, PROBE["inputs"], _hex(f["sstore.cipher.data"]))
        ),
        "the ciphertext",
    )
    code("cipher.decrypt", TEEC_SUCCESS, "Decryption (0x1)")
    check(
        "cipher.roundtrip",
        f.get("sstore.cipher.roundtrip") == "ok",
        "0x2 then 0x1: the data back",
        "not the data back",
    )
    code("box.encrypt", TEEC_SUCCESS, "Encryption to a container (0x20)")
    derived(
        "box.enc",
        lambda: (
            teeref.box_open(key, header, PROBE["inputs"], _hex(f["sstore.box.enc"]))[1]
            == _hex(f["sstore.box.data"])[teeref.BOX_HEAD :]
        ),
        "the container",
    )
    code("box.decrypt", TEEC_SUCCESS, "Decryption of a container (0x40)")
    check(
        "box.roundtrip",
        f.get("sstore.box.roundtrip") == "ok",
        "0x20 then 0x40: the data back",
        "not the data back",
    )
    code("box.altered", MAC_INVALID, "an altered container")
    image = bytearray((i * 7 + 3) & 0xFF for i in range(PROBE["image"]))
    image[:2] = b"SE"
    code("storemac", TEEC_SUCCESS, "the store's MAC (0x8)")
    derived(
        "storemac.mac",
        lambda: _hex(f["sstore.storemac.mac"]) == teeref.store_mac(key, bytes(image)),
        "the store's MAC",
    )
    code("storecheck", TEEC_SUCCESS, "the store's MAC checked (0x10)")
    code("storecheck.altered", MAC_INVALID, "an altered store")
    code("hmac", TEEC_SUCCESS, "GetHMAC (0x80)")
    derived(
        "hmac.tag",
        lambda: (
            _hex(f["sstore.hmac.tag"])
            == teeref.hmac_of(key, PROBE["hmac_sub"], PROBE["hmac"], PROBE["hmac_p2"])
        ),
        "the HMAC",
    )
    code("hmaccheck", TEEC_SUCCESS, "VerifyHMAC (0x100)")
    code("hmaccheck.altered", MAC_INVALID, "VerifyHMAC of another tag")
    check(
        "probe",
        f.get("sstore.fails") == "0" and f.get("probe_sstore_rc") == "0",
        "tee-probe's round trips all held",
        f"tee-probe: fails {f.get('sstore.fails')}, exit {f.get('probe_sstore_rc')}",
    )
    crashed = f.get("tee_crashes", "").split()
    check(
        "crashes",
        "tee_crashes" in f and not crashed,
        "no crash report of a TEE client (TEEC_*, sstore) since the boot",
        f"crash reports of TEE clients: {' '.join(crashed) or 'not looked at'}",
    )
    return items


def judge_tee_no_ta(f, text, tee):
    """The tee step where the VM is expected to have /dev/tee0 with no trusted application behind it
    (the expected table's tee.node_tas is false: lgemu.ko's tee=1, where the firmware has OP-TEE's
    client and the chip no module with TAs, as MStar's LM21A family): every session the firmware's
    libteec opens answers TEEC_ERROR_ITEM_NOT_FOUND from the TEE, as a real set's TEE answers a TA
    it does not have. PASS when the device is a character device, the secure-store UUID and each of
    the firmware's TAs answer that, and no crash report names a TEE client."""
    items = []

    def check(name, ok, why_ok, why_bad):
        items.append((f"tee.{name}", "PASS" if ok else "FAIL", why_ok if ok else why_bad))

    check(
        "device",
        f.get("tee_dev") == "char",
        "/dev/tee0 is a character device: " + tee.get("node_source", "lgemu.ko tee=1"),
        f"/dev/tee0: {f.get('tee_dev', 'not looked at')}",
    )
    if "lib" not in f or not f["lib"].startswith("/"):
        check(
            "client",
            False,
            "",
            f"tee-probe could not use the firmware's libteec: {f.get('lib', text.strip()[-200:])}",
        )
        return items
    if f.get("tee_dev") != "char":
        return items
    for name, uuid in [("sstore", SSTORE_UUID)] + [(ta, ta) for ta in tee.get("tas", [])]:
        v = f.get(f"open.{uuid}", "")
        check(
            f"open.{name}",
            _words(v) == [ITEM_NOT_FOUND, TEEC_ORIGIN_TEE],
            "no TA behind the device: TEEC_ERROR_ITEM_NOT_FOUND from the TEE",
            f"open of {uuid}: {v or 'no answer'} (wanted {ITEM_NOT_FOUND:#x} {TEEC_ORIGIN_TEE})",
        )
    crashed = f.get("tee_crashes", "").split()
    check(
        "crashes",
        "tee_crashes" in f and not crashed,
        "no crash report of a TEE client (TEEC_*, sstore) since the boot",
        f"crash reports of TEE clients: {' '.join(crashed) or 'not looked at'}",
    )
    return items


def judge_tee_no_node(f, text, tee):
    """The tee step where the VM is expected to have no TEE node (the expected table's tee.node is
    false: the chip has no module with the TEE, as MStar's): the firmware's TEE client has nothing to
    open, and must fail cleanly. PASS when /dev/tee0 is absent, the client's init answers
    TEEC_ERROR_ITEM_NOT_FOUND (what libkadaptor's MstarCustomerTEEInit logs) and no crash report names a
    TEE client; the secure-store TA's answers are Realtek's stand-in's and are not judged."""
    items = []

    def check(name, ok, why_ok, why_bad):
        items.append((f"tee.{name}", "PASS" if ok else "FAIL", why_ok if ok else why_bad))

    check(
        "device",
        f.get("tee_dev") not in (None, "char"),
        "no /dev/tee0, as expected: " + tee.get("node_source", "the VM has no TEE"),
        f"/dev/tee0: {f.get('tee_dev', 'not looked at')} (the expected table says the VM has none: "
        "regenerate it if a module now makes one)",
    )
    if "lib" not in f or not f["lib"].startswith("/"):
        check(
            "client",
            False,
            "",
            f"tee-probe could not use the firmware's libteec: {f.get('lib', text.strip()[-200:])}",
        )
        return items
    v = f.get(f"open.{SSTORE_UUID}", "")
    stage, _, code = v.partition(":")
    got = _words(code)
    check(
        "init",
        stage == "init" and got[:1] == [ITEM_NOT_FOUND],
        "the firmware's TEE init finds no device and fails cleanly: TEEC_ERROR_ITEM_NOT_FOUND",
        f"the firmware's TEE init: {v or 'no answer'} (wanted init:{ITEM_NOT_FOUND:#x})",
    )
    crashed = f.get("tee_crashes", "").split()
    check(
        "crashes",
        "tee_crashes" in f and not crashed,
        "no crash report of a TEE client (TEEC_*, sstore) since the boot",
        f"crash reports of TEE clients: {' '.join(crashed) or 'not looked at'}",
    )
    return items


# --- web ---

# (case, path, the viewer's libavcodec decoder for its video or None, for its audio or None); the
# files and MIME types are tests/regress/video/make-clips.sh --web's (media/cases.js). VP9 and AV1
# with Opus in WebM are what YouTube's video on demand sends; libavcodec decodes AV1 with libdav1d.
# file.mp3 is sound alone, played by an <audio> element, as a music app streams it: no video case
# carries MP3 (on W22O queue an MP3 found no decoder among the emulator's elements, and <audio>
# said playing while nothing reached the host).
WEB_CASES = (
    ("file.h264", "file", "h264", "aac"),
    ("file.hevc", "file", "hevc", "aac"),
    ("file.vp9", "file", "vp9", None),
    ("file.mpeg2", "file", "mpeg2video", "aac"),
    ("file.vp9-opus", "file", "vp9", "opus"),
    ("file.av1", "file", "libdav1d", "opus"),
    ("mse.h264", "mse", "h264", "aac"),
    ("mse.hevc", "mse", "hevc", "aac"),
    ("mse.vp9", "mse", "vp9", None),
    ("mse.vp9-opus", "mse", "vp9", "opus"),
    ("mse.av1", "mse", "libdav1d", "opus"),
    ("file.mp3", "file", None, "mp3float"),
)
# The codecs a run may ask for (--codecs): each is its clip as a file and through MSE, where the
# table has both. The default run plays H.264 and MP3; "all" is every one of them.
WEB_CODECS = ("h264", "hevc", "vp9", "mpeg2", "vp9-opus", "av1", "mp3")
WEB_DEFAULT = ("h264", "mp3")


def web_codecs(text):
    """The codecs of a --codecs value in WEB_CODECS' order: None the default (WEB_DEFAULT),
    "all" all, else a comma-separated list of them. ValueError names what is accepted."""
    if text is None:
        return list(WEB_DEFAULT)
    names = [x.strip() for x in text.split(",") if x.strip()]
    if names == ["all"]:
        return list(WEB_CODECS)
    bad = [x for x in names if x not in WEB_CODECS]
    if bad or not names:
        raise ValueError(
            f"{', '.join(bad) or repr(text)}: one of {', '.join(WEB_CODECS)}, "
            "a comma-separated list of them, or all"
        )
    return [c for c in WEB_CODECS if c in names]


def web_case_codec(case):
    """The codec of a case name (file.h264: h264)."""
    return case.partition(".")[2]


# s of media in each clip (25 fps, 2 s GOPs; make-clips.sh --web): ten captures of the screen,
# each frame's number read from its QR code, are enough to see it play to its end
DECODE_CLIP = 10.0
DECODE_PAGE = 40  # s the page waits for "ended" before it logs its end anyway
DECODE_RECT = (
    320,
    180,
    960,
    540,
)  # the page's video element, scaled to 1920x1080 (1/6 in, half the page)
# where the page shows a clip (screen_place): make-clips.sh's 960x540, codes for 270 lines, in the
# page's video element
DECODE_WINDOW = ((960, 540), 270, DECODE_RECT)
DECODE_SHOWN = 0.75  # share of the clip's pictures the viewer must show
DECODE_SPAN = 1.5  # s: shown pts and the page's currentTime reach the clip's end within
DECODE_AUDIO_DB = -40.0  # dBFS: the recorded media audio must be louder, at the TV's unity gain
SOUND_UNITY = 65536  # sound-status gain (Q16) of the TV at full scale; the viewer core scales the media mix by it


def sound_status(text):
    """(gain, mute) of the TV's master volume from a sound-status file's text, as the viewer core
    reads it (host/viewer/core/sound-status.c): the last whole line (ending in a newline) that has
    gain=N, N capped at SOUND_UNITY; mute=1 when that line says so. None: no such line or no file
    (unity, as the core does)."""
    lines = (text or "").split("\n")[:-1]  # the last element is a partial line, or empty
    for ln in reversed(lines):
        m = re.search(r"(?:^| )gain=(\d+)(?= |$)", ln)
        if m:
            mute = re.search(r"(?:^| )mute=1(?= |$)", ln) is not None
            return min(int(m.group(1)), SOUND_UNITY), mute
    return None


def gain_db(gain):
    """The TV's gain in dB (Q16 gain; None for silence)."""
    return 20 * math.log10(gain / SOUND_UNITY) if gain > 0 else None


def judge_media_level(db, status, floor=DECODE_AUDIO_DB):
    """(ok, text) for a recorded media level db (dBFS, None for none) against floor at the TV's
    volume in status (sound_status(): (gain, mute), or None for unity). The viewer scales the media
    mix by the gain, so the level must be louder than floor + the gain in dB. Mute or gain 0 is its
    own result: the recording must then be silent, and a muted TV is no evidence of audio."""
    gain, mute = status if status else (SOUND_UNITY, False)
    if mute or gain == 0:
        if db is None or db <= AUDIO_FLOOR:
            return (
                False,
                "the TV is muted (sound-status mute=1 or gain=0): silence, no evidence of audio",
            )
        return False, f"the TV is muted (sound-status) yet {db} dBFS was recorded"
    need = floor + gain_db(gain)
    how = f"TV gain {gain}/{SOUND_UNITY} = {gain_db(gain):.1f} dB, floor {need:.1f} dBFS"
    if db is None or db < need:
        return False, f"recorded media audio {db if db is not None else '-inf'} dBFS ({how})"
    return True, f"{db} dBFS ({how})"


WEB_HEADLESS = (
    "headless: no web engine, compositor or viewer to play and show the clips (graphics only)"
)


def _ppm_region(path, rect):
    from PIL import Image

    im = Image.open(path).convert("RGB")
    w, h = im.size
    x, y, rw, rh = rect
    sx, sy = w / 1920, h / 1080
    box = (int(x * sx) + 2, int(y * sy) + 2, int((x + rw) * sx) - 2, int((y + rh) * sy) - 2)
    return list(im.crop(box).resize((64, 36)).getdata())


# The clip's picture (tests/regress/video/make-clips.sh --web): testsrc2's six bars, top to bottom, and the
# case's label in a dark box near the bottom.
TESTSRC2_BARS = ("red", "green", "yellow", "blue", "magenta", "cyan")


def _bar_of(p):
    """The testsrc2 bar a pixel is in, by its channels (None: none of them)."""
    on = tuple(v > 150 for v in p)
    off = tuple(v < 100 for v in p)
    for name, want in zip(
        TESTSRC2_BARS, ((1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1))
    ):
        if all(on[i] if want[i] else off[i] for i in range(3)):
            return name
    return None


def whole_picture(path, rect=DECODE_RECT):
    """None if the capture at path shows the whole clip picture filling rect (OSD pixels of
    1920x1080): the six bars in their order across its width, each edge of the rect inside the
    picture (no band of anything else), the label box at the bottom; else what is wrong."""
    from PIL import Image

    im = Image.open(path).convert("RGB")
    sx, sy = im.size[0] / 1920, im.size[1] / 1080
    x0, y0 = rect[0] * sx, rect[1] * sy
    w, h = rect[2] * sx, rect[3] * sy

    def at(fx, fy):
        return im.getpixel(
            (min(int(x0 + fx * w), im.size[0] - 1), min(int(y0 + fy * h), im.size[1] - 1))
        )

    def majority(points):
        names = [_bar_of(at(fx, fy)) for fx, fy in points]
        best = max(set(names), key=names.count)
        return best if names.count(best) * 2 > len(names) else None

    rows = [0.15 + i * 0.05 for i in range(12)]  # 0.15..0.70: above the label
    got = [
        majority(
            [(fx, fy) for fx in ((k + 0.35) / 6, (k + 0.5) / 6, (k + 0.65) / 6) for fy in rows]
        )
        for k in range(6)
    ]
    if got != list(TESTSRC2_BARS):
        return "bars " + ",".join(g or "?" for g in got)
    edges = {
        "left": [(0.015, fy) for fy in rows],
        "right": [(0.985, fy) for fy in rows],
        "top": [((k + 0.5) / 6, 0.02) for k in range(6)],
        "bottom": [((k + 0.5) / 6, 0.985) for k in range(6)],
    }
    for side, pts in edges.items():
        want = (
            [TESTSRC2_BARS[0]] * len(pts)
            if side == "left"
            else [TESTSRC2_BARS[5]] * len(pts)
            if side == "right"
            else list(TESTSRC2_BARS)
        )
        hits = sum(_bar_of(at(*pt)) == wnt for pt, wnt in zip(pts, want))
        if hits * 3 < len(pts) * 2:
            return f"{side} edge: {hits}/{len(pts)} of the picture"
    box = [at(0.3 + i * 0.4 / 40, fy) for i in range(41) for fy in (0.87, 0.89, 0.91, 0.93)]
    white = sum(min(p) > 190 for p in box) / len(box)
    dark = sum(max(p) < 130 for p in box) / len(box)
    if white < 0.02 or dark < 0.3:
        return f"no label box ({white:.0%} text, {dark:.0%} box)"
    return None


def _mediacode():
    sys.path.insert(0, os.path.join(TOP, "host", "core"))
    from beanjar import mediacode

    return mediacode


def screen_codes(shots):
    """{"codes": [[s, stream, frame]], "code_at": [[s, cx, cy, side, turn]], "capture": [w, h]} of
    the captures shot-<ms>.ppm (s from the first capture's start): the QR code of the clip's
    picture each one shows on screen (host/core/beanjar/mediacode.py, zbarimg), None for none;
    where it is in the capture (mediacode.code_at, captures with a code only) and the captures'
    size; or {"codes_error"} when they cannot be read."""
    mc = _mediacode()
    try:
        read = mc.read_qr(shots, where=True)
        size = list(mc.picture_size(shots[0])) if shots else None
    except (mc.Error, OSError) as e:
        return {"codes_error": str(e)}
    out, at = [], []
    for p in shots:
        ms = int(re.search(r"shot-(\d+)", os.path.basename(p)).group(1))
        c = read.get(p) or []
        out.append([ms / 1000, *c[0][:2]] if c else [ms / 1000, None, None])
        if c and c[0][2]:
            at.append([ms / 1000, *(round(v, 1) for v in c[0][2])])
    return {"codes": out, "code_at": at, "capture": size}


def sound_codes(wav):
    """{"marks": [[s, number, second]]} of the DTMF marks in the case's media audio (multimon-ng);
    {"marks_error"} when it cannot be read; {} without a recording."""
    mc = _mediacode()
    if not os.path.exists(wav) or os.path.getsize(wav) <= 44:
        return {}
    try:
        return {"marks": [list(m) for m in mc.marks(wav)]}
    except mc.Error as e:
        return {"marks_error": str(e)}


def card_facts(wav):
    """{"card_db", "card_s"} of the sound card's recording (QEMU's wavcapture, s16: audio/capture.py):
    the RMS level (dBFS, None for none) and the seconds of the samples that are not zero, as the
    media audio's wav_db and wav_s are counted; {} without a recording or in another format."""
    import struct
    import wave

    try:
        with wave.open(wav, "rb") as w:
            rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            data = w.readframes(w.getnframes())
    except (OSError, EOFError, wave.Error):
        return {}
    if width != 2:
        return {}
    n = len(data) // 2
    x = [v for v in struct.unpack(f"<{n}h", data[: n * 2]) if v]
    out = {"card_db": None, "card_s": round(len(x) / ch / rate, 2)}
    if x:
        out["card_db"] = round(
            20 * math.log10(math.sqrt(sum(v * v for v in x) / len(x)) / 32768), 1
        )
    return out


def main_rects(log):
    """The viewer log's MAIN video windows in order, [x, y, w, h, shown, stream_w, stream_h] each
    (host/viewer/core/video.c describe: "video:   MAIN SHOWN ... window=x,y WxH ... stream=WxH@")."""
    return [
        [int(m.group(i)) for i in (2, 3, 4, 5)]
        + [bool(m.group(1)), int(m.group(6)), int(m.group(7))]
        for m in re.finditer(
            r"^video:\s+MAIN( SHOWN)?\b.*? window=(-?\d+),(-?\d+) (\d+)x(\d+).*? stream=(\d+)x(\d+)@",
            log,
            re.M,
        )
    ]


def media_facts(d, rect=DECODE_RECT):
    """On the VM host: what one web case saw (d: viewer.log, media-helper.log, shot-*.ppm and
    media.wav; card.wav, the sound card, where a step recorded it): the helper decoders, each stream's last report (codec, packets, decoded, shown,
    the pts span shown, frames of audio), the end of stream per kind, caps it had no decoder for,
    the captures with a decoded picture at rect (colourful, not black, as the window is before a
    frame, not the decoding-off checkerboard),
    how many consecutive ones changed and how many show the whole clip picture filling rect
    (whole_picture; the last reason one did not), the clip's QR code each capture shows
    (screen_codes), the DTMF marks in the recorded audio (sound_codes) and its level."""
    import glob
    import struct

    out = dict(video=[], audio=[], decoders=[], no_decoder=[], eos=[], opens=[])
    try:
        with open(os.path.join(d, "viewer.log"), errors="replace") as f:
            log = f.read()
    except OSError as e:
        return dict(error=f"no viewer log: {e}")
    if not log.strip() and not card_facts(os.path.join(d, "card.wav")).get("card_s"):
        # a viewer with no audio session logs nothing when the stock playsink sends the PCM to the
        # guest's sound card instead: that recording, if it has sound, is judged below
        return dict(error="the viewer logged nothing while the case played")
    try:
        with open(os.path.join(d, "media-helper.log"), errors="replace") as f:
            helper = f.read()
    except OSError as e:
        return dict(error=f"no media helper log: {e}")
    out["main"] = main_rects(log)
    out["decoders"] = re.findall(r"media \d+: decoder (\S+) \((\w+)\)", helper)
    out["no_decoder"] = re.findall(r"media \d+: no decoder for (.*)", helper)[:4]
    out["eos"] = sorted(set(re.findall(r"media \d+: end of stream \((\w+)\)", helper)))
    out["opens"] = re.findall(r"media \d+: open (\w+) (\S+)", helper)
    out["caps"] = [c[:160] for c in re.findall(r"media \d+: caps \(\w+\) (.*)", helper)][:6]
    # one stream's presentation and decode reports join on (kind, port, session): a port is
    # reused by the next stream, of another codec too
    presentation = {}
    for m in re.finditer(
        r"present (\d+) video session=(\d+)[^:]*: received=\d+ shown=(\d+).*?pts=(-?[\d.]+)\.\.(-?[\d.]+) s",
        log,
    ):
        presentation[("video", m.group(1), m.group(2))] = dict(
            shown=int(m.group(3)), pts=[float(m.group(4)), float(m.group(5))]
        )
    for m in re.finditer(r"present (\d+) audio session=(\d+)[^:]*: frames=(\d+)", log):
        presentation[("audio", m.group(1), m.group(2))] = dict(frames=int(m.group(3)))
    last = {}
    for m in re.finditer(
        r"decode (\d+) (video|audio) session=(\d+)[^:]*: (\S+) (\S+) packets=(\d+) decoded=(\d+) dropped=\d+ errors=(\d+)",
        helper,
    ):
        port, kind, session, codec, mode = m.group(1, 2, 3, 4, 5)
        row = dict(
            codec=codec,
            mode=mode,
            packets=int(m.group(6)),
            decoded=int(m.group(7)),
            errors=int(m.group(8)),
        )
        row.update(dict(shown=0, pts=[-1, -1]) if kind == "video" else dict(frames=0))
        row.update(presentation.get((kind, port, session), {}))
        last[(kind[0], port, codec)] = row
    # the core's exit counters: windows received on video.sock and pictures drawn into them
    m = re.search(
        r"video_packets=(\d+) video_changes=\d+ video_draws=(\d+) video_pictures=(\d+)", log
    )
    out["window"] = (
        dict(packets=int(m.group(1)), draws=int(m.group(2)), pictures=int(m.group(3)))
        if m
        else None
    )
    out["video"] = [v for k, v in last.items() if k[0] == "v"]
    out["audio"] = [v for k, v in last.items() if k[0] == "a"]
    shots = sorted(glob.glob(os.path.join(d, "shot-*.ppm")))
    pics, prev, moving, whole, why = 0, None, 0, 0, None
    for p in shots:
        try:
            r = _ppm_region(p, rect)
        except (OSError, ValueError):
            continue
        n = len(r)
        colour = sum(1 for q in r if max(q) - min(q) > 80) / n
        black = sum(1 for q in r if max(q) < 12) / n
        pattern_ = (
            sum(
                1
                for q in r
                if any(
                    all(abs(q[i] - c[i]) < 6 for i in range(3))
                    for c in ((217, 217, 217), (31, 31, 102))
                )
            )
            / n
        )
        pic = colour > 0.2 and black < 0.9 and pattern_ < 0.05
        pics += pic
        if pic:
            try:
                wrong = whole_picture(p, rect)
            except (OSError, ValueError) as e:
                wrong = str(e)
            whole += wrong is None
            why = wrong or why
        if pic and prev is not None and r != prev:
            moving += 1
        prev = r if pic else None
    out.update(captures=len(shots), pictures=pics, moving=moving, whole=whole, whole_why=why)
    out.update(screen_codes(shots), **sound_codes(os.path.join(d, "media.wav")))
    # a direct media API's sound may go to the sound card rather than to the media hub (the ndl
    # step records the card as card.wav too): its marks where the media audio has none
    if out.get("marks"):
        out["heard_from"] = "media audio"
    elif os.path.exists(os.path.join(d, "card.wav")):
        card = sound_codes(os.path.join(d, "card.wav"))
        if card.get("marks"):
            out.update(card, heard_from="the sound card")
    wav = os.path.join(d, "media.wav")
    out["wav_db"], out["wav_s"] = None, 0.0
    if os.path.exists(wav):
        with open(wav, "rb") as f:
            data = f.read()[44:]
        n = len(data) // 4
        x = struct.unpack("<%df" % n, data[: n * 4])
        loud = [v for v in x if v != 0.0]
        out["wav_s"] = round(len(loud) / 2 / 48000, 2)
        if loud:
            rms = math.sqrt(sum(v * v for v in loud) / len(loud))
            out["wav_db"] = round(20 * math.log10(rms), 1) if rms > 0 else None
    out.update(card_facts(os.path.join(d, "card.wav")))
    # the TV's volume while it played (the run's sound-status, copied beside the log)
    try:
        with open(os.path.join(d, "sound-status"), errors="replace") as f:
            st = sound_status(f.read())
    except OSError:
        st = None
    out["gain"], out["mute"] = st if st else (SOUND_UNITY, False)
    # the digital output's recordings (the ndl step of a stockaudio VM), and the same measure of
    # the speakers' mix to compare them with
    digital = glob.glob(os.path.join(d, "dout-*.wav"))
    if digital:
        digital.sort(key=lambda p: int(re.search(r"dout-(\d+)-", p).group(1)))
        out["digital"] = [recording_facts(p) for p in digital]
        out["speaker"] = recording_facts(wav) if os.path.exists(wav) else None
    # an Opus layout run (the ndl step's, OPUS_RUNS): the speakers' mix and the layouts the helper says
    if os.path.exists(os.path.join(d, "opus")):
        out["speaker"] = recording_facts(wav, best=True) if os.path.exists(wav) else None
        out["opus"] = list(dict.fromkeys(re.findall(r"media \d+: Opus: (.*)", helper)))
    return out


def beacon_lines(served, token, case):
    """The page's lines of case, in its order, from the step's server log (tests/regress/http-token.py:
    REQUEST <ip> "GET /TOKEN/CASE/SEQ/LINE HTTP/1.1" 404 -), each line URL-encoded."""
    from urllib.parse import unquote

    got = {}
    pre = f"/{token}/{case}/"
    for m in re.finditer(r'"GET (\S+) HTTP', served or ""):
        path = m.group(1)
        if path.startswith(pre):
            seq, _, line = path[len(pre) :].partition("/")
            if seq.isdigit():
                got[int(seq)] = unquote(line)
    return [got[k] for k in sorted(got)]


def wav_born(path):
    """The time (epoch s) the regress's watcher (scripts/regress wav_watch) saw the viewer make its
    media WAV, from the file it wrote then; None without (the WAV was there at the mark, or never
    came). Not the WAV's own birth time: a ROCK Pi's run directory is on NFSv3, which has none."""
    try:
        with open(path) as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def slice_file(src, start, dst, since=None, born=None):
    """The part of src (the run's viewer log, the media helper's, or its media WAV, all only appended
    to) from byte start on, into dst; a WAV gets a header of its own (48 kHz float stereo) and whole
    frames. A log the helper rotated since (src shorter than start: the marked one is src.1 now) is
    src.1's part from start, then all of src. since: the epoch time of the mark; born: the file with
    the time the WAV was made (wav_born); a WAV the viewer made after the mark (it opens its media
    WAV at the first media audio, which a fresh viewer has not had) gets the silence from the mark
    to its making first, so that its time 0 is the mark's, as the captures' is."""
    try:
        with open(src, "rb") as f:
            f.seek(0, os.SEEK_END)
            rotated = not src.endswith(".wav") and f.tell() < int(start)
            f.seek(0 if rotated else max(int(start), 44 if src.endswith(".wav") else 0))
            data = f.read()
    except (OSError, ValueError):
        data, rotated = b"", False
    if rotated:
        try:
            with open(src + ".1", "rb") as f:
                f.seek(int(start))
                data = f.read() + data
        except OSError:
            pass
    if dst.endswith(".wav"):
        import struct

        data = data[: len(data) // 8 * 8]
        birth = wav_born(born) if since and born and int(start) <= 44 else None
        if birth and birth > float(since):
            data = bytes(round((birth - float(since)) * 48000) * 8) + data
        data = (
            b"RIFF"
            + struct.pack("<I", 36 + len(data))
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 3, 2, 48000, 48000 * 8, 8, 32)
            + b"data"
            + struct.pack("<I", len(data))
            + data
        )
    with open(dst, "wb") as f:
        f.write(data)


def prune_captures(d, at_ms=5000):
    """Keeps of a case's captures (shot-<ms>.ppm) only sheet.png, the one about at_ms after the
    first with a decoded picture (else after the first): the run's contact sheet (web_sheet)."""
    import glob

    from PIL import Image

    shots = sorted(glob.glob(os.path.join(d, "shot-*.ppm")))
    if not shots:
        return
    ms = [int(re.search(r"shot-(\d+)", os.path.basename(x)).group(1)) for x in shots]
    first = ms[0]
    for x, t in zip(shots, ms):
        try:
            r = _ppm_region(x, DECODE_RECT)
        except (OSError, ValueError):
            continue
        if sum(1 for q in r if max(q) - min(q) > 80) / len(r) > 0.2:
            first = t
            break
    pick = min(range(len(shots)), key=lambda i: abs(ms[i] - (first + at_ms)))
    try:
        Image.open(shots[pick]).convert("RGB").save(os.path.join(d, f"sheet-{ms[pick]:06d}.png"))
    except OSError:
        pass
    for x in shots:
        os.unlink(x)


def web_sheet(run_dir, out=None, at_ms=5000):
    """build/regress/<run>/web-sheet.png: per target and web case, the capture about at_ms
    after its first one with a decoded picture (else after its first capture), labelled
    target/case, for looking at what played. Returns the path, or None without any capture."""
    import glob

    from PIL import Image, ImageDraw

    tiles = []
    for d in sorted(glob.glob(os.path.join(run_dir, "*", "web", "*"))):
        if not os.path.isdir(d):
            continue
        kept = sorted(glob.glob(os.path.join(d, "sheet-*.png")))
        if kept:
            at_s = int(re.search(r"sheet-(\d+)", kept[0]).group(1)) / 1000
            tiles.append((f"{d.split(os.sep)[-3]} {os.path.basename(d)} @{at_s:.0f}s", kept[0]))
            continue
        shots = sorted(glob.glob(os.path.join(d, "shot-*.p?m")))
        if not shots:
            continue
        ms = [int(re.search(r"shot-(\d+)", os.path.basename(x)).group(1)) for x in shots]
        first = ms[0]
        for x, t in zip(shots, ms):
            try:
                r = _ppm_region(x, DECODE_RECT)
            except (OSError, ValueError):
                continue
            if sum(1 for q in r if max(q) - min(q) > 80) / len(r) > 0.2:
                first = t
                break
        pick = min(range(len(shots)), key=lambda i: abs(ms[i] - (first + at_ms)))
        tiles.append(
            (f"{d.split(os.sep)[-3]} {os.path.basename(d)} @{ms[pick] / 1000:.0f}s", shots[pick])
        )
    if not tiles:
        return None
    w, h, cols = 480, 270, 4
    sheet = Image.new("RGB", (cols * w, ((len(tiles) + cols - 1) // cols) * (h + 24)), (16, 16, 16))
    draw = ImageDraw.Draw(sheet)
    for i, (label, path) in enumerate(tiles):
        x, y = (i % cols) * w, (i // cols) * (h + 24)
        try:
            sheet.paste(Image.open(path).convert("RGB").resize((w, h)), (x, y + 24))
        except OSError:
            pass
        draw.text((x + 6, y + 6), label, fill=(255, 255, 255))
    out = out or os.path.join(run_dir, "web-sheet.png")
    sheet.save(out)
    return out


def web_plan(row, lane):
    """[(case, path, vcodec, acodec, expected row)] of the web step, and the SKIP items: headless
    every case; graphics those the target's web row has absent (its evidence cited)."""
    run, items = [], []
    for case, path, vc, ac in WEB_CASES:
        exp = (row or {}).get(case)
        if lane == "headless":
            items.append((f"web.{case}", "SKIP", WEB_HEADLESS))
        elif exp is None:
            run.append(
                (
                    case,
                    path,
                    vc,
                    ac,
                    dict(present=True, source="not in the expected table's web row"),
                )
            )
        elif not exp.get("present"):
            items.append((f"web.{case}", "SKIP", exp.get("source", "absent")))
        else:
            run.append((case, path, vc, ac, exp))
    return run, items


def page_facts(text):
    """The page's lines of a web case (tv.sh web-log): its events, the top currentTime, the
    end line, its MSE api and isTypeSupported/canPlayType answers, errors; the media stack's error
    lines; the crash reports."""
    lines = [ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("page=")]
    out = dict(
        lines=len(lines),
        events=[],
        errors=[],
        top=0.0,
        end=None,
        api=None,
        supported={},
        canplay={},
        media=[ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("media=")],
        sink=[ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("sink=")],
    )
    for ln in lines:
        m = re.match(r"event (\w+) t=([\d.]+)(?: code=(\d+))?", ln)
        if m:
            out["events"].append(m.group(1) + (f"({m.group(3)})" if m.group(3) else ""))
            out["top"] = max(out["top"], float(m.group(2)))
            continue
        m = re.match(r"time t=([\d.]+)", ln)
        if m:
            out["top"] = max(out["top"], float(m.group(1)))
            continue
        m = re.match(r"end (\w+) top=([\d.]+)", ln)
        if m:
            out["end"] = m.group(1)
            out["top"] = max(out["top"], float(m.group(2)))
            continue
        m = re.match(r"mse api (\S+)", ln)
        if m:
            out["api"] = m.group(1)
            continue
        m = re.match(r'(isTypeSupported|canPlayType) "(.*)" = (.*)', ln)
        if m:
            out["supported" if m.group(1) == "isTypeSupported" else "canplay"][
                m.group(2).replace('\\"', '"')
            ] = m.group(3).strip('"')
            continue
        if ln.startswith("error"):
            out["errors"].append(ln[:200])
    f = parse(text)
    out["crashes"] = f.get("crashes", "").split()
    return out


DECODE_FPS = 25
# each case's DTMF track number: its place in WEB_CASES, from 1 (make-clips.sh --web)
WEB_NUMBER = {c[0]: i + 1 for i, c in enumerate(WEB_CASES)}
SCREEN_MIN_RATE = 0.5  # share of the clip's rate the frames on screen must advance at
SCREEN_MAX_RATE = 1.5  # ... and at most: faster is a jump
SCREEN_MIN_SEEN = 0.6  # share of the clip's seconds whose picture a capture a second must read


SCREEN = (1920, 1080)  # the screen the windows are given in, level


def screen_place(media, window):
    """[why] the clip's code is not where the test's window puts it (mediacode.code_place, its
    measured tolerance), from media_facts' "code_at" and "capture": window (clip (w, h), shown
    (the lines its codes were made for), rect (x, y, w, h in SCREEN's pixels)). [] when right."""
    at, capture = media.get("code_at") or [], media.get("capture")
    if not capture:
        return ["the code's place on screen not read (no capture size)"]
    clip, shown, rect = window
    return _mediacode().code_place([a[1:5] for a in at], capture, clip, shown, rect, SCREEN)


def judge_screen(media, stream, fps, frames, shown, window=None, seek_back=False):
    """(bad, good) of the clip's QR codes in the captures of the screen (media_facts' "codes": the
    composed picture, the page or app over the video): the clip's own stream on screen, its frames
    advancing at SCREEN_MIN_RATE of fps or more, never frozen, to the clip's end (frames of them),
    where the window puts it (window: screen_place's, None not judged); shown: the pictures the
    viewer presented, the decoder's side, to tell decoded but not shown from not decoded at all.
    seek_back: the clip seeks back once (smpcheck's pause), which the frames on screen show as one
    step back; they are judged in the two runs of frames either side of it, and the picture held
    while paused (the seek's, at the second run's start) is no freeze."""
    if "codes_error" in media:
        return [f"the screen's codes not read: {media['codes_error']}"], []
    codes = media.get("codes") or []
    read = [(t, st, f) for t, st, f in codes if st]
    if not read:
        if shown:
            return [
                f"decoded, not shown: the viewer presented {shown} pictures, but no capture of the "
                f"screen has the clip's code ({len(codes)} captures: a hidden plane, a black hole "
                "or the wrong window)"
            ], []
        return [f"nothing on screen: no clip code in {len(codes)} captures, nothing presented"], []
    bad = []
    others = sorted({st for _t, st, _f in read if st != stream})
    if others:
        bad.append(f"{', '.join(others)} on screen, {stream} expected")
    mine = [(t, f) for t, st, f in read if st == stream]
    # the first picture held before playing starts and the last held after the end are no freeze (below: a
    # hold in the clip's last second too)
    cut = next((i for i in range(1, len(mine)) if mine[i][1] < mine[i - 1][1]), None)
    runs = [mine[:cut], mine[cut:]] if seek_back and cut else [mine]
    rates, frozen = [], []
    for run in runs:
        while len(run) > 1 and run[1][1] == run[0][1]:
            run.pop(0)
        while len(run) > 1 and run[-2][1] == run[-1][1]:
            run.pop()
        for (t1, f1), (t2, f2) in zip(run, run[1:]):
            if t2 > t1:
                rates.append((f2 - f1) / (t2 - t1))
                # a hold in the clip's last second is its end (the last pictures flush at the end of the
                # stream, after the clip's own time), not a freeze
                if f2 == f1 and f1 < frames - fps:
                    frozen.append(f1)
    mine = [x for run in runs for x in run]
    rate = sorted(rates)[len(rates) // 2] if rates else None
    if frozen:
        bad.append(
            f"the picture on screen froze at frame {', '.join(map(str, sorted(set(frozen))))}"
        )
    if any(r < 0 for r in rates):
        bad.append("the frames on screen went back")
    if rate is not None and rate < SCREEN_MIN_RATE * fps:
        bad.append(f"the frames on screen advance {rate:.1f} a second, the clip {fps}")
    if len(mine) < 2:
        bad.append(f"the clip's code in {len(mine)} of {len(codes)} captures: no advance seen")
    # a capture a second while it plays: the frames read must be most of those seconds, so a
    # jump from the first picture to the last, or a few pictures shown, fails
    seen, want = len({f for _t, f in mine}), SCREEN_MIN_SEEN * frames / fps
    if mine and seen < want:
        bad.append(
            f"{seen} of the clip's pictures read on screen, {want:.0f} wanted (one a second)"
        )
    if rate is not None and rate > SCREEN_MAX_RATE * fps:
        bad.append(f"the frames on screen jump {rate:.1f} a second, the clip {fps}")
    last = max((f for _t, f in mine), default=-1)
    # a capture a second: the last one within a second and the page's slack of the end
    if mine and last < frames - 1 - (DECODE_SPAN + 1) * fps:
        bad.append(f"the screen showed frames {mine[0][1]} to {last} of {frames:.0f}: not its end")
    if mine and window and not others:
        bad += screen_place(media, window)
    good = (
        [
            f"on screen frames {mine[0][1]}..{last} of {frames:.0f} in {len(mine)}/{len(codes)} "
            f"captures, {rate:.0f} a second"
        ]
        if mine and rate is not None
        else []
    )
    return bad, good


SOUND_MIN_SEEN = 0.6  # share of the clip's seconds whose DTMF mark must be heard (as the picture's)


def judge_heard(media, number, seconds, level=""):
    """(bad, good) of the DTMF marks in the case's media audio (media_facts' "marks"): the track's
    own number alone, its seconds in increasing order, SOUND_MIN_SEEN of the clip's seconds at
    least; a second misread or missed (a tone read twice, a drop-out) is no failure. level: the
    recorded level and the TV's volume (judge_media_level), said when nothing was heard."""
    if "marks_error" in media:
        return [f"the sound's marks not read: {media['marks_error']}"], []
    marks = media.get("marks") or []
    if not marks:
        return [f"no DTMF heard: the clip's sound silent, muted or not played ({level})"], []
    bad = []
    others = sorted({n for _t, n, _s in marks if n != number})
    if others:
        bad.append(f"track {number} expected, {', '.join(map(str, others))} heard")
    mine = [s for _t, n, s in marks if n == number]
    if mine != sorted(mine):
        bad.append(f"the sound's seconds heard out of order: {', '.join(map(str, mine))}")
    seen, want = len(set(mine)), SOUND_MIN_SEEN * seconds
    if seen < want:
        bad.append(f"{seen} seconds of the sound heard of {seconds:.0f}, {want:.0f} wanted")
    return bad, [f"track {number} heard, {seen} of {seconds:.0f} seconds"] if mine else []


def av_offset(media, number, fps):
    """The sound's lag behind the picture in ms (mediacode.av_offset) of the case's captures and
    marks, both counted from the case's start; the captures start up to 100 ms after the audio
    (the viewer looks at the capture switch every 100 ms), so it is that coarse. None without."""
    pics, seen = [], set()
    for t, st, f in media.get("codes") or []:
        if st and f not in seen:  # a picture held (before the start, after the end) counts once
            seen.add(f)
            pics.append((t, f))
    marks = [m for m in media.get("marks") or [] if m[1] == number]
    return _mediacode().av_offset(pics, marks, fps)


def judge_web(case, path, vcodec, acodec, exp, page, media, crashes_before=None):
    """(web.CASE, PASS/FAIL/SKIP, why) from what really happened: the page (playing, currentTime to
    the clip's end, ended unless the case's row says the firmware never ends it, no error), the viewer (the decoder of the case's codec, DECODE_SHOWN of
    the clip's pictures shown with their pts reaching its end, the video's end of stream, the audio
    decoded and recorded above DECODE_AUDIO_DB) and its captures (decoded pictures at the window,
    changing). A case of sound alone (no vcodec: <audio>) has no picture to judge: its audio's end
    of stream at the host instead, and its DTMF heard. A case the row expects not to play (its
    "plays": the firmware's own engine cannot) is a SKIP citing that when the page shows the
    expected failure (plays.page among its events, no playing, no crash report), else a FAIL."""
    check = f"web.{case}"
    # a case the firmware has that its own web engine cannot play, as a real set's cannot (the
    # expected table's "plays", with the page's sign of that failure: an event, "stalled" or
    # "error(4)"): failing that way, with no playing and no crash report, it is no regression but a
    # SKIP citing the evidence, whatever reached the viewer; any other failure, or its playing, FAILs
    plays = (exp or {}).get("plays") or {}
    plays = plays if plays.get("expected") is False else {}
    if plays:
        ev = page.get("events", [])
        crashed = [c for c in page.get("crashes", []) if c not in (crashes_before or [])]
        if plays.get("page") in ev and "playing" not in ev and not crashed:
            return (
                check,
                "SKIP",
                f"does not play, as expected (page {','.join(dict.fromkeys(ev))}): "
                f"{plays.get('source', '')}",
            )
    if not media or "error" in media:
        why = f"no viewer facts ({(media or {}).get('error', 'none')})"
        if plays:
            why = f"not the failure expected (page {plays.get('page')}): {why}"
        return check, "FAIL", why
    bad, good = [], []
    ev = page.get("events", [])
    frames = DECODE_CLIP * 25
    if not page.get("lines"):
        bad.append("the page logged nothing")
    if path == "mse" and page.get("api") in (None, "none"):
        bad.append(f"no MSE api in the engine ({page.get('api')})")
    for e in page.get("errors", [])[:2]:
        bad.append(f"page {e}")
    if any(e.startswith("error") for e in ev):
        bad.append("media error " + ",".join(e for e in ev if e.startswith("error")))
    if "playing" not in ev:
        bad.append("no playing event")
    if page.get("top", 0) < DECODE_CLIP - DECODE_SPAN:
        bad.append(f"currentTime reached {page.get('top', 0):.1f} s of {DECODE_CLIP:.0f}")
    # a stream the firmware's engine never ends (the expected table's "ended": W16R's TvRenderer without
    # an audio stream): it plays to its end, and neither "ended" nor the end of stream comes
    no_end = (exp or {}).get("ended", {}).get("expected") is False
    if "ended" not in ev and not no_end:
        bad.append("no ended event")
    vids = [v for v in media.get("video", []) if v["codec"] == vcodec]
    v = max(vids, key=lambda x: x["shown"]) if vids else None
    if not vcodec:
        if "audio" not in media.get("eos", []) and not no_end:
            bad.append("no audio end of stream at the host")
    elif not v:
        got = ", ".join(f"{x['codec']}" for x in media.get("video", [])) or "none"
        caps = "; ".join(c[:80] for c in media.get("caps", [])) or "no stream reached the host"
        bad.append(f"no {vcodec} video decoded on the host (video streams: {got}; caps: {caps})")
    else:
        span = v["pts"][1] - v["pts"][0] if v["pts"][0] >= 0 else 0
        if v["shown"] < DECODE_SHOWN * frames:
            bad.append(f"{v['shown']} of {frames:.0f} pictures shown")
        if span < DECODE_CLIP - DECODE_SPAN - 1 / 25:
            bad.append(f"shown pts span {span:.2f} s")
        if v["errors"]:
            bad.append(f"{v['errors']} decode errors")
        good.append(
            f"{vcodec} {v['mode']} {v['shown']}/{v['decoded']} shown/decoded, pts {v['pts'][0]:.2f}..{v['pts'][1]:.2f} s"
        )
        if "video" not in media.get("eos", []) and not no_end:
            bad.append("no video end of stream at the host")
    win = media.get("window")
    if vcodec and win is not None and (not win["packets"] or not win["pictures"]):
        bad.append(
            f"the viewer got {win['packets']} video window message(s) and drew {win['pictures']} picture(s) "
            f"(video.sock: another client?)"
        )
    if vcodec:
        b, g = judge_screen(media, case, DECODE_FPS, frames, v["shown"] if v else 0, DECODE_WINDOW)
        bad += b
        good += g
    # where the picture sits and that it fills the page's video rect: the code in its corner
    # cannot tell that, so the bars still do
    if vcodec and media.get("whole", 0) < 3:
        bad.append(
            f"captures: {media.get('whole', 0)} with the whole picture filling the video rect "
            f"({media.get('whole_why') or 'no picture'})"
        )
    elif vcodec:
        good.append(f"{media['whole']} whole")
    if acodec:
        # whether the clip's sound was played, not through which session: the stream's codec
        # passed through, or PCM after a decode that returned it to the guest (its own session
        # plays nothing), summed. The clip's DTMF heard in the recording is the stronger proof:
        # with marks, judge_heard decides.
        auds = media.get("audio", [])
        played = sum(x["frames"] for x in auds)
        # no helper sink played a frame (the decoder's PCM went back to the guest): a firmware
        # whose playsink picks PulseAudio sends it to the sound card (the step records it as
        # card.wav), so what the card carried counts, at its level and seconds
        on_card = played == 0 and "card_s" in media
        if on_card:
            db, heard_s = media.get("card_db"), media["card_s"]
            if not media.get("marks") and heard_s < DECODE_CLIP - 2:
                bad.append(f"{heard_s:.1f} s of audio on the sound card")
        else:
            db, heard_s = media.get("wav_db"), played / 48000
            if not auds:
                bad.append(f"no audio reached the host ({acodec} expected)")
            elif played < (DECODE_CLIP - 2) * 48000 and not media.get("marks"):
                bad.append(f"{heard_s:.1f} s of audio played")
        gain, mute = media.get("gain", SOUND_UNITY), media.get("mute", False)
        if on_card and db is not None:
            # the card plays at full scale: as a player following the TV's volume plays it
            db = round(db + gain_db(gain), 1) if gain > 0 and not mute else None
        level = judge_media_level(db, (gain, mute))
        if on_card:
            level = (level[0], level[1].replace("recorded media audio", "sound card audio"))
        # the level at the TV's volume: how loud, which the marks cannot tell; a muted TV is no
        # evidence either way (the viewer applies its volume to the recording)
        if not level[0]:
            bad.append(level[1])
        b, g = (
            ([], [])
            if mute or gain == 0
            else judge_heard(media, WEB_NUMBER[case], DECODE_CLIP, level[1])
        )
        bad += b
        if (auds or on_card) and not b and level[0]:
            sink = ", ".join(x["codec"] for x in auds) if auds else "the sound card"
            good.append(f"{acodec} {heard_s:.1f} s ({sink}), {level[1]}, " + "; ".join(g))
        offset = av_offset(media, WEB_NUMBER[case], DECODE_FPS)
        if offset is not None:
            good.append(f"A/V offset {offset} ms (the sound later when positive)")
    new = [c for c in page.get("crashes", []) if c not in (crashes_before or [])]
    if new:
        bad.append(f"crash reports: {' '.join(new)}")
    if bad:
        extra = "; ".join(page.get("media", [])[-2:])
        why = "; ".join(bad) + (f" | media log: {extra[:300]}" if extra else "")
        if plays:
            why = f"not the failure expected (page {plays.get('page')}): {why}"
        return check, "FAIL", why
    if plays:
        return (
            check,
            "FAIL",
            f"plays, but the expected table says the firmware's engine cannot "
            f"({plays.get('source', '')}): " + "; ".join(good),
        )
    if no_end:
        good.append(f"no ended by the firmware ({exp['ended'].get('source', '')[:200]})")
    return (
        check,
        "PASS",
        "; ".join(good) + f"; page {','.join(dict.fromkeys(ev))} to {page['top']:.1f} s",
    )


SMP_APP = "com.example.smpcheck"  # tests/regress/smp (smpcheck.c, app/), packed by tests/regress/smp/pack.sh
SMP_FPS = 30  # the clip pack.sh makes: 8 s of 720p30 H.264
SMP_STREAM = "smp"  # the name in its QR codes (pack.sh)
# where the app shows it (screen_place): pack.sh's 1280x720, codes for 540 lines, the whole screen
SMP_WINDOW = ((1280, 720), 540, (0, 0) + SCREEN)
SMP_READY_PER_S = 2  # FRAMEREADY callbacks a second of playing, at least (libpf polls)
SMP_SPAN = 0.5  # s: the last FRAMEREADY within this of the clip's last frame
SMP_OLD_TIMES = 3  # currentTime events of the old ABI, at least (its cadence is not known)
SMP_OLD_SPAN = 1.5  # s: the last currentTime within this of the clip's last frame
SMP_HEADLESS = "headless: no viewer of the step's own"
SMP_SOURCE = os.path.join(REGRESS, "smp", "smpcheck.c")


def smp_needs(src=SMP_SOURCE, abi="new"):
    """(library, [(symbol, alternatives...)]) of the SMP check app: the StarfishMediaAPIs library
    smpcheck.c dlopens and the symbols its lookups there need (any one of each line's): its SYM()
    lines (both ABIs) and its NSYM() lines for abi "new" (webOS 3+), its OSYM() lines for "old"
    (webOS 1 and 2)."""
    with open(src) as f:
        text = f.read()
    lib = re.search(r'void \*h = dlopen\("([^"]+)"', text).group(1)
    kind = {"new": "N", "old": "O"}[abi]
    syms = [
        tuple(re.findall(r'"([^"]+)"', m))
        for m in re.findall(rf"^\s*(?:{kind})?SYM\(\w+,\s*(.*?)\);", text, re.M)
    ]
    return lib, syms


def smp_missing(defined, needs):
    """The first name of each of needs (smp_needs) none of whose names is in defined."""
    return [alts[0] for alts in needs if not any(s in defined for s in alts)]


# StarfishMediaAPIs before webOS 3 (afro, beehive): the class is there, with another constructor and
# Load than the webOS 3+ ones. smpcheck.c drives them too (tv-expect-gen.py smp_of: the row's abi =
# "old"); driven = false is a library with neither set of names.
SMP_OLD_ABI = "the smp check calls neither the webOS 3+ nor the webOS 1 and 2 StarfishMediaAPIs"
SMP_ITEM = "smp.frameready"
SMP_ITEM_OLD = "smp.frameready.old"  # the item of a run on the old ABI


def smp_plan(expect):
    """[] to run the smp step, else its SKIP item: the expected table's smp row (tv-expect-gen.py
    smp_of) says the firmware's StarfishMediaAPIs library lacks what the app looks up, or has the
    older ABI the app does not call yet (driven = false)."""
    row = (expect or {}).get("smp") or {}
    if row.get("present") is False:
        return [
            (
                "smp.frameready",
                "SKIP",
                f"no StarfishMediaAPIs as the app calls it: {row.get('source', '')}",
            )
        ]
    if row.get("driven") is False:
        return [(SMP_ITEM, "SKIP", row.get("source") or SMP_OLD_ABI)]
    return []


def judge_smp(text, media, abi=None):
    """(smp.frameready, PASS/FAIL/SKIP, why) of the SMP check app's run (tv.sh smp; abi: the
    expected table's row's, "old" for webOS 1 and 2, whose item is smp.frameready.old and whose
    asserts are the old ABI's, below): loaded
    (LOADCOMPLETED), FRAMEREADY (type 0) callbacks at SMP_READY_PER_S or more while it played, never
    going back, the last one at the clip's last frame (ns from libpf's CustomPipeline, ms from the
    base Pipeline's timer), the viewer showed DECODE_SHOWN of the clip's frames in a window, the
    captures of the screen show the clip's QR codes advancing to its end (judge_screen), and no
    crash report came while it ran. On webOS 3+ the run pauses once and seeks back while paused
    (smp_paused): the feed's seconds count without the pause, FRAMEREADY may go back once (the seek)
    and the screen's frames are judged either side of the seek (judge_screen's seek_back)."""
    f = parse(text)
    lines = [ln[len("smp=") :] for ln in text.splitlines() if ln.startswith("smp=")]
    told = [ln.split()[-1] for ln in lines if ln.startswith("abi ")]
    abi = "old" if "old" in [abi, *told] else "new"
    check = SMP_ITEM_OLD if abi == "old" else SMP_ITEM
    nolib = next((ln for ln in lines if ln.startswith("no library")), None)
    if nolib:
        return check, "SKIP", f"the firmware's StarfishMediaAPIs: {nolib[:160]}"
    summary = next((ln for ln in reversed(lines) if ln.startswith("frames=")), None)
    if not summary:
        why = next((ln for ln in lines if ln.startswith("no ")), None) or (
            lines[-1] if lines else "nothing logged"
        )
        return check, "FAIL", f"no summary after {f.get('wait', '?')} s: {why[:200]}"
    sm = dict(kv.split("=", 1) for kv in summary.split() if "=" in kv)
    frames, fed, ready = int(sm["frames"]), int(sm["fed_ms"]) / 1000, int(sm["frameready"])
    first, last, back = int(sm["first"]), int(sm["last"]), int(sm["backwards"])
    paused = abi != "old" and smp_paused(lines)
    if paused:  # no FRAMEREADY while paused; the seek is the one step back
        fed -= SMP_PAUSE_S
        back = max(back - 1, 0)
    bad = []
    seen = {m.group(1) for ln in lines for m in [re.search(r"cb type=(\d+)", ln)] if m}
    end = (frames - 1) / SMP_FPS
    top = max(abs(first), abs(last))
    if abi == "old":
        # webOS 1 and 2: type 21 (22 in the hook) loads; type 0 is currentTime, of a unit nobody
        # documented (s, ms or ns); every Feed answered Ok, the playing and end-of-stream events
        if not seen & {"21", "22"}:
            bad.append("no LOADCOMPLETED (type 21 or 22)")
        for n, what in (("25", "playing"), ("27", "end of stream")):
            if n not in seen:
                bad.append(f"no {what} event (type {n})")
        if sm.get("gaveup", "0") != "0":
            bad.append(f"Feed never answered Ok ({sm.get('feed_bad')} other replies)")
        unit = 1e9 if top > 1e6 else 1e3 if top > 100 else 1
        if ready < SMP_OLD_TIMES:
            bad.append(f"{ready} currentTime events")
        if back:
            bad.append(f"currentTime went back {back} times")
        if ready and last / unit < end - SMP_OLD_SPAN:
            bad.append(f"currentTime ended at {last / unit:.2f} s of {end:.2f}")
    else:
        if "22" not in seen:
            bad.append("no LOADCOMPLETED")
        unit = 1e9 if top > 1e6 else 1e3
        if ready < SMP_READY_PER_S * fed:
            bad.append(f"{ready} FRAMEREADY in {fed:.1f} s of feeding")
        if back:
            bad.append(f"FRAMEREADY went back {back} times")
        if ready and last / unit < end - SMP_SPAN:
            bad.append(f"the last FRAMEREADY at {last / unit:.2f} s of {end:.2f}")
    v, screen_good = None, []
    if not media or "error" in media:
        bad.append(f"no viewer facts ({(media or {}).get('error', 'none')})")
    else:
        vids = [x for x in media.get("video", []) if x["codec"] == "h264"]
        v = max(vids, key=lambda x: x["decoded"]) if vids else None
        if not v:
            bad.append("no H.264 decoded on the host")
        elif v["shown"] < DECODE_SHOWN * frames:
            bad.append(
                f"{v['shown']} of {frames} frames shown on the host ({v['decoded']} decoded)"
            )
        screen_bad, screen_good = judge_screen(media, SMP_STREAM, SMP_FPS, frames,
                                               v["shown"] if v else 0, SMP_WINDOW, paused)  # fmt: skip
        bad += screen_bad
    others = sorted(seen - {"0"}, key=int)
    before = set(f.get("crashes_before", "").split())
    crashes = [c for c in f.get("crashes", "").split() if c not in before]  # this run's
    if crashes:
        bad.append(f"crash reports: {' '.join(crashes)}")
    unit_name = {1e9: "ns", 1e3: "ms", 1: "s"}[unit]
    facts = (
        f"{'old ABI: ' if abi == 'old' else ''}"
        f"{ready} {'currentTime' if abi == 'old' else 'FRAMEREADY'} in {fed:.1f} s, "
        f"{first / unit:.2f}..{last / unit:.2f} s ({unit_name}), after the feed {sm.get('after_feed', '?')} other callback(s); "
        f"types seen {','.join(others) or 'none'}"
        + (f"; host h264 {v['decoded']} decoded, {v['shown']} shown" if v else "")
        + "".join(f"; {g}" for g in screen_good)
    )
    return (check, "FAIL", "; ".join(bad) + " | " + facts) if bad else (check, "PASS", facts)


# The SMP check app's pause, inside its one run on webOS 3+ (smpcheck.c): Pause, Seek back to a
# keyframe while paused, Play SMP_PAUSE_S later. Its values are smpcheck.c's PAUSE_S and SEEK_MS.
SMP_PAUSE_ITEM = "smp.pause"
SMP_PAUSE_S = 4
SMP_PAUSE_FRAME = 30  # SEEK_MS (1 s) of the clip's 30 fps: the picture prerolled by the seek
SMP_PAUSE_HELD = SMP_PAUSE_S - 2  # captures (one a second) of it, at least, while paused
SMP_PAUSED, SMP_SEEKDONE, SMP_PLAYING = 27, 25, 26  # STARFISH_EVENT_STR_STATE_UPDATE_*


def smp_paused(lines):
    """Whether the SMP check app's run (its smp= lines) paused: it called Pause."""
    return any(re.match(r"-?\d+ pause$", ln) for ln in lines)


def judge_smp_pause(text, media):
    """(smp.pause, PASS/FAIL/SKIP, why) of the SMP check app's run (tv.sh smp, the same as
    judge_smp's, on webOS 3+): Pause and Seek answered true, the PAUSED callback after the Pause and the
    PLAYING one after the Play, the seek's picture (SMP_PAUSE_FRAME's QR code) on screen in
    SMP_PAUSE_HELD captures or more while paused, as a TV's video plane shows the frame the
    pipeline prerolled, not black, and the clip played on to its end; no crash report."""
    f = parse(text)
    lines = [ln[len("smp=") :] for ln in text.splitlines() if ln.startswith("smp=")]
    nosym = next((ln for ln in lines if ln.startswith("no Pause or Seek")), None)
    if nosym:
        return SMP_PAUSE_ITEM, "SKIP", f"the firmware's StarfishMediaAPIs: {nosym[:160]}"
    summary = next((ln for ln in reversed(lines) if ln.startswith("frames=")), None)
    if not summary:
        why = next((ln for ln in lines if ln.startswith("no ")), None) or (
            lines[-1] if lines else "nothing logged"
        )
        return SMP_PAUSE_ITEM, "FAIL", f"no summary after {f.get('wait', '?')} s: {why[:200]}"
    frames = int(dict(kv.split("=", 1) for kv in summary.split() if "=" in kv)["frames"])
    bad, events, call = [], [], {}
    for ln in lines:
        # Each call is logged before it ("pause", "seek", "resume") and its answer after
        # ("paused N", "sought N", "resumed N"), so the callback thread's callback cannot come
        # above the line that marks the call
        m = re.match(r"-?\d+ (pause|seek|resume)$", ln)
        if m:
            events.append(m.group(1))
        m = re.match(r"-?\d+ (paused|sought|resumed) (-?\d+)$", ln)
        if m:
            call[{"paused": "pause", "sought": "seek", "resumed": "resume"}[m.group(1)]] = int(
                m.group(2)
            )
        m = re.match(r"-?\d+ cb type=(\d+)", ln)
        if m:
            events.append(int(m.group(1)))
    for name in ("pause", "seek", "resume"):
        if call.get(name) != 1:
            bad.append(
                f"{name.capitalize()} {'not called' if name not in call else 'answered false'}"
            )

    def after(call_name, cb):
        return call_name in events and cb in events[events.index(call_name) :]

    if "pause" in call and not after("pause", SMP_PAUSED):
        bad.append(f"no PAUSED callback (type {SMP_PAUSED}) after Pause")
    if "resume" in call and not after("resume", SMP_PLAYING):
        bad.append(f"no PLAYING callback (type {SMP_PLAYING}) after Play")
    good = [
        "paused, seeked, playing: callbacks "
        + ",".join(str(e) for e in events if e in (SMP_PAUSED, SMP_SEEKDONE, SMP_PLAYING))
    ]
    if not media or "error" in media:
        bad.append(f"no viewer facts ({(media or {}).get('error', 'none')})")
    elif "codes_error" in media:
        bad.append(f"the screen's codes not read: {media['codes_error']}")
    else:
        codes = media.get("codes") or []
        mine = [fr for _t, st, fr in codes if st == SMP_STREAM]
        held = mine.count(SMP_PAUSE_FRAME)
        if held < SMP_PAUSE_HELD:
            bad.append(
                f"the seek's picture (frame {SMP_PAUSE_FRAME}) in {held} captures while paused, "
                f"{SMP_PAUSE_HELD} wanted: {len(codes) - len(mine)} of {len(codes)} captures "
                "without the clip's code (black)"
            )
        last = max(mine, default=-1)
        if last < frames - 1 - (DECODE_SPAN + 1) * SMP_FPS:
            bad.append(f"after the pause the screen showed up to frame {last} of {frames}")
        good.append(f"frame {SMP_PAUSE_FRAME} held in {held} captures, then up to frame {last}")
    before = set(f.get("crashes_before", "").split())
    crashes = [c for c in f.get("crashes", "").split() if c not in before]
    if crashes:
        bad.append(f"crash reports: {' '.join(crashes)}")
    facts = "; ".join(good)
    return (
        (SMP_PAUSE_ITEM, "FAIL", "; ".join(bad) + " | " + facts)
        if bad
        else (SMP_PAUSE_ITEM, "PASS", facts)
    )


NDL_APP = "com.example.ndlcheck"  # tests/regress/ndl (ndlcheck.c and an API's file each, app/), packed by its pack.sh
NDL_DIR = os.path.join(REGRESS, "ndl")
# the direct media APIs, newest first, each the file of ndlcheck's that calls it: NDL DirectMedia
# v2 (webOS 5+) and v1 (3.5 to 4.x), NDL Esplayer (2 to 3.4), LGNC (1 to 5)
NDL_APIS = (("ndl2", "ndl2.c"), ("ndl1", "ndl1.c"), ("esplayer", "esplayer.c"), ("lgnc", "lgnc.c"))
NDL_TITLES = {
    "ndl2": "NDL DirectMedia v2",
    "ndl1": "NDL DirectMedia v1",
    "esplayer": "NDL Esplayer",
    "lgnc": "LGNC DIRECTVIDEO/DIRECTAUDIO",
}
NDL_FPS = 30  # the clip pack.sh makes: 10 s of 720p30 H.264, its sound S16LE 48 kHz stereo
NDL_SECONDS = 10
NDL_STREAM = "ndl"  # the name in its QR codes (pack.sh)
# where the app shows it (screen_place): pack.sh's 1280x720, codes for 540 lines, the whole screen
NDL_WINDOW = ((1280, 720), 540, (0, 0) + SCREEN)
NDL_NUMBER = 20  # its DTMF track (pack.sh)
NDL_WAIT = 60  # s the step waits for the app's summary line
NDL_HEADLESS = "headless: no viewer of the step's own"


def ndl_needs(api, d=NDL_DIR):
    """(library, [(symbol, alternatives...)]) of one of ndlcheck's APIs: the library its file's
    struct api names and the symbols its SYM() lines look up there (any one of each line's)."""
    src = dict(NDL_APIS)[api]
    with open(os.path.join(d, src)) as f:
        text = f.read()
    lib = re.search(r'^const struct api api_\w+ = \{\s*"[^"]+",\s*"([^"]+)"', text, re.M).group(1)
    syms = [
        tuple(re.findall(r'"([^"]+)"', m))
        for m in re.findall(r"^\s*SYM\(lib,\s*\w+,\s*(.*?)\);", text, re.M)
    ]
    return lib, syms


def ndl_plan(expect):
    """(the APIs to play through, [SKIP items]) from the expected table's ndl row (tv-expect-gen.py
    ndl_of: each API present where the firmware's library exports what ndlcheck looks up): the
    newest API present, and LGNC too where it is there besides; none present: an ndl.direct SKIP
    citing the row; no row: an ndl.direct FAIL (the table wants regenerating)."""
    row = (expect or {}).get("ndl")
    if not row:
        return [], [
            (
                "ndl.direct",
                "FAIL",
                "the expected table has no ndl row (tests/regress/tv-expect-gen.py --table ndl)",
            )
        ]
    present = [api for api, _ in NDL_APIS if (row.get(api) or {}).get("present")]
    if not present:
        why = "; ".join(
            f"{api}: {(row.get(api) or {}).get('source', 'not in the row')}" for api, _ in NDL_APIS
        )
        return [], [("ndl.direct", "SKIP", f"no direct media API as the app calls it: {why}")]
    return present[:1] + [a for a in present[1:] if a == "lgnc"], []


def judge_ndl(api, text, media):
    """(ndl.API, PASS/FAIL, why) of one run of the direct media check app (tv.sh native ndl): the API
    opened, every video unit and PCM chunk taken (none refused for long: gaveup=0), NDL v1's done
    callbacks for DECODE_SHOWN of the units, the viewer decoded the clip's H.264 and showed
    DECODE_SHOWN of its pictures, its QR codes on screen advancing to the end (judge_screen), its
    DTMF heard every second (judge_heard, in the media audio or else the card's), no crash report
    while it ran; the events seen, the A/V offset and where the sound came out recorded."""
    check = f"ndl.{api}"
    f = parse(text)
    lines = [ln[len("ndl=") :] for ln in text.splitlines() if ln.startswith("ndl=")]
    summary = next((ln for ln in reversed(lines) if ln.startswith("api=")), None)
    # the media stack's last error lines (tv.sh ndl: media=), said with a failure
    errors = [ln[len("media=") :] for ln in text.splitlines() if ln.startswith("media=")]
    stack = "".join(f"; media stack: {e[-160:]}" for e in errors[-2:])
    if not summary:
        why = next(
            (ln for ln in lines if re.match(r"(no |gave up|init failed|.*open failed)", ln)), None
        ) or (lines[-1] if lines else "nothing logged")
        return check, "FAIL", f"no summary after {f.get('wait', '?')} s: {why[:200]}" + stack
    sm = dict(kv.split("=", 1) for kv in summary.split() if "=" in kv)
    frames, fed, chunks, fed_chunks = (
        int(sm[k]) for k in ("frames", "fed_frames", "chunks", "fed_chunks")
    )
    done = int(sm["done"])
    bad = []
    if sm.get("api") != api:
        bad.append(f"the app ran {sm.get('api')}, {api} asked")
    gave = next((ln for ln in lines if " gave up: " in ln), None)
    if int(sm["gaveup"]) or fed < frames or fed_chunks < chunks:
        bad.append(
            f"fed {fed} of {frames} video units and {fed_chunks} of {chunks} audio units"
            + (f" ({gave.split(' ', 1)[1][:120]})" if gave else "")
        )
    if api == "ndl1":
        if done < DECODE_SHOWN * frames:
            bad.append(f"{done} of {frames} units called back done")
        if int(sm["backwards"]):
            bad.append(f"the done callbacks went back {sm['backwards']} times")
    v, screen_good, heard_good, offset = None, [], [], None
    if not media or "error" in media:
        bad.append(f"no viewer facts ({(media or {}).get('error', 'none')})")
    else:
        vids = [x for x in media.get("video", []) if x["codec"] == "h264"]
        v = max(vids, key=lambda x: x["decoded"]) if vids else None
        if not v:
            bad.append("no H.264 decoded on the host")
        elif v["shown"] < DECODE_SHOWN * frames:
            bad.append(
                f"{v['shown']} of {frames} frames shown on the host ({v['decoded']} decoded)"
            )
        screen_bad, screen_good = judge_screen(media, NDL_STREAM, NDL_FPS, frames,
                                               v["shown"] if v else 0, NDL_WINDOW)  # fmt: skip
        bad += screen_bad
        level = f"media audio {media.get('wav_db')} dBFS"
        heard_bad, heard_good = judge_heard(media, NDL_NUMBER, NDL_SECONDS, level)
        bad += heard_bad
        offset = av_offset(media, NDL_NUMBER, NDL_FPS)
    events = sorted({m.group(1) for ln in lines for m in [re.search(r" cb (\w+ -?\d+)", ln)] if m})
    before = set(f.get("crashes_before", "").split())
    crashes = [c for c in f.get("crashes", "").split() if c not in before]  # this run's
    if crashes:
        bad.append(f"crash reports: {' '.join(crashes)}")
    facts = (
        f"{NDL_TITLES[api]}: fed {fed}/{frames} video, {fed_chunks}/{chunks} audio units in "
        f"{int(sm['fed_ms']) / 1000:.1f} s, {sm['refused']} refused; callbacks "
        f"{', '.join(events) or 'none'}"
        + (f"; done {done} ({sm['first']}..{sm['last']})" if api == "ndl1" else "")
        + (f"; host h264 {v['decoded']} decoded, {v['shown']} shown" if v else "")
        + "".join(f"; {g}" for g in screen_good + heard_good if g)
        + (f" ({media.get('heard_from')})" if media and media.get("heard_from") else "")
        + (f"; A/V {offset:+.0f} ms" if offset is not None else "")
        + "".join(f"; {n}" for n in [dout_note(f, "run")] if n)
    )
    return (
        (check, "FAIL", "; ".join(bad) + " | " + facts + stack) if bad else (check, "PASS", facts)
    )


# LG's MessageLooper startup race in libndl-directmedia2 (W15U's Esplayer; its fifth looper can miss
# its running flag and sleep until the teardown): the app fed everything and the library logged
# "first frame presented", but the looper's two jobs never ran. Exactly these four markers, in the
# run's lines (tv.sh ndl: lgesp= LG's lines, ndl= the app's): the library's "first frame presented"
# line, no "[Acb] send mediaVideoData" line, and no FIRST_FRAME_PRESENTED and no
# HIGH_THRESHOLD_AUDIO callback (the app's "cb event N NAME" lines).
LOOPER_RACE_LOGGED = "first frame presented"
LOOPER_RACE_ABSENT = "send mediaVideoData"
LOOPER_RACE_EVENTS = ("FIRST_FRAME_PRESENTED", "HIGH_THRESHOLD_AUDIO")
LOOPER_RACE_WHY = (
    "LG's MessageLooper startup race (libndl-directmedia2: the fifth looper never runs)"
)


def ndl_looper_race(api, text):
    """Whether one run of the Esplayer (tv.sh native ndl, judge_ndl's text) shows LG's MessageLooper
    startup race: every video unit and audio chunk taken, the library's first-frame line logged,
    none of its mediaVideoData line, none of the FIRST_FRAME_PRESENTED and HIGH_THRESHOLD_AUDIO
    callbacks. Any other run (another API, a missing marker, a refused unit) is not."""
    if api != "esplayer":
        return False
    lines = text.splitlines()
    summary = next((ln[4:] for ln in reversed(lines) if ln.startswith("ndl=api=")), None)
    if not summary:
        return False
    sm = dict(kv.split("=", 1) for kv in summary.split() if "=" in kv)
    try:
        if (
            sm["api"] != api
            or int(sm["gaveup"])
            or sm["fed_frames"] != sm["frames"]
            or sm["fed_chunks"] != sm["chunks"]
        ):
            return False
    except (KeyError, ValueError):
        return False
    lg = [ln[len("lgesp=") :] for ln in lines if ln.startswith("lgesp=")]
    if not any(LOOPER_RACE_LOGGED in ln for ln in lg) or any(LOOPER_RACE_ABSENT in ln for ln in lg):
        return False
    called = {
        m.group(1)
        for ln in lines
        if ln.startswith("ndl=")
        for m in [re.search(r" cb event -?\d+ (\w+)", ln)]
        if m
    }
    return not called.intersection(LOOPER_RACE_EVENTS)


# The chips whose NDL v1 area test runs (judge_ndl_area): a K5LP's tvservice has its AcbService
# apply the app's area only when ACB's pipeline steps finish in time (docs/research/video-resize-and-ndl-zoom.md)
NDL_AREA_CHIPS = ("k5lp",)
# the MAIN window before the app's area: tvservice's full screen, in vsc_screen's units
# (guest/targets/soc/k5lp.toml)
NDL_AREA_STALE = (0, 0, 3840, 2160)


def judge_ndl_area(media, acb):
    """(ndl.area, PASS/FAIL/SKIP, why) of the run of ndlcheck's ndl1-area on a chip of NDL_AREA_CHIPS:
    NDL v1 with an area (0,0 3840x2160) larger than the 1920x1080 app space, which stock code
    scales to a rectangle over the panel (a UHD set: 0,0 7680x4320, the picture zoomed). An area
    the size of the app space gives the full screen, the stale rectangle's too, and says nothing. acb: tests/regress/video/acb-timeout.sh's output after the launch.
    AcbService's timeout is no result (SKIP): the area never reached tv.display, and MAIN keeps its
    stale full-screen rectangle. Else the last MAIN window shown must not be that rectangle (no MAIN
    window shown: FAIL, nothing says what the area did)."""
    check = "ndl.area"
    if "ACB TIMEOUT" in acb:
        line = next((x for x in acb.splitlines() if "ACB TIMEOUT" in x), "ACB TIMEOUT")
        return check, "SKIP", f"no result: {line.strip()[:200]}"
    if "ACB OK" not in acb:
        return (
            check,
            "FAIL",
            f"the ACB timeout check gave no answer: {acb.strip()[-120:] or 'nothing'}",
        )
    if not media or "error" in media:
        return check, "FAIL", f"no viewer facts ({(media or {}).get('error', 'none')})"
    shown = [m for m in media.get("main", []) if m[4]]
    if not shown:
        return check, "FAIL", "no MAIN window was shown while the app played"
    x, y, w, h = shown[-1][:4]
    if (x, y, w, h) == NDL_AREA_STALE:
        return (
            check,
            "FAIL",
            f"MAIN stayed at the full-screen {x},{y} {w}x{h} (stale) though AcbService did not time out",
        )
    return (
        check,
        "PASS",
        f"MAIN window {x},{y} {w}x{h} (the full screen is {NDL_AREA_STALE[2]}x{NDL_AREA_STALE[3]})",
    )


def ndl_retry(api, item, text):
    """Whether judge_ndl's item of a run is retried once: it FAILed and its text shows LG's
    MessageLooper startup race (ndl_looper_race). No other failure is retried."""
    return item[1] == "FAIL" and ndl_looper_race(api, text)


def ndl_after_retry(first, retry):
    """The final item from the first attempt's (a race, ndl_retry) and the retry's judge_ndl items:
    a retry PASS passes, saying the first attempt hit the race; a retry FAIL (any signature) fails
    with both attempts' details."""
    check, status, why = retry
    if status == "PASS":
        return check, "PASS", f"{why}; the first attempt hit {LOOPER_RACE_WHY}, the retry passed"
    return (
        check,
        "FAIL",
        f"retry after the first attempt hit {LOOPER_RACE_WHY} failed too: {why}"
        f" | first attempt: {first[2]}",
    )


# --- the digital output ---

# The chips whose stockaudio layer has an audio CPU stand-in that sends the digital output as a
# session of its own (guest/kernel/modules/rtk/rtk-adsp.c)
DOUT_CHIPS = ("k6hp",)
DOUT_LAYER = "stockaudio"
# (item, ndlcheck's api): NDL v2 with 5.1 Opus alone, then with H.264 in the same load
DOUT_RUNS = (("ndl.dout", "ndl2-opus"), ("ndl.dout-av", "ndl2-opus-av"))
DOUT_TONES = (440, 550, 660, 60, 880, 1100)  # pack.sh's clip: FL FR FC LFE BL BR
DOUT_DBFS = -30.0  # each tone's level in the source
DOUT_TOLERANCE = 1.0  # dB
DOUT_ISOLATION = 40.0  # dB below the source level every other tone stays, at the least
DOUT_SECONDS = 7  # of the clip's 10, at the least
DOUT_MASK = 0x3F  # WAVE's: FL FR FC LFE BL BR
# the speakers' Lo and Ro of the clip, dB from the source level per tone: the firmware's main pin
# coefficients for Opus (docs/research/realtek-dsp-standin.md, "Channel rules"), LFE dropped
DOUT_DOWNMIX = ({440: 0.0, 660: -4.5, 880: -6.02}, {550: 0.0, 660: -4.5, 1100: -6.02})
DOUT_WINDOW = 24000  # frames at 48 kHz: a whole number of cycles of every tone
# (channels, WAVE mask) of a session by the mode's nonpcm: PCM stereo, MAT the clip's 5.1
DOUT_LAYOUT = {0: (2, 0x3), 1: (6, DOUT_MASK)}
DOUT_SWITCH = 0.5  # s a session may stay after a mode change
DOUT_PCM_ITEM = "ndl.dout-av-pcm"


def dout_plan(chip, layers, run):
    """DOUT_RUNS for a chip of DOUT_CHIPS whose VM has the stockaudio layer and whose ndl step plays
    through NDL v2 (run: ndl_plan's APIs); elsewhere none: the checks do not exist there."""
    return list(DOUT_RUNS) if chip in DOUT_CHIPS and DOUT_LAYER in layers and "ndl2" in run else []


# --- Opus layouts ---

# The runs of NDL DirectMedia v2's ndl step that play 5.1 and stereo Opus with a tone per channel, as
# apps send it: (item, app, the launch parameters, the source's channels). ndlcheck sends no stream
# header (NDL's own, cut to 11 bytes); smpcheck (StarfishMediaAPIs, as ss4s's player) the encoder's
# RFC 7845 header, and once with its mapping written in WAVE order over the same packets.
OPUS_RUNS = (
    ("ndl.opus-51", "ndl", {"api": "ndl2-opus"}, 6),
    ("ndl.opus-20", "ndl", {"api": "ndl2-opus-st"}, 2),
    ("ndl.opus-smp-51", "smp", {"opus": "opus51", "head": "opus51"}, 6),
    ("ndl.opus-smp-wav51", "smp", {"opus": "opus51", "head": "wav51"}, 6),
    ("ndl.opus-smp-20", "smp", {"opus": "opus20", "head": "opus20"}, 2),
)
OPUS_SECONDS = 6  # of the sound, at the least (smpcheck's clip is 8 s, ndlcheck's 10)
# the decoder's output channel (FL FR FC LFE BL BR, or L R) to the host's stereo mix: dB, by side
# (FFmpeg's default downmix: centre and surrounds at -3 dB, LFE dropped)
OPUS_MIX = {6: ((0.0, None), (None, 0.0), (-3.01, -3.01), (None, None), (-3.01, None), (None, -3.01)),
            2: ((0.0, None), (None, 0.0))}  # fmt: skip
# the source channel each output channel carries when the header's mapping is taken as written: 5.1
# packets with a WAVE-order mapping under a decoder that reads the app's header
OPUS_AS_WRITTEN = (0, 2, 1, 5, 3, 4)
# the targets whose decoder reads the app's header (docs/research/opus-layouts.md): LG's O22, O24,
# O26 and M23 from ombre on
OPUS_HEADER_CHIPS = ("o22", "o24", "o26", "m23")
OPUS_HEADER_RELEASES = ("ombre", "ponytail", "queue", "spacebuns")


def opus_reads_header(chip, release):
    """Whether the target's decoder takes an Opus stream's layout from the app's header."""
    return chip.startswith(OPUS_HEADER_CHIPS) and release in OPUS_HEADER_RELEASES


def opus_plan(chip, release, run, layers):
    """OPUS_RUNS where the ndl step plays through NDL v2 (run: ndl_plan's APIs), smpcheck's header
    runs only where the decoder reads the header (opus_reads_header); none on a stockaudio VM,
    whose speakers' mix is the audio CPU stand-in's (its checks: DOUT_RUNS)."""
    if "ndl2" not in run or DOUT_LAYER in layers:
        return []
    header = opus_reads_header(chip, release)
    return [x for x in OPUS_RUNS if x[1] == "ndl" or header]


def judge_opus(item, chip, release, text, media):
    """(item, PASS/FAIL, why) of one of OPUS_RUNS: the app fed all its sound, and the host's stereo mix
    holds each source channel's tone where that channel belongs, by the target's rule."""
    app, sources = next((a, n) for i, a, _, n in OPUS_RUNS if i == item)
    lines = [ln[len(app) + 1 :] for ln in text.splitlines() if ln.startswith(app + "=")]
    head = "api=" if app == "ndl" else "frames="
    summary = next((ln for ln in reversed(lines) if ln.startswith(head)), None)
    if not summary:
        return item, "FAIL", f"no summary: {(lines[-1] if lines else 'nothing logged')[:200]}"
    sm = dict(kv.split("=", 1) for kv in summary.split() if "=" in kv)
    bad = []
    if app == "ndl":
        if int(sm["gaveup"]) or sm["fed_chunks"] != sm["chunks"]:
            bad.append(f"fed {sm['fed_chunks']} of {sm['chunks']} audio units")
    else:
        units = next((ln for ln in reversed(lines) if ln.startswith("opus units=")), "")
        if int(sm["gaveup"]) or not units.endswith("refused=0"):
            bad.append(f"fed: {units or 'no sound'}")
    if not media or "error" in media:
        return item, "FAIL", "; ".join(bad + [f"no viewer facts ({(media or {}).get('error')})"])
    speaker = media.get("speaker") or {}
    gain = media.get("gain", SOUND_UNITY)
    layout = "; ".join(media.get("opus") or []) or "the helper logged no layout"
    if speaker.get("channels") != 2 or speaker.get("seconds", 0) < OPUS_SECONDS:
        bad.append(f"the speakers' mix holds {speaker.get('seconds', 0)} s of sound")
    elif media.get("mute") or not gain:
        bad.append("the TV is muted")
    else:
        as_written = item == "ndl.opus-smp-wav51" and opus_reads_header(chip, release)
        carries = OPUS_AS_WRITTEN if as_written else range(sources)
        tones = DOUT_TONES if sources == 6 else (440, 550)
        shift = gain_db(gain)
        for side, name in enumerate(("left", "right")):
            want = {
                tones[s]: OPUS_MIX[sources][out][side]
                for out, s in enumerate(carries)
                if OPUS_MIX[sources][out][side] is not None
            }
            bad += _channel_off(name, speaker["levels"][side], want, shift)
    if bad:
        return item, "FAIL", "; ".join(bad[:6]) + f" | {layout}"
    return item, "PASS", layout


def float_wav(path):
    """(channels, channel mask, the samples) of a 32-bit float WAV of the viewer's: the data chunk
    to the end of the file, whatever size a header still being written says."""
    import array
    import struct

    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError(f"{path}: not a WAV")
    at, channels, mask = 12, 0, 0
    while at + 8 <= len(data):
        tag, size = data[at : at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if tag == b"fmt ":
            fmt, channels = struct.unpack_from("<HH", data, at + 8)
            if fmt == 0xFFFE:
                mask = struct.unpack_from("<I", data, at + 28)[0]
        elif tag == b"data":
            if not channels:
                break
            body = data[at + 8 :]
            x = array.array("f")
            x.frombytes(body[: len(body) // (4 * channels) * 4 * channels])
            return channels, mask, x
        at += 8 + size + (size & 1)
    raise ValueError(f"{path}: no samples")


def recording_facts(path, freqs=DOUT_TONES, best=False):
    """{file, channels, mask, seconds, levels} of a float WAV: seconds of its DOUT_WINDOW windows
    with any sound, and per channel the median amplitude (dBFS) of each of freqs over those; best:
    the largest of each instead (a stream whose clock the viewer followed by nudging its samples:
    a window with a nudge reads a tone low, the higher the more, and none reads one high)."""
    out = dict(file=os.path.basename(path), channels=0, mask=0, seconds=0.0, levels=[])
    try:
        channels, mask, x = float_wav(path)
    except (OSError, ValueError) as e:
        return dict(out, error=str(e))
    frames = len(x) // channels
    loud = []
    for at in range(0, frames - DOUT_WINDOW + 1, DOUT_WINDOW):
        window = [x[at * channels + c : (at + DOUT_WINDOW) * channels : channels]
                  for c in range(channels)]  # fmt: skip
        if any(max(map(abs, w)) > 1e-5 for w in window):
            loud.append(window)
    levels = []
    for c in range(channels if loud else 0):
        row = []
        for f in freqs:
            k = 2 * math.cos(2 * math.pi * f / 48000)
            amps = []
            for window in loud:
                s1 = s2 = 0.0
                for v in window[c]:
                    s1, s2 = v + k * s1 - s2, s1
                power = max(s1 * s1 + s2 * s2 - k * s1 * s2, 0.0)
                amps.append(2 * math.sqrt(power) / DOUT_WINDOW)
            amps.sort()
            middle = amps[-1 if best else len(amps) // 2]
            row.append(round(20 * math.log10(middle), 2) if middle > 1e-10 else -200.0)
        levels.append(row)
    return dict(out, channels=channels, mask=mask,
                seconds=round(len(loud) * DOUT_WINDOW / 48000, 1), levels=levels)  # fmt: skip


def _channel_off(name, levels, want, shift=0.0):
    """[why] a channel's tones are not want's ({Hz: dB from the source level}) at DOUT_DBFS + shift,
    every other tone DOUT_ISOLATION below it."""
    out = []
    for f, got in zip(DOUT_TONES, levels):
        if f in want:
            level = DOUT_DBFS + want[f] + shift
            if abs(got - level) > DOUT_TOLERANCE:
                out.append(f"{name}: {f} Hz at {got:.1f} dBFS, {level:.1f} expected")
        elif got > DOUT_DBFS + shift - DOUT_ISOLATION:
            out.append(f"{name}: {f} Hz at {got:.1f} dBFS, not its tone")
    return out


def _dout_words(r):
    return (
        f"{r['channels']} ch mask {r['mask']:#x} {r['seconds']:.1f} s ["
        + " ".join(f"{max(row):.1f}" for row in r["levels"])
        + "]"
    )


def dout_sessions(text):
    """(sessions, bad): the digital output's sessions of one run, in order, by the stand-in's log
    (tv.sh dout_events), each {channel, channels, mask, nonpcm} with the mode in force when it
    opened; and where a session does not fit its mode: its layout, or one kept past a change."""
    start = re.search(r"^dout\.start=.*\bnonpcm=([01])", text, re.M)
    mode = int(start[1]) if start else None
    sessions, bad, open_, stale = [], [], None, None
    for ln in text.splitlines():
        if not ln.startswith("dout.ev="):
            continue
        at, _, ev = ln[len("dout.ev=") :].partition(" ")
        if m := re.search(r"DPHY: nonpcm\((\d)\)", ev):
            mode = int(m[1])
            if open_:
                stale = None if mode == open_["nonpcm"] else stale or float(at)
        elif m := re.match(
            r"channel (\d+): digital output: (\d+) channels, channel-mask=\(bitmask\)(\S+)", ev
        ):
            if open_:
                bad.append(f"channel {m[1]} opened while channel {open_['channel']} was open")
            open_ = dict(channel=m[1], channels=int(m[2]), mask=int(m[3], 16), nonpcm=mode)
            stale = None
            sessions.append(open_)
            want = DOUT_LAYOUT.get(mode)
            if want != (open_["channels"], open_["mask"]):
                bad.append(
                    f"channel {m[1]} opened with {m[2]} channels, mask {open_['mask']:#x}, "
                    f"the mode {'unknown' if mode is None else ('PCM', 'MAT')[mode]}"
                )
        elif open_ and ev.startswith(f"channel {open_['channel']} closed"):
            if stale is not None and float(at) - stale > DOUT_SWITCH:
                bad.append(
                    f"channel {open_['channel']} kept {float(at) - stale:.1f} s past a change"
                )
            open_ = stale = None
    if stale is not None:
        bad.append(f"channel {open_['channel']} was kept when the mode changed")
    if not sessions:
        bad.append("the stand-in's log shows no digital session")
    end = re.search(r"^dout\.run=.*\bnonpcm=([01])", text, re.M)
    if not end or (mode is not None and int(end[1]) != mode):
        bad.append(
            f"/proc/rtk/dout ends with nonpcm={end[1] if end else '?'}, its log with nonpcm={mode}"
        )
    return sessions, bad


def judge_ndl_dout(check, text, media, userland="native"):
    """[(item, PASS/FAIL/SKIP, why)] of one run of DOUT_RUNS (tv.sh native ndl) on a stockaudio VM,
    by the stand-in's log of the digital output's modes and sessions, and the viewer's recordings
    of the digital output (media["digital"]) and of the speakers' mix (media["speaker"], at the
    TV's volume). The item named check, on any host: each session has the layout of the mode it
    opened in and a change of mode ends it; a recording of 6 channels holds each channel's own tone
    at the source's level, one of 2 channels holds what the speakers' mix holds; the speakers' mix
    is the stereo downmix. ndl.dout (5.1 Opus alone) is one 6-channel session, on MAT.
    ndl.dout-av (with H.264) may end on either mode by §5a's race, so that it ends on 2-channel PCM
    is its own item, DOUT_PCM_ITEM: a SKIP under a qemu-user userland that ended on MAT, which is
    slow enough to lose the race."""
    f = parse(text)
    av = check == "ndl.dout-av"
    lines = [ln[len("ndl=") :] for ln in text.splitlines() if ln.startswith("ndl=")]
    summary = next((ln for ln in reversed(lines) if ln.startswith("api=")), None)

    def fail(why):
        return [(check, "FAIL", why)] + ([(DOUT_PCM_ITEM, "FAIL", why)] if av else [])

    if not summary:
        why = lines[-1] if lines else "nothing logged"
        return fail(f"no summary after {f.get('wait', '?')} s: {why[:200]}")
    sm = dict(kv.split("=", 1) for kv in summary.split() if "=" in kv)
    bad = []
    api = dict(DOUT_RUNS)[check]
    if sm.get("api") != api:
        bad.append(f"the app ran {sm.get('api')}, {api} asked")
    if int(sm["gaveup"]) or sm["fed_frames"] != sm["frames"] or sm["fed_chunks"] != sm["chunks"]:
        bad.append(
            f"fed {sm['fed_frames']} of {sm['frames']} video units and {sm['fed_chunks']} of "
            f"{sm['chunks']} audio units"
        )
    before = set(f.get("crashes_before", "").split())
    crashes = [c for c in f.get("crashes", "").split() if c not in before]
    if crashes:
        bad.append(f"crash reports: {' '.join(crashes)}")
    if not media or "error" in media:
        return fail("; ".join(bad + [f"no viewer facts ({(media or {}).get('error', 'none')})"]))
    sessions, off = dout_sessions(text)
    bad += off
    recordings = media.get("digital") or []
    sound = [r for r in recordings if r["seconds"] > 0]
    speaker = media.get("speaker") or {}
    gain = media.get("gain", SOUND_UNITY)
    mix = None
    if media.get("mute") or not gain:
        bad.append("the TV is muted: no speakers' mix to compare")
    elif speaker.get("channels") != 2 or speaker.get("seconds", 0) < DOUT_SECONDS:
        bad.append(f"the speakers' mix holds {speaker.get('seconds', 0)} s of sound")
    else:
        mix = speaker["levels"]
    shift = gain_db(gain) if mix else 0.0
    if mix:
        for i, side in enumerate(("left", "right")):
            bad += _channel_off(f"speaker {side}", mix[i], DOUT_DOWNMIX[i], shift)
    if not av:
        six = [r for r in sound if r["channels"] == 6]
        if len(six) != 1 or len(sound) != 1:
            bad.append(
                f"one digital session of 6 channels expected, got "
                f"{', '.join(str(r['channels']) + ' ch' for r in sound) or 'none'}"
            )
    elif not sound:
        bad.append("no sound on the digital output")
    if sound and sound[-1]["seconds"] < DOUT_SECONDS:
        bad.append(f"{sound[-1]['seconds']} s of sound on the digital output")
    # the recordings are the sessions that had something due, in the sessions' order
    left = iter(sessions)
    for r in sound:
        if not any(s["channels"] == r["channels"] for s in left):
            bad.append(f"a {r['channels']} ch recording without a session of its layout")
        if r["channels"] == 6:
            if r["mask"] != DOUT_MASK:
                bad.append(f"channel mask {r['mask']:#x}, {DOUT_MASK:#x} expected")
            for i, row in enumerate(r["levels"]):
                bad += _channel_off(f"digital channel {i}", row, {DOUT_TONES[i]: 0.0})
        elif r["channels"] == 2:
            for i, side in enumerate(("left", "right")):
                bad += _channel_off(f"digital {side}", r["levels"][i], DOUT_DOWNMIX[i])
                if not mix:
                    continue
                for hz, got, heard in zip(DOUT_TONES, r["levels"][i], mix[i]):
                    if hz in DOUT_DOWNMIX[i] and abs(got - (heard - shift)) > DOUT_TOLERANCE:
                        bad.append(
                            f"{side} {hz} Hz: digital {got:.1f} dBFS, the speakers' "
                            f"{heard - shift:.1f} dBFS before the TV's volume"
                        )
        else:
            bad.append(f"a recording of {r['channels']} channels")
    if av:
        vids = [x for x in media.get("video", []) if x["codec"] == "h264"]
        if not vids or not max(x["decoded"] for x in vids):
            bad.append("no H.264 decoded on the host: not an A/V load")
    note = dout_note(f, "run")
    facts = (
        "digital out: "
        + ("; ".join(_dout_words(r) for r in recordings) or "no recording")
        + (f"; speakers {_dout_words(speaker)} at {shift:.1f} dB" if mix else "")
        + "".join(f"; {n}" for n in [note] if n)
    )
    out = [(check, "FAIL", "; ".join(bad[:8]) + " | " + facts) if bad else (check, "PASS", facts)]
    if not av:
        return out
    mode = dout_mode(f, "run")
    words = note or "no /proc/rtk/dout fact"
    if mode and not mode["nonpcm"] and sound and sound[-1]["channels"] == 2:
        out.append((DOUT_PCM_ITEM, "PASS", words))
    elif mode and mode["nonpcm"] and userland == "qemu-user":
        out.append((DOUT_PCM_ITEM, "SKIP", f"not exercised under qemu-user: {words}"))
    else:
        got = f"{sound[-1]['channels']} ch" if sound else "no sound"
        out.append((DOUT_PCM_ITEM, "FAIL", f"did not end in 2-channel PCM ({got}): {words}"))
    return out


def struct_header(words, inputs_len):
    """The probe's 20-byte Encryption/Decryption header: key id, mode, the inputs' length, 0, 0."""
    import struct

    return struct.pack("<5I", words[0], words[1], inputs_len, 0, 0)


def verdict(items):
    """FAIL if any check failed, else GAP if a gap's did (a capability not working yet: it does not
    fail the run), else PASS (SKIPs do not fail)."""
    got = {s for _, s, _ in items}
    return "FAIL" if "FAIL" in got else "GAP" if "GAP" in got else "PASS"


def counts(items):
    """'PASS/FAIL/SKIP' counts, and '/N gap' where a gap failed."""
    gaps = sum(1 for _, s, _ in items if s == "GAP")
    return "/".join(
        str(sum(1 for _, s, _ in items if s == v)) for v in ("PASS", "FAIL", "SKIP")
    ) + (f"/{gaps} gap" if gaps else "")


def short(items):
    """The summary table's cell: the verdict and the counts (PASS/FAIL/SKIP)."""
    return f"{verdict(items)} {counts(items)}"


if __name__ == "__main__":
    # on the VM host: python3 tests/regress/lib/tvsuite.py image PNG -> image_facts as JSON
    import sys

    if len(sys.argv) == 3 and sys.argv[1] == "image":
        print(json.dumps(image_facts(sys.argv[2])))
    elif len(sys.argv) == 4 and sys.argv[1] == "tones":
        # python3 tests/regress/lib/tvsuite.py tones WAV HZ,HZ... -> tone_facts as JSON
        print(json.dumps(tone_facts(sys.argv[2], [int(x) for x in sys.argv[3].split(",")])))
    elif len(sys.argv) == 6 and sys.argv[1] == "vtimage":
        # python3 tests/regress/lib/tvsuite.py vtimage RAW W H nv12|nv16 -> RAW.png, its image_facts
        print(json.dumps(vt_image(*sys.argv[2:])))
    elif len(sys.argv) == 6 and sys.argv[1] == "vtcodes":
        # python3 tests/regress/lib/tvsuite.py vtcodes RAW W H nv12|nv16 -> RAW.png, vt_codes
        print(json.dumps(vt_codes(*sys.argv[2:])))
    elif len(sys.argv) == 3 and sys.argv[1] == "sheet":
        # python3 tests/regress/lib/tvsuite.py sheet RUN_DIR -> RUN_DIR/web-sheet.png
        print(web_sheet(sys.argv[2]))
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "media":
        # python3 tests/regress/lib/tvsuite.py media DIR [--prune] -> media_facts as JSON (a web case's
        # viewer); --prune then keeps one capture (prune_captures)
        facts = media_facts(sys.argv[2])
        if sys.argv[3:] == ["--prune"]:
            prune_captures(sys.argv[2])
        with open(os.path.join(sys.argv[2], "media.json"), "w") as f:
            json.dump(facts, f)  # kept beside the case's logs: what the judge was given
        print(json.dumps(facts))
    elif len(sys.argv) in (5, 6, 7) and sys.argv[1] == "slice":
        slice_file(*sys.argv[2:])
    else:
        sys.exit(
            "usage: tvsuite.py image PNG | tones WAV HZ,HZ... | media DIR [--prune] | slice FILE START OUT [SINCE [BORN]] | "
            "sheet RUN_DIR | vtimage|vtcodes RAW W H nv12|nv16"
        )
