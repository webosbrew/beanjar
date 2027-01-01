#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The TV feature suite's judging (tests/regress/lib/tvsuite.py) and its expected table's generator
(tests/regress/tv-expect-gen.py) without a VM or a firmware: facts as tests/regress/tv.sh prints
them (`meson test -C build/host --suite regress`, or run directly)."""

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REGRESS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "tests", "regress")
sys.path.insert(0, os.path.join(os.path.dirname(REGRESS), "..", "host", "core"))
sys.path.insert(0, os.path.join(REGRESS, "lib"))
import teeref  # noqa: E402
import tvsuite  # noqa: E402
from beanjar.firmware import probe, targets  # noqa: E402

loader = importlib.machinery.SourceFileLoader(
    "tv_expect_gen", os.path.join(REGRESS, "tv-expect-gen.py")
)
gen = importlib.util.module_from_spec(importlib.util.spec_from_loader("tv_expect_gen", loader))
loader.exec_module(gen)

FW = "03.70.25.01-HE_DTV_W21P_AFADATAA"
NOW = 1791031888


def expect_table():
    """{target: its row} of the tracked expected table (tests/regress/tv-expect)."""
    return {t: tvsuite.load_expect(t) for t in tvsuite.expect_targets()}


def ctx(checks=None, broadcast="dvb", wifi=False):
    """A W21P-like target: every check expected unless checks says otherwise."""
    present = {cid: dict(present=True, source="test") for cid in tvsuite.catalogue()}
    for m, keys in (("OSInfo", tvsuite.NYX_OS_INFO), ("DeviceInfo", tvsuite.NYX_DEVICE_INFO)):
        for k in keys:
            present[f"nyx.{m}.{k}"] = dict(present=True, source="test")
    present.update(checks or {})
    return dict(
        target="k7lp-kisscurl",
        fw=FW,
        model="43UP77009LB",
        serial="000RAXX00001",
        mac="a8:23:fe:12:34:56",
        chip="K7LPA0",
        ram=1536,
        broadcast=broadcast,
        now=NOW,
        wifi=wifi,
        expect=dict(
            release=dict(name="Rockhopper", version="6.6.0-6", codename="kisscurl-kolovesi"),
            online=dict(url="http://lgtvonline.lge.com/", dns_as_online=True),
            checks=present,
        ),
    )


def sysinfo(key, value):
    return f'sysinfo.{key}={{"{key}":"{value}","returnValue":true}}'


GOOD_SYSINFO = [
    sysinfo("boardType", "K7LP_DVB_EU"),
    sysinfo("firmwareVersion", "03.70.25"),
    sysinfo("modelName", "43UP77009LB"),
    sysinfo("sdkVersion", "6.6.0"),
    sysinfo("UHD", "true"),
    sysinfo("_3d", "false"),
]
UNKNOWN = '{"returnValue":false,"errorCode":-1,"errorText":"Unknown method \\"getAPIVersion\\" for category \\"/\\""}'


def facts(*lines):
    return "\n".join(["uname=6.18.53"] + list(lines) + ["TV FACTS END"])


def items_of(items):
    return {c: (s, why) for c, s, why in items}


class LunaTest(unittest.TestCase):
    def test_sysinfo_values(self):
        r = items_of(tvsuite.judge_luna(facts(*GOOD_SYSINFO), ctx()))
        for k in tvsuite.SYSINFO_KEYS:
            self.assertEqual(r[f"sysinfo.{k}"][0], "PASS", r[f"sysinfo.{k}"])
        bad = [
            sysinfo("boardType", "K7LP_ATSC_US"),
            sysinfo("firmwareVersion", "03.70.24"),
            sysinfo("modelName", "43UP77009LA"),
            sysinfo("sdkVersion", "5.6.1"),
            sysinfo("UHD", "false"),
            sysinfo("_3d", "maybe"),
        ]
        r = items_of(tvsuite.judge_luna(facts(*bad), ctx()))
        for k in tvsuite.SYSINFO_KEYS:
            self.assertEqual(r[f"sysinfo.{k}"][0], "FAIL", r[f"sysinfo.{k}"])
        self.assertIn("expected K7LP_DVB_", r["sysinfo.boardType"][1])

    def test_board_type_from_the_firmwares_soc_name(self):
        """webOS 5+: SoCChipType of tv.hw.json, not chip= (K8LPNN) without its revision."""
        c = ctx()
        c["chip"] = "K8LPNN"
        line = sysinfo("boardType", "K8LPN2_DVB_EU")
        r = items_of(tvsuite.judge_luna(facts(line, "soc_chip=K8LPN2"), c))
        self.assertEqual(r["sysinfo.boardType"][0], "PASS", r["sysinfo.boardType"])
        r = items_of(tvsuite.judge_luna(facts(line), c))
        self.assertEqual(r["sysinfo.boardType"][0], "FAIL")

    def test_ota_id_from_the_firmwares_own_files(self):
        """otaId and nyx's hardware_id are tv.sh's ota_id (W22O: AFABATAA though the collection says AFABATPU)."""
        c = ctx()
        c["fw"] = "04.40.93.01-HE_DTV_W22O_AFABATPU"
        ids = ("tvsp.getSystemInfo.otaId", "nyx.DeviceInfo.hardware_id")
        good = [
            'tvsp.getSystemInfo.otaId={"returnValue":true,"otaId":"HE_DTV_W22O_AFABATAA"}',
            "nyx.DeviceInfo.keys=hardware_id",
            "nyx.DeviceInfo.hardware_id=rc=0 HE_DTV_W22O_AFABATAA",
        ]
        r = items_of(tvsuite.judge_luna(facts("ota_id=HE_DTV_W22O_AFABATAA", *good), c))
        for i in ids:
            self.assertEqual(r[i][0], "PASS", r[i])
        # the collection's name no longer decides
        r = items_of(tvsuite.judge_luna(facts("ota_id=HE_DTV_W22O_AFABATPU", *good), c))
        for i in ids:
            self.assertEqual(r[i][0], "FAIL", r[i])
        self.assertIn("AFABATPU", r[ids[0]][1])
        # no fact, no expectation: not the name's
        r = items_of(tvsuite.judge_luna(facts(*good), c))
        for i in ids:
            self.assertEqual(r[i][0], "FAIL", r[i])
            self.assertIn("did not report", r[i][1])

    def test_sdk_version_is_the_release(self):
        """webOS 1 to 4 answer major.minor.0 (4.10.0 for 4.10.2-29): the release's major.minor."""
        c = ctx()
        c["expect"]["release"]["version"] = "4.10.2-29"
        r = items_of(tvsuite.judge_luna(facts(sysinfo("sdkVersion", "4.10.0")), c))
        self.assertEqual(r["sysinfo.sdkVersion"][0], "PASS")

    def test_skip_only_where_the_table_says_absent(self):
        absent = {
            "mrcu.getAPIVersion": dict(
                present=False, source="no string 'getAPIVersion' in lginput2"
            )
        }
        text = facts(f"mrcu.getAPIVersion={UNKNOWN}")
        r = items_of(tvsuite.judge_luna(text, ctx(absent)))
        self.assertEqual(
            r["mrcu.getAPIVersion"], ("SKIP", "absent: no string 'getAPIVersion' in lginput2")
        )
        r = items_of(tvsuite.judge_luna(text, ctx()))
        self.assertEqual(r["mrcu.getAPIVersion"][0], "FAIL")
        self.assertIn("Unknown method", r["mrcu.getAPIVersion"][1])
        # a check the table does not know fails: the table is out of date
        c = ctx()
        del c["expect"]["checks"]["mrcu.getAPIVersion"]
        r = items_of(tvsuite.judge_luna(text, c))
        self.assertEqual(r["mrcu.getAPIVersion"][0], "FAIL")
        self.assertNotIn("WARN", {s for _, s, _ in tvsuite.judge_luna(text, ctx())})

    def test_incomplete(self):
        self.assertEqual(tvsuite.judge_luna("sysinfo.UHD=x", ctx())[0][1], "FAIL")

    def test_uhd_from_the_boards_panel(self):
        """tvservicemock's releases: the table's value (the board's panel, hw-option-gen's), not
        the model name; a row whose panel could not be had fails."""
        c = ctx()
        c["model"] = "55QNED85JQA"  # no U after the inch digits, yet a UD panel
        c["expect"]["checks"]["sysinfo.UHD"] = dict(
            present=True, source="test", value="true", value_source="panelResolution UD"
        )
        r = items_of(tvsuite.judge_luna(facts(sysinfo("UHD", "true")), c))
        self.assertEqual(r["sysinfo.UHD"][0], "PASS")
        r = items_of(tvsuite.judge_luna(facts(sysinfo("UHD", "false")), c))
        self.assertEqual(
            r["sysinfo.UHD"], ("FAIL", "UHD 'false', expected true (panelResolution UD)")
        )
        c["expect"]["checks"]["sysinfo.UHD"].update(value=None, value_source="no panel")
        r = items_of(tvsuite.judge_luna(facts(sysinfo("UHD", "true")), c))
        self.assertEqual(r["sysinfo.UHD"][0], "FAIL")

    def test_uhd_unresolved_is_not_the_model_names_guess(self):
        """A row with a value_source and no value (the TOML drops a None) fails as unresolved."""
        c = ctx()
        c["expect"]["checks"]["sysinfo.UHD"] = dict(
            present=True, source="test", value_source="panelResolution '8K'"
        )
        r = items_of(tvsuite.judge_luna(facts(sysinfo("UHD", "true")), c))  # a U model: true
        self.assertEqual(r["sysinfo.UHD"][0], "FAIL")
        self.assertIn("expectation unresolved", r["sysinfo.UHD"][1])

    def test_uhd_panels_has_8k(self):
        self.assertEqual(gen.UHD_PANELS["8K"], "true")

    def test_board_type_exact_where_the_table_has_a_value(self):
        """W15H's tvservice names BOARD_H15_DVB_EU H15_ATSC_EU: compared exactly, the naming
        rule (broadcast token) not applied."""
        c = ctx()
        c["expect"]["checks"]["sysinfo.boardType"] = dict(
            present=True, source="test", value="K7LP_ATSC_EU", value_source="table"
        )
        r = items_of(tvsuite.judge_luna(facts(sysinfo("boardType", "K7LP_ATSC_EU")), c))
        self.assertEqual(r["sysinfo.boardType"][0], "PASS", r["sysinfo.boardType"])
        r = items_of(tvsuite.judge_luna(facts(sysinfo("boardType", "K7LP_DVB_EU")), c))
        self.assertEqual(r["sysinfo.boardType"][0], "FAIL")
        self.assertIn("K7LP_ATSC_EU", r["sysinfo.boardType"][1])

    def test_board_type_table_of_a_tvservice(self):
        """board_type_of reads the board name table by RELEASE.cfg's board number."""
        table = (
            b"x\0H13_ATSC_KR\0H13_ATSC_US\0H13_DVB_EU\0\0H13_DVB_ETC\0"
            + b"".join(
                n + b"\0\0"
                for n in (
                    b"M14_ATSC_KR",
                    b"M14_ATSC_US",
                    b"M14_ATSC_BRZ",
                    b"M14_DVB_EU",
                    b"M14_DVB_CN",
                    b"M14_DVB_ETC",
                    b"H15_ATSC_KR",
                    b"H15_ATSC_EU",
                )
            )
            + b"stand-by\0"
        )

        class Fw:
            paks = ["p.pak"]

            def files(self, pak):
                return {"mnt/lg/model/RELEASE.cfg": None}

            def read(self, pak, path):
                return b"eMainBoardType,BOARD_H15_DVB_EU\n"

        r = gen.board_type_of(Fw(), [("tvservice", table)])
        self.assertEqual(r["value"], "H15_ATSC_EU")
        self.assertIn("BOARD_H15_DVB_EU", r["value_source"])
        Fw.read = lambda self, pak, path: b"eMainBoardType,BOARD_K7LP_DVB_EU\n"
        self.assertIsNone(gen.board_type_of(Fw(), [("tvservice", table)]))

    def test_nyx_board_type_gap_is_expected_with_its_evidence(self):
        """A board nyx cannot name (NYX_BOARD_GAPS): error 8 is the stock result, said in the reason."""
        c = ctx()
        lines = [
            "nyx.DeviceInfo.keys=board_type",
            "nyx.DeviceInfo.board_type=rc=1 ",
            "nyx.DeviceInfo.board_type.err=Error: Error 8 in executing query",
        ]
        r = items_of(tvsuite.judge_luna(facts(*lines), c))
        self.assertEqual(r["nyx.DeviceInfo.board_type"][0], "FAIL")
        c["expect"]["checks"]["nyx.DeviceInfo.board_type"]["stock_error"] = "no name for 0xb"
        r = items_of(tvsuite.judge_luna(facts(*lines), c))
        self.assertEqual(r["nyx.DeviceInfo.board_type"][0], "PASS")
        self.assertIn("expected, no name for 0xb", r["nyx.DeviceInfo.board_type"][1])
        # only error 8: any other failure still fails
        lines[2] = "nyx.DeviceInfo.board_type.err=Error: Error 5 in executing query"
        r = items_of(tvsuite.judge_luna(facts(*lines), c))
        self.assertEqual(r["nyx.DeviceInfo.board_type"][0], "FAIL")

    def test_nyx_board_type_suffix_by_country_group_of_dreadlocks(self):
        """The dreadlocks and dreadlocks2 nyx modules: group 1 _ATSC, 18 _ARIB, any other (the US,
        2) _DVB; later releases follow the broadcast."""
        group = 'tvsp.getCurrentCountryGroup={"returnValue":true,"groupCode":%d,"shortName":"US"}'
        key = "nyx.DeviceInfo.board_type"

        def run(codename, code, value, broadcast="atsc"):
            c = ctx(broadcast=broadcast)
            c["expect"]["release"]["codename"] = codename
            lines = ["nyx.DeviceInfo.keys=board_type", f"{key}=rc=0 {value}"]
            r = items_of(tvsuite.judge_luna(facts(group % code, *lines), c))
            return r[key][0]

        self.assertEqual(run("dreadlocks-digya", 2, "K2L_DVB"), "PASS")
        self.assertEqual(run("dreadlocks-digya", 2, "K2L_ATSC"), "FAIL")
        self.assertEqual(run("dreadlocks-digya", 1, "K2L_ATSC"), "PASS")
        self.assertEqual(run("dreadlocks-digya", 18, "K2L_ARIB", "arib"), "PASS")
        self.assertEqual(run("dreadlocks-digya", 18, "K2L_DVB", "arib"), "FAIL")
        # other releases: the target's broadcast, the US an ATSC area
        self.assertEqual(run("kisscurl-kolovesi", 2, "K7LP_ATSC"), "PASS")
        self.assertEqual(run("kisscurl-kolovesi", 2, "K7LP_DVB"), "FAIL")
        # dreadlocks2 maps like dreadlocks (m16plite-dreadlocks2, a US board, answers M16P_DVB)
        self.assertEqual(run("dreadlocks2-dudhwa", 2, "M16P_DVB"), "PASS")
        self.assertEqual(run("dreadlocks2-dudhwa", 2, "M16P_ATSC"), "FAIL")
        self.assertLessEqual(tvsuite.NYX_GROUP_SUFFIX_RELEASES, set(targets.WEBOS_ORDER))

    def test_settings_and_region(self):
        text = facts(
            'settings.option.country={"settings":{"country":"GBR"},"returnValue":true}',
            'settings.option.smartServiceCountryCode2={"settings":{"smartServiceCountryCode2":"EU7"},"returnValue":true}',
            'settings.caption.captionEnable={"settings":{"captionEnable":"off"},"returnValue":true}',
            'settings.localeInfo={"settings":{"localeInfo":{"locales":{"UI":"en-US","TV":"en-GB","FMT":"en-GB",'
            '"NLP":"en-GB","STT":"en-US","AUD":"en-GB","AUD2":"en-GB"},"clock":"locale","keyboards":["en"],'
            '"timezone":""}},"returnValue":true}',
        )
        r = items_of(tvsuite.judge_luna(text, ctx()))
        for c in (
            "settings.option.country",
            "settings.option.smartServiceCountryCode2",
            "settings.caption.captionEnable",
            "settings.localeInfo",
        ):
            self.assertEqual(r[c][0], "PASS", r[c])
        r = items_of(tvsuite.judge_luna(text, ctx(broadcast="arib")))
        self.assertEqual(r["settings.option.country"][0], "FAIL")
        self.assertEqual(r["settings.option.smartServiceCountryCode2"][0], "FAIL")
        r = items_of(
            tvsuite.judge_luna(
                facts(
                    'settings.localeInfo={"settings":{"localeInfo":{"locales":{"UI":"en-US"}}},'
                    '"returnValue":true}'
                ),
                ctx(),
            )
        )
        self.assertEqual(r["settings.localeInfo"][0], "FAIL")
        self.assertIn("locales.TV", r["settings.localeInfo"][1])

    def test_two_hubs(self):
        """webOS 1 and 2: the public hub's answer, else the private one's, named."""
        denied = '{"returnValue":false,"errorText ":"Access denied"}'
        good = '{"settings":{"captionEnable":"off"},"returnValue":true}'
        r = items_of(
            tvsuite.judge_luna(
                facts(
                    f"settings.caption.captionEnable={denied}",
                    f"settings.caption.captionEnable.prv={good}",
                ),
                ctx(),
            )
        )
        self.assertEqual(r["settings.caption.captionEnable"][0], "PASS")
        self.assertIn("private hub", r["settings.caption.captionEnable"][1])
        r = items_of(
            tvsuite.judge_luna(
                facts(
                    f"settings.caption.captionEnable={denied}",
                    f"settings.caption.captionEnable.prv={denied}",
                ),
                ctx(),
            )
        )
        self.assertEqual(r["settings.caption.captionEnable"][0], "FAIL")

    def test_global_firmware_takes_the_boards_broadcast(self):
        r = items_of(
            tvsuite.judge_luna(facts("nyx_system=DVB", *GOOD_SYSINFO), ctx(broadcast=None))
        )
        self.assertEqual(r["sysinfo.boardType"][0], "PASS")

    def test_getids_systime_connman(self):
        text = facts(
            'sm.getIDs={ "returnValue": true, "idList": [ { "idType": "LGUDID", '
            '"idValue": "11e6dfcf-9b2e-1154-78d5-1d015c63449e" } ] }',
            f'systime={{"utc":{NOW + 30},"localtime":{{}},"offset":0,"timezone":"Europe/London","TZ":"BST",'
            '"timeZoneFile":"/var/luna/preferences/localtime","returnValue":true}',
            'connman.webos={"returnValue":true,"isInternetConnectionAvailable":true,"wired":{"state":"connected"},'
            '"wifi":{"state":"disconnected"},"wifiDirect":{"state":"disconnected"}}',
            'connman.palm={"returnValue":true,"wired":{"state":"connected"}}',
        )
        r = items_of(tvsuite.judge_luna(text, ctx()))
        self.assertEqual(r["sm.getIDs"][0], "PASS")
        self.assertEqual(r["systime"][0], "PASS")
        self.assertEqual(r["connman.webos"][0], "PASS")
        self.assertEqual(r["connman.palm"][0], "FAIL")
        self.assertIn("isInternetConnectionAvailable", r["connman.palm"][1])
        # webOS 1 and 2: getSystemTime without returnValue; a clock far off fails
        r = items_of(
            tvsuite.judge_luna(
                facts(
                    f'systime={{ "utc": {NOW - 5000}, "localtime": {{}}, "offset": 60, '
                    '"timezone": "Europe/London", "TZ": "BST", "timeZoneFile": "x" }'
                ),
                ctx(),
            )
        )
        self.assertEqual(r["systime"][0], "FAIL")
        self.assertIn("no returnValue", r["systime"][1])

    def test_nyx(self):
        text = facts(
            "nyx.OSInfo.keys=core_os_release webos_release webos_prerelease core_os_kernel_version",
            "nyx.OSInfo.core_os_release=rc=0 6.6.0-6",
            "nyx.OSInfo.webos_release=rc=0 6.6.0",
            "nyx.OSInfo.webos_prerelease=rc=0 ",
            "nyx.OSInfo.core_os_kernel_version=rc=0 6.18.53",
            "nyx.DeviceInfo.keys=product_id wired_addr ram_size wifi_addr serial_number",
            "nyx.DeviceInfo.product_id=rc=0 43UP77009LB",
            "nyx.DeviceInfo.product_id.err=[OGERLOG] fail to open file",
            "nyx.DeviceInfo.wired_addr=rc=0 A8:23:FE:12:34:56",
            "nyx.DeviceInfo.ram_size=rc=0 1.5 GB",
            "nyx.DeviceInfo.serial_number=rc=0 000RAXX00002",
            "nyx.DeviceInfo.wifi_addr=rc=1 Error: Device or value not available",
        )
        c = ctx({"nyx.OSInfo.webos_build_id": dict(present=False, source="x")})
        r = items_of(tvsuite.judge_luna(text, c))
        for k in (
            "nyx.OSInfo.core_os_release",
            "nyx.OSInfo.webos_release",
            "nyx.OSInfo.webos_prerelease",
            "nyx.OSInfo.core_os_kernel_version",
            "nyx.DeviceInfo.product_id",
            "nyx.DeviceInfo.wired_addr",
            "nyx.DeviceInfo.ram_size",
        ):
            self.assertEqual(r[k][0], "PASS", (k, r[k]))
        self.assertEqual(r["nyx.DeviceInfo.serial_number"][0], "FAIL")
        self.assertEqual(
            r["nyx.DeviceInfo.wifi_addr"], ("FAIL", "Error: Device or value not available")
        )
        # the library's messages after the value fail the module's output check
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")
        self.assertIn("product_id: [OGERLOG]", r["nyx.DeviceInfo.output"][1])
        self.assertEqual(r["nyx.OSInfo.output"][0], "PASS")
        self.assertEqual(r["nyx.OSInfo.webos_build_id"][0], "SKIP")
        # expected, but nyx-cmd does not list it
        self.assertEqual(
            r["nyx.OSInfo.core_os_name"], ("FAIL", "nyx-cmd -h OSInfo does not list it")
        )

    def test_accepted_firmware_lines(self):
        """W16R: KADP's teardown lines, exactly as the table has them, pass; anything more fails."""
        acc = {
            "nyx.DeviceInfo.output": dict(
                present=True,
                source="libkadaptor .fini_array",
                accept=[
                    "==========================",
                    "[drvMMIO.c][MDrv_MMIO_Close][000532] Mutex taking timeout",
                    "Mutex Name: _MMIO_Mutex",
                ],
            )
        }
        base = [
            "nyx.DeviceInfo.keys=product_id",
            "nyx.DeviceInfo.product_id=rc=0 43UP77009LB",
            "nyx.DeviceInfo.product_id.more=========================== [drvMMIO.c][MDrv_MMIO_Close][000532] Mutex "
            "taking timeout",
            "nyx.DeviceInfo.product_id.err=Mutex Name: _MMIO_Mutex Mutex Name: _MMIO_Mutex",
        ]
        r = items_of(tvsuite.judge_luna(facts(*base), ctx(acc)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS")
        self.assertIn("libkadaptor .fini_array", r["nyx.DeviceInfo.output"][1])
        r = items_of(tvsuite.judge_luna(facts(*base[:3], base[3] + " [OGERLOG] fail"), ctx(acc)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")
        r = items_of(tvsuite.judge_luna(facts(*base), ctx()))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")

    def test_mstar_init_lines(self):
        """MStar's libkadaptor prints its init text before the value (wave-1214b's W15B lines): the
        value is what is left of them, the output row accepts exactly them where the table says so
        (kadp_init) and still fails on any other output."""
        esc = "\x1b"
        banner = f"{esc}[33m libTEEClient.so Label: 1115774,1196079,1187010,1197662{esc}[0m"
        more = (
            "get mmap:/tee/mmap.ini  SHMPhyAddr =27a00000 SHMPhyBufLen =800000 IsSHMBufMIU0 =1 "
            "[MSOS_PRINT][003301]     ~!~mappd sharemem  @  [MSOS_PRINT][000669]     "
            "pthread_mutex_init [MSOS_PRINT][000671]     CHIP_InitISR [utopia info] utopia init "
            f"{esc}[35mFunction = PWSRegisterToUtopia, Line = 436, PWS Register finished{esc}[m "
            "[utopia info] register module: MODULE_UTOPIA [SEM USER DEBUG][000146]         "
            "_s32SEMMutex[0] = 1985216513 [MSOS_PRINT][000550]     [MsOS_Init] already inited! "
            f"{esc}[33m libSema.so Label: 1115774,1196079{esc}[0m Memory attached at 4155256832 "
            f"{esc}[0;32;31m[CRYPTO][ERROR][HAL_CRYPTO_ReadMskToSecureStore]"
            f"MAdp_Secure_GetSecureDataEMMC fail {esc}[m VALUE"
        )
        base = [
            "nyx.DeviceInfo.keys=product_id ram_size",
            f"nyx.DeviceInfo.product_id=rc=0 {banner}",
            f"nyx.DeviceInfo.product_id.more={more.replace('VALUE', '43UP77009LB')}",
            f"nyx.DeviceInfo.ram_size=rc=0 {banner}",
            f"nyx.DeviceInfo.ram_size.more={more.replace('VALUE', '1.5 GB')}",
        ]
        row = {"nyx.DeviceInfo.output": dict(present=True, kadp_init=["mstar"], source="x")}
        r = items_of(tvsuite.judge_luna(facts(*base), ctx(row)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS", r["nyx.DeviceInfo.output"])
        self.assertEqual(r["nyx.DeviceInfo.product_id"][0], "PASS", r["nyx.DeviceInfo.product_id"])
        self.assertEqual(r["nyx.DeviceInfo.ram_size"][0], "PASS", r["nyx.DeviceInfo.ram_size"])
        # any other line fails the output row, and is no part of a valid value
        extra = [x.replace("Memory attached", "[OGERLOG] fail Memory attached") for x in base]
        r = items_of(tvsuite.judge_luna(facts(*extra), ctx(row)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")
        self.assertIn("[OGERLOG]", r["nyx.DeviceInfo.output"][1])
        # a table without the row's kadp_init is the strict one
        plain = {"nyx.DeviceInfo.output": dict(present=True, source="x")}
        r = items_of(tvsuite.judge_luna(facts(*base), ctx(plain)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")

    def test_mstar_init_variants(self):
        """W15A's and W15U's lines: a label without a space, with words, and the TEE init error."""
        esc = "\x1b"
        for label in ("1352174", "JP Marlin"):
            banner = f"{esc}[33m libTEEClient.so Label:{label}{esc}[0m"
            more = (
                "[MSOS_PRINT][000550]     [MsOS_Init] already inited! "
                f"{esc}[33m libSema.so Label:{label}{esc}[0m Memory attached at 4152963072 "
                f"{esc}[0;32;31m[SECURE][ERROR][MAdp_Secure_Init]MstarCustomerTEEInit Fail "
                f"{esc}[m \x01 43UP77009LB"
            )
            text = facts(
                "nyx.DeviceInfo.keys=product_id",
                f"nyx.DeviceInfo.product_id=rc=0 {banner}",
                f"nyx.DeviceInfo.product_id.more={more}",
            )
            row = {"nyx.DeviceInfo.output": dict(present=True, kadp_init=["mstar"], source="x")}
            r = items_of(tvsuite.judge_luna(text, ctx(row)))
            self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS", r["nyx.DeviceInfo.output"])
            self.assertEqual(r["nyx.DeviceInfo.product_id"][0], "PASS", label)

    def test_ca_session_line(self):
        """W18A's libkadaptor prints a CA line after the value: the value is its first line."""
        esc = "\x1b"
        more = f"{esc}[22;34m[CA]session does exist {esc}[0m"
        text = facts(
            "nyx.DeviceInfo.keys=product_id",
            "nyx.DeviceInfo.product_id=rc=0 43UP77009LB",
            f"nyx.DeviceInfo.product_id.more={more}",
        )
        row = {"nyx.DeviceInfo.output": dict(present=True, kadp_init=["ca"], source="x")}
        r = items_of(tvsuite.judge_luna(text, ctx(row)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS", r["nyx.DeviceInfo.output"])
        self.assertEqual(r["nyx.DeviceInfo.product_id"][0], "PASS")
        r = items_of(tvsuite.judge_luna(text, ctx()))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")

    def test_mediatek_hal_crypto_lines(self):
        """MediaTek's libhal_crypto and libmtal print the HAL_CRYPTO and SeStore lines before the
        value (wave-1214b's W15L lines): the value is what is left of them, the output row
        accepts exactly them where the table says so (kadp_init)."""
        first = (
            "rc=0 [>>>>>>> HAL_CRYPTO_ReadSecureData(), Line : 1651]\tDebug: inside "
            "HAL_CRYPTO_ReadSecureData."
        )
        more = (
            " [SESTORE] Debug: read sestore partition. [SESTORE] Debug: wrong magic string in "
            "/dev/mmcblk0p19 [SESTORE] Debug: read sestore partition (backup_area). [SESTORE] "
            "Debug: wrong magic string in /dev/mmcblk0p19 [SESTORE] Debug: read sedata partition. "
            "[SESTORE] Debug: wrong magic string in /dev/mmcblk0p20 [SESTORE] Debug: fail to read "
            "sedata partition, please check sedata partition. [SESTORE] Debug: in "
            "MTTZ_SESTORE_ReadSecureData, SeStore init fail. [>>>>>>> HAL_CRYPTO_ReadSecureData(), "
            "Line : 1660]\tDebug: finish HAL_CRYPTO_ReadSecureData.  [>>>>>>> "
            "HAL_CRYPTO_ReadMskToSecureStore(), Line : 1722]\t[HAL_Crypto][SE_CHECK] "
            "src/crypto/hal_crypto.c(1722)  VALUE"
        )
        base = [
            "nyx.DeviceInfo.keys=device_name",
            f"nyx.DeviceInfo.device_name={first}",
            f"nyx.DeviceInfo.device_name.more={more.replace('VALUE', 'mtka5lr')}",
        ]
        row = {"nyx.DeviceInfo.output": dict(present=True, kadp_init=["mediatek"], source="x")}
        r = items_of(tvsuite.judge_luna(facts(*base), ctx(row)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS", r["nyx.DeviceInfo.output"])
        self.assertEqual(
            r["nyx.DeviceInfo.device_name"][0], "PASS", r["nyx.DeviceInfo.device_name"]
        )
        # any other line fails the output row
        extra = [x.replace("Debug: read sedata", "Debug: oops read sedata") for x in base]
        r = items_of(tvsuite.judge_luna(facts(*extra), ctx(row)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")
        self.assertIn("oops", r["nyx.DeviceInfo.output"][1])
        # a table without the row's kadp_init is the strict one
        plain = {"nyx.DeviceInfo.output": dict(present=True, source="x")}
        r = items_of(tvsuite.judge_luna(facts(*base), ctx(plain)))
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "FAIL")

    def test_wifi_bt_absent_by_design(self):
        """No radio in the VM (qemu-user, or a release without one): Wi-Fi is absent like
        Bluetooth, and an answer fails."""
        design = {
            k: dict(
                present=False,
                design=True,
                source=tvsuite.DESIGN_REASON_WIFI
                if k == tvsuite.WIFI_ADDR
                else tvsuite.DESIGN_REASON,
            )
            for k in tvsuite.DESIGN_ABSENT
        }
        text = facts(
            "nyx.DeviceInfo.keys=wifi_addr bt_addr",
            "nyx.DeviceInfo.wifi_addr=rc=1 Error: Device or value not available",
            "nyx.DeviceInfo.bt_addr=rc=1 Error: Device or value not available",
            "nyx.DeviceInfo.bt_addr.err=sh: hcitool: not found",
        )
        r = items_of(tvsuite.judge_luna(text, ctx(design)))
        self.assertEqual(r["nyx.DeviceInfo.wifi_addr"][0], "PASS")
        self.assertIn("no Wi-Fi radio in this mode", r["nyx.DeviceInfo.wifi_addr"][1])
        self.assertEqual(r["nyx.DeviceInfo.bt_addr"][0], "PASS")
        self.assertIn("no Bluetooth hardware", r["nyx.DeviceInfo.bt_addr"][1])
        self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS")  # hcitool's message is the design's
        r = items_of(
            tvsuite.judge_luna(
                text.replace("rc=1 Error: Device or value not available", "rc=0 a8:23:fe:00:00:01"),
                ctx(design),
            )
        )
        self.assertEqual(r["nyx.DeviceInfo.wifi_addr"][0], "FAIL")
        self.assertEqual(r["nyx.DeviceInfo.bt_addr"][0], "FAIL")

    def test_wifi_with_radio(self):
        """The VM has the radio (mac80211_hwsim): wifi_addr answers a MAC and passes, whatever the
        table's row says; not available fails; Bluetooth stays absent."""
        design = {k: dict(present=False, design=True, source="row") for k in tvsuite.DESIGN_ABSENT}
        base = [
            "nyx.DeviceInfo.keys=wifi_addr bt_addr",
            "nyx.DeviceInfo.bt_addr=rc=1 Error: Device or value not available",
            "nyx.DeviceInfo.bt_addr.err=sh: hcitool: not found",
        ]
        bt_only = {k: v for k, v in design.items() if k != tvsuite.WIFI_ADDR}
        for checks in (design, bt_only):
            text = facts(*base, "nyx.DeviceInfo.wifi_addr=rc=0 02:00:00:00:00:00")
            r = items_of(tvsuite.judge_luna(text, ctx(checks, wifi=True)))
            self.assertEqual(
                r["nyx.DeviceInfo.wifi_addr"][0], "PASS", r["nyx.DeviceInfo.wifi_addr"]
            )
            self.assertEqual(r["nyx.DeviceInfo.bt_addr"][0], "PASS")
            self.assertEqual(r["nyx.DeviceInfo.output"][0], "PASS")
        text = facts(*base, "nyx.DeviceInfo.wifi_addr=rc=1 Error: Device or value not available")
        r = items_of(tvsuite.judge_luna(text, ctx(design, wifi=True)))
        self.assertEqual(r["nyx.DeviceInfo.wifi_addr"][0], "FAIL")
        self.assertIn("has a Wi-Fi radio", r["nyx.DeviceInfo.wifi_addr"][1])
        text = facts(*base, "nyx.DeviceInfo.wifi_addr=rc=0 not-a-mac")
        r = items_of(tvsuite.judge_luna(text, ctx(design, wifi=True)))
        self.assertEqual(r["nyx.DeviceInfo.wifi_addr"][0], "FAIL")

    def test_webos11_nyx_cmd(self):
        """webOS 26's nyx-cmd: its keys from its query of them all (tv.sh), Wi-Fi and BT not among
        them; a key it does not know answers "Unknown item" with status 0."""
        design = {
            k: dict(present=False, design=True, source=tvsuite.DESIGN_REASON)
            for k in tvsuite.DESIGN_ABSENT
        }
        text = facts(
            "nyx.OSInfo.keys=webos_release webos_target_distro",
            "nyx.OSInfo.webos_release=rc=0 6.6.0",
            "nyx.OSInfo.webos_target_distro=rc=0 Unknown item: webos_target_distro",
            "nyx.DeviceInfo.keys=product_id wired_addr",
            "nyx.DeviceInfo.product_id=rc=0 43UP77009LB",
            "nyx.DeviceInfo.wired_addr=rc=0 A8:23:FE:12:34:56",
        )
        c = ctx(dict(design, **{"nyx.OSInfo.webos_release": dict(present=True, source="x")}))
        r = items_of(tvsuite.judge_luna(text, c))
        self.assertEqual(r["nyx.OSInfo.webos_release"][0], "PASS")
        for k in tvsuite.DESIGN_ABSENT:
            self.assertEqual(r[k][0], "PASS", r[k])
            self.assertIn("not among the 2 keys", r[k][1])
        self.assertEqual(
            tvsuite._check_nyx("OSInfo", "webos_name", "rc=0 Unknown item: webos_name", "", c),
            (False, "Unknown item: webos_name"),
        )
        # no key list at all (the facts lost): still a FAIL, not "not among"
        r = items_of(tvsuite.judge_luna(facts("nyx.DeviceInfo.keys="), ctx(design)))
        self.assertEqual(r["nyx.DeviceInfo.wifi_addr"][0], "FAIL")


class BlankShotTest(unittest.TestCase):
    def test_no_signal_blank(self):
        """An input app whose no-signal screen the firmware leaves empty (the row's "blank"):
        black is what it shows; anything drawn is not."""
        row = dict(blank=dict(source="no signal: photos absent"))
        black = dict(size=[1920, 1080], nonblack=0.0)
        drawn = dict(size=[1920, 1080], nonblack=0.3)
        self.assertEqual(tvsuite.shot_ok(black, row)[0], True)
        self.assertIn("as expected: no signal", tvsuite.shot_ok(black, row)[1])
        self.assertEqual(tvsuite.shot_ok(drawn, row)[0], False)
        self.assertEqual(tvsuite.shot_ok(black, {})[0], False)
        self.assertEqual(tvsuite.shot_ok(drawn)[0], True)


class NetworkTest(unittest.TestCase):
    STATUS = (
        '{"returnValue":true,"isInternetConnectionAvailable":true,"wired":{"state":"connected","interfaceName":'
        '"eth0","ipAddress":"10.0.2.15","method":"dhcp","gateway":"10.0.2.2","dns1":"10.0.2.254","onInternet":"yes"}}'
    )
    TEXT = "\n".join(
        [
            "addr=2: eth0: <BROADCAST,UP> mtu 1500     inet 10.0.2.15/24 brd 10.0.2.255 scope global eth0",
            "route=Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT "
            "eth0	00000000	0202000A	0003	0	0	0	00000000	0	0	0 "
            "eth0	0002000A	00000000	0001	0	0	0	00FFFFFF	0	0	0",
            'connman.webos.getStatus={"returnValue":false,"errorText":"Service does not exist"}',
            'connman.palm.getStatus={"returnValue":false}',
            f"connman.palm.getstatus={STATUS}",
            "dns=nslookup rc=0 Server: 127.0.0.1 Address 1: 127.0.0.1 localhost.home Name: example.com "
            "Address 1: 104.20.23.154 Address 2: 2606:4700:10::6814:179a",
            "http=rc=0 cafe0123",
            "TV FACTS END",
        ]
    )
    SERVED = 'REQUEST 10.0.2.15 "GET /cafe0123 HTTP/1.1" 200 -\n'
    HOST = "dns=104.20.23.154 172.66.147.243 \nonline_dns=1.2.3.4 \nonline_http=200\n"

    def test_good(self):
        r = items_of(
            tvsuite.judge_network(
                self.TEXT, ctx(), token="cafe0123", served=self.SERVED, host=self.HOST
            )
        )
        self.assertEqual(
            {k: v[0] for k, v in r.items()},
            {
                "dhcp-lease": "PASS",
                "connman-wired": "PASS",
                "dns": "PASS",
                "http": "PASS",
                "online": "PASS",
            },
        )
        self.assertIn("connman.palm.getstatus", r["connman-wired"][1])

    def test_bad(self):
        r = items_of(
            tvsuite.judge_network(
                self.TEXT, ctx(), token="cafe0124", served=self.SERVED, host=self.HOST
            )
        )
        self.assertEqual(r["http"][0], "FAIL")
        # the VM host offline: the guest saying online is wrong
        r = items_of(
            tvsuite.judge_network(
                self.TEXT,
                ctx(),
                token="cafe0123",
                served=self.SERVED,
                host="dns=104.20.23.154\nonline_dns=\nonline_http=000\n",
            )
        )
        self.assertEqual(r["online"][0], "FAIL")
        r = items_of(
            tvsuite.judge_network(
                self.TEXT.replace("10.0.2.15/24", "169.254.1.2/16"),
                ctx(),
                token="cafe0123",
                served=self.SERVED,
                host=self.HOST,
            )
        )
        self.assertEqual(r["dhcp-lease"][0], "FAIL")
        self.assertEqual(r["connman-wired"][0], "FAIL")
        r = items_of(
            tvsuite.judge_network(
                self.TEXT, ctx(), token="cafe0123", served=self.SERVED, host="dns=\n"
            )
        )
        self.assertEqual(r["dns"][0], "FAIL")

    def test_network_is_the_namespaces(self):
        """The expectations are link=nat's namespace (netns.py): its lease, router, the mock's DNS
        and the TAP's address, where the suite's server runs."""
        from beanjar.network import netns

        self.assertEqual(tvsuite.NET_GUEST, netns.GUEST)
        self.assertEqual(tvsuite.NET_ROUTER, netns.ROUTER)
        self.assertEqual(tvsuite.NET_DNS, netns.MOCK_DNS)
        self.assertEqual(tvsuite.TEST_SERVER, netns.DHCP_SERVER)

    def test_http_needs_the_guests_own_address(self):
        """The server's log must show the request from the guest itself: one from the host's
        loopback (or anything translated on the way) is not the guest's fetch."""
        for served in (
            'REQUEST 127.0.0.1 "GET /cafe0123 HTTP/1.1" 200 -\n',
            'REQUEST 10.0.2.2 "GET /cafe0123 HTTP/1.1" 200 -\n',
        ):
            r = items_of(
                tvsuite.judge_network(
                    self.TEXT, ctx(), token="cafe0123", served=served, host=self.HOST
                )
            )
            self.assertEqual(r["http"][0], "FAIL", served)
            self.assertIn("from 10.0.2.15", r["http"][1])
        # the old slirp DNS is no longer the namespace's
        r = items_of(
            tvsuite.judge_network(
                self.TEXT.replace('"dns1":"10.0.2.254"', '"dns1":"10.0.2.3"'),
                ctx(),
                token="cafe0123",
                served=self.SERVED,
                host=self.HOST,
            )
        )
        self.assertEqual(r["connman-wired"][0], "FAIL")


class HelpersTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(tvsuite.fw_version(FW), "03.70.25")
        self.assertEqual(tvsuite.chip_name("M16PB0"), "M16P")
        self.assertEqual(tvsuite.uhd_of_model("49UB850V-ZA"), "true")
        self.assertEqual(tvsuite.uhd_of_model("32LX6900PJA"), "false")
        self.assertEqual(
            tvsuite.reference("Device Unique ID", 2),
            "LG API reference: Device Unique ID on webOS TV 2.x: No",
        )
        self.assertIsNone(tvsuite.reference(None, 4))
        self.assertIsNone(tvsuite.reference("Device Unique ID", 7))  # no column past webOS TV 6.x
        self.assertEqual(tvsuite.short([("a", "PASS", ""), ("b", "SKIP", "")]), "PASS 1/0/1")

    def test_settings_records(self):
        class Fw:
            def find(self, path):
                return ("rootfs.pak", path)

            def read(self, pak, path):
                return (
                    b'{"_kind":"x","category":"option","value":{"country":"GBR"}}\n'
                    b'{"_kind":"x","category":"caption","value":{"captionEnable":"off"}}'
                    b'[{"category":"","value":{"localeInfo":{}}}]'
                )

        self.assertEqual(
            gen.settings_keys(Fw()),
            {"option": {"country"}, "caption": {"captionEnable"}, "": {"localeInfo"}},
        )

    def test_provider_ranking(self):
        class Fw:
            def find(self, path, paks=None):
                return ("rootfs.pak", path.lstrip("/"))

            def read(self, pak, path):
                return b""

        provs = {
            "*": [("/usr/bin/node", "nodejs.json")],
            "com.webos.service.sm": [("/usr/sbin/securitymanager", "sm.json")],
            "com.webos.service.*": [("/usr/sbin/other", "other.json")],
        }
        locs, src = gen.provider(Fw(), provs, "com.webos.service.sm", None)
        self.assertEqual(locs, [("rootfs.pak", "usr/sbin/securitymanager")])
        locs, src = gen.provider(Fw(), provs, "com.webos.service.blegatt", None)
        self.assertEqual(locs, [("rootfs.pak", "usr/sbin/other")])
        locs, src = gen.provider(Fw(), {"*": provs["*"]}, "com.webos.service.blegatt", None)
        self.assertIsNone(locs)
        self.assertIn("no role or services.d file provides", src)

    def test_registrations_per_firmware(self):
        """What an executable registers is read again for each firmware: a full run sees the same
        label (rootfs.pak:/usr/sbin/...) in every target's firmware."""
        import types
        from unittest import mock

        label = "rootfs.pak:/usr/sbin/webos-connman-adapter"
        with mock.patch.object(
            gen, "ls_registrations", lambda data, label: {data.decode(): {"pub": {"/": {"get"}}}}
        ):
            for d, name in (("fw-a", "com.a.svc"), ("fw-b", "com.b.svc")):
                reach = gen.registered(
                    types.SimpleNamespace(dir=d), [(label, name.encode())], name, ""
                )
                self.assertEqual(reach[2], f"{label} ({name}, pub)", d)

    def test_non_utf8_file_names(self):
        """A pak's file names that are not UTF-8 (N21D has a symlink usr/lib/\\xb1\\xfb) are listed,
        followed and read, and go back to their bytes in an unsquashfs list file (tee_init_of)."""
        import shutil
        import subprocess
        import tempfile

        if not shutil.which("mksquashfs") or not shutil.which("unsquashfs"):
            self.skipTest("no squashfs-tools here")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.fsencode(os.path.join(tmp, "src"))
            os.makedirs(os.path.join(src, b"usr/lib"))
            os.makedirs(os.path.join(src, b"usr/\xb1\xfb"))
            with open(os.path.join(src, b"usr/lib/libvocon.so.4"), "wb") as f:
                f.write(b"vocon")
            os.symlink(b"libvocon.so.4", os.path.join(src, b"usr/lib/\xb1\xfb"))
            with open(os.path.join(src, b"usr/\xb1\xfb/" + gen.TEE_INIT.encode()), "wb") as f:
                f.write(b"chmod 666 /dev/tee0\n")
            subprocess.run(
                [
                    "mksquashfs",
                    src,
                    os.path.join(tmp, "rootfs.pak"),
                    "-quiet",
                    "-noappend",
                    "-no-progress",
                ],
                check=True,
                capture_output=True,
            )
            fw = gen.Firmware(tmp)
            odd = os.fsdecode(b"usr/lib/\xb1\xfb")
            self.assertEqual(fw.files("rootfs.pak")[odd], "libvocon.so.4")
            self.assertEqual(fw.find(odd), ("rootfs.pak", "usr/lib/libvocon.so.4"))
            init = os.fsdecode(b"usr/\xb1\xfb/" + gen.TEE_INIT.encode())
            self.assertEqual(fw.read("rootfs.pak", init), b"chmod 666 /dev/tee0\n")
            self.assertEqual(gen.tee_init_of(fw, ["rootfs.pak"]), [f"rootfs.pak:/{init}"])

    def test_super_pak_firmware(self):
        """A super.pak firmware's rootfs and otncabi are logical images: the release and the browser's
        requiredEULA (the eula row) are read from them at their offsets."""
        import json
        import shutil
        import subprocess
        import tempfile

        if not shutil.which("mksquashfs") or not shutil.which("unsquashfs"):
            self.skipTest("no squashfs-tools here")
        with tempfile.TemporaryDirectory() as tmp:

            def image(name, files):
                src = os.path.join(tmp, "src-" + name)
                for path, data in files.items():
                    os.makedirs(os.path.dirname(os.path.join(src, path)), exist_ok=True)
                    with open(os.path.join(src, path), "w") as f:
                        f.write(data)
                out = os.path.join(tmp, name + ".sqfs")
                subprocess.run(
                    ["mksquashfs", src, out, "-quiet", "-noappend", "-no-progress"],
                    check=True,
                    capture_output=True,
                )
                with open(out, "rb") as f:
                    data = f.read()
                return data + bytes(-len(data) % 512)

            apps = "usr/palm/applications/"
            payloads = {
                "rootfs": image(
                    "rootfs",
                    {
                        "etc/starfish-release": "Rockhopper release 9.2.4-4603 (ombre-okapi)\n",
                        apps + "com.webos.app.firstuse-overlay/appinfo.json": "{}",
                    },
                ),
                "fonts": b"F" * 512,
                "otncabi": image(
                    "otncabi",
                    {
                        apps + "com.webos.app.browser/appinfo.json": json.dumps(
                            {
                                "id": "com.webos.app.browser",
                                "type": "native_builtin",
                                "main": "chrome",
                                "requiredEULA": "generalTerms",
                            }
                        )
                    },
                ),
                "otycabi": b"Y" * 512,
                "bsppart": b"B" * 512,
            }
            table, offset, data = [], 1024, bytes(1024)
            for index, (name, payload) in enumerate(payloads.items()):
                table += [
                    f"{name}-linear,,,ro, 0 {len(payload) // 512} linear /dev/mmcblk0p27 {offset // 512}",
                    f"{name},,,ro, 0 1 webos-verity /dev/dm-{index * 2}",
                ]
                data += payload + bytes(512)
                offset += len(payload) + 512
            with open(os.path.join(tmp, "super.pak"), "wb") as f:
                f.write(data)
            text = ' dm-mod.waitfor="/dev/mmcblk0p27" dm-mod.create="' + ";".join(table)
            text += '" root=/dev/dm-1 ro rootfstype=squashfs '
            with open(os.path.join(tmp, "dpmeta.pak"), "wb") as f:
                f.write(text.encode() + b"\0")

            fw = gen.Firmware(tmp)
            self.assertEqual(fw.paks[0], "rootfs.pak")
            self.assertNotIn("super.pak", fw.paks)
            self.assertEqual(gen.release_of(fw)["version"], "9.2.4-4603")
            browser = gen.apps_of(fw, ["rootfs.pak", "otncabi.pak"])["browser"]
            self.assertTrue(browser["present"])
            self.assertEqual(browser["eula"]["terms"], "generalTerms")
            self.assertEqual(browser["eula"]["screen"], tvsuite.TERMS_SCREEN)
            self.assertIn("otncabi.pak:/", browser["eula"]["source"])

    def test_expected_crash_targets(self):
        """W20's browser abort at close is expected on both jhericurl targets, and only with its frames."""
        frames = [
            "__cxa_pure_virtual+0x12",
            "_ZN7Browser12CloseBrowserEb+0x1be",
            "_ZN7Browser33OnFirstUseErrorReportDialogClosedEbRKNSt7__cxx1112basic_stringItN4base18"
            "string16_internals20string16_char_traitsESaItEEE+0x6e",
        ]
        for target in ("k6lp-jhericurl", "k6hp-jhericurl"):
            self.assertIsNotNone(
                tvsuite.expected_crash(target, "browser", "graphics", ("6", frames)), target
            )
        self.assertIsNone(
            tvsuite.expected_crash("k7lp-kisscurl", "browser", "graphics", ("6", frames))
        )
        self.assertIsNone(
            tvsuite.expected_crash("k6hp-jhericurl", "browser", "graphics", ("6", frames[:1]))
        )

    def test_expected_crash_headless_kisscurl(self):
        """kisscurl's browser segfault without a compositor is expected headless on W21P and N21D,
        never in the graphics lane."""
        top = (
            "_ZNSt6vectorIN2gl16GLImplementationESaIS1_EE17_M_realloc_insertIJS1_EEEvN9__gnu_cxx17"
            "__normal_iteratorIPS1_S3_EEDpOT_+0xf19"
        )
        sig = (
            "11",
            [top, "_ZNSt6vectorIxSaIxEE15_M_range_insertISt23_Rb_tree_const_iteratorIxEE+0x488"],
        )
        for target in ("k7lp-kisscurl", "lm21u-kisscurl"):
            self.assertIsNotNone(tvsuite.expected_crash(target, "browser", "headless", sig), target)
            self.assertIsNone(tvsuite.expected_crash(target, "browser", "graphics", sig), target)
        self.assertIsNone(tvsuite.expected_crash("lm21u-ombre", "browser", "headless", sig))

    def test_selector_run(self):
        """A configd selector script runs on the board's files moved under a directory of its own:
        LG's top-level return and == work, the first match wins."""

        script = (
            "#!/bin/sh\n"
            "t=`cat /var/run/tvconfig/lls/tv.model.toolType.selector`\n"
            'tl=`cat /proc/cmdline | grep -w "tunerless"`\n'
            'if [ $t == "ART10" ]\nthen\n    echo "stanbyme"\n    return 0\n'
            'elif [ -n "$tl" ]\nthen\n'
            '    if [ -d /etc/configd/layers/product/default/"$1"Tunerless ]\n    then\n'
            '        echo "default/$1""Tunerless"\n        return 0\n    fi\n'
            '    echo "default/defaultTunerless"\n    return 0\nfi\necho "default"\n'
        )

        class Fw:
            def read(self, pak, path):
                return script.encode()

        def run(tool, cmdline, *args):
            with tempfile.TemporaryDirectory() as root:
                for rel, text in (
                    ("var/run/tvconfig/lls/tv.model.toolType.selector", tool),
                    ("proc/cmdline", cmdline),
                ):
                    os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                    with open(os.path.join(root, rel), "w") as f:
                        f.write(text + "\n")
                os.makedirs(os.path.join(root, "etc/configd/layers/product/default/o24Tunerless"))
                return gen._selector_run(Fw(), "check_product.sh", root, args)

        self.assertEqual(run("ART10", "quiet tunerless"), "stanbyme")
        self.assertEqual(run("C2", "quiet tunerless", "o24"), "default/o24Tunerless")
        self.assertEqual(run("C2", "quiet tunerless", "k24"), "default/defaultTunerless")
        self.assertEqual(run("C2", "quiet"), "default")

    def test_blocked_apps_stanbyme(self):
        """N21D's webOS 24 StanbyME board hides Live TV (configd's product/stanbyme blockedAppList,
        the broadcast layer with no online policy); its webOS 6 firmware has no such list."""
        sys.path.insert(
            0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "host", "core")
        )
        from beanjar.firmware import probe

        ombre = probe.find_firmware("23.22.86.01-HE_DTV_N21D_AFAAATAA") or ""
        kisscurl = probe.find_firmware("04.44.16.01-HE_DTV_N21D_AFAAATAA") or ""
        if not all(os.path.isfile(os.path.join(d, "rootfs.pak")) for d in (ombre, kisscurl)):
            self.skipTest("no N21D firmware here")
        b = gen.blocked_apps(gen.Firmware(ombre), "lm21u-ombre", ombre)
        self.assertIn("com.webos.app.livetv", b["apps"])
        self.assertIn("product/stanbyme/profile.json", b["source"])
        self.assertIsNone(gen.blocked_apps(gen.Firmware(kisscurl), "lm21u-kisscurl", kisscurl))

    def test_app_load_status_follows_table(self):
        """getAppLoadStatus's Live TV probe wants exist false where the table has Live TV hidden."""
        spec = tvsuite.catalogue()["sam.getAppLoadStatus"]
        no = '{"returnValue": true, "exist": false}'
        hidden = dict(apps=dict(livetv=dict(present=False, id="com.webos.app.livetv", source="x")))
        self.assertTrue(
            tvsuite._check_luna("sam.getAppLoadStatus", spec, no, dict(expect=hidden))[0]
        )
        shown = dict(apps=dict(livetv=dict(present=True, id="com.webos.app.livetv")))
        self.assertFalse(
            tvsuite._check_luna("sam.getAppLoadStatus", spec, no, dict(expect=shown))[0]
        )
        self.assertFalse(tvsuite._check_luna("sam.getAppLoadStatus", spec, no, dict(expect={}))[0])

    def test_ls_registrations(self):
        """W15M's connection manager: getStatus on the public bus only (a firmware where there is one)."""
        sys.path.insert(
            0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "host", "core")
        )
        from beanjar.firmware import probe

        fw = probe.find_firmware("04.06.75.01-HE_DTV_W15M_AFAAABAA") or ""
        if not os.path.isfile(os.path.join(fw, "rootfs.pak")) or not os.access(
            gen.OBJDUMP, os.X_OK
        ):
            self.skipTest("no W15M firmware or SDK objdump here")
        f = gen.Firmware(fw)
        regs = gen.ls_registrations(f.read("rootfs.pak", "usr/sbin/webos-connman-adapter"))
        palm = regs["com.palm.connectionmanager"]
        self.assertIn("getstatus", palm["prv"]["/"])
        self.assertNotIn("getStatus", palm["prv"]["/"])
        self.assertIn("getStatus", palm["pub"]["/"])

    def test_expect_table(self):
        """The tracked table has every target and every check."""
        table = expect_table()
        for target, row in table.items():
            for cid in tvsuite.catalogue():
                self.assertIn(cid, row["checks"], target)
            for cid, exp in row["checks"].items():
                self.assertTrue(exp["source"], (target, cid))
            for role, _, _ in tvsuite.APP_ROLES:
                app = row["apps"][role]
                self.assertTrue(app["source"], (target, role))
                self.assertTrue(
                    not app["present"] or app.get("id") or app.get("kind") == "key", (target, role)
                )

    def test_expect_files(self):
        """Every file of tests/regress/tv-expect parses, is a target's (guest/targets/<target>.toml),
        and each of its checks' sources is in its [sources]."""
        import tomllib

        top = os.path.dirname(os.path.dirname(REGRESS))
        names = os.listdir(tvsuite.EXPECT_DIR)
        self.assertTrue(names)
        for name in names:
            self.assertTrue(name.endswith(".toml"), name)
            self.assertTrue(os.path.isfile(os.path.join(top, "guest", "targets", name)), name)
            with open(os.path.join(tvsuite.EXPECT_DIR, name), "rb") as f:
                doc = tomllib.load(f)
            self.assertTrue(doc["checks"], name)
            for cid, exp in doc["checks"].items():
                self.assertIn(exp["source"], doc["sources"], (name, cid))

    def test_expect_text(self):
        """The generator's file reads back as the row (None left out), checks' evidence once in
        [sources], and the same row gives the same text."""
        import tomllib

        ev = (
            "com.webos.service.tv.systemproperty by tvservice-dvb.pak:/mnt/lg/tvservice/x; 'a' in y"
        )
        row = dict(
            firmware=FW,
            webos=6,
            broadcast=None,
            release=dict(name="Rockhopper", version="6.6.0-6", codename="kisscurl-kolovesi"),
            checks={
                "sysinfo.boardType": dict(present=True, source=ev),
                "sysinfo.modelName": dict(present=True, source=ev),
                "nyx.DeviceInfo.output": dict(present=True, accept=["a", "b"], source="nyx-cmd"),
            },
            apps=dict(home=dict(present=True, id=None, headless=dict(runs=False, source="s"))),
            tee=dict(clients=[], tas=[f"{i:08x}-0000-0000-0000-000000000000" for i in range(4)]),
            audio=dict(webaudio=dict(present=True, level_db=-8.08)),
        )
        text = gen.expect_text("k7lp-kisscurl", row)
        self.assertEqual(text, gen.expect_text("k7lp-kisscurl", row))
        self.assertEqual(text.count(ev), 1)
        self.assertIn(
            '"sysinfo.boardType" = { present = true, source = "com-webos-service-tv-', text
        )
        self.assertIn('    "00000003-0000-0000-0000-000000000000",\n', text)  # one a line
        doc = tomllib.loads(text)
        sources = doc.pop("sources")
        for exp in doc["checks"].values():
            exp["source"] = sources[exp["source"]]
        del row["broadcast"], row["apps"]["home"]["id"]
        self.assertEqual(doc, row)


def state(fg="", lsm_fg="", lsm_state="", running=(), wam="100", lsm="200", extra=""):
    run = json.dumps(
        {"running": [dict(id=i, processid=p) for i, p in running], "returnValue": True}
    )
    sam = json.dumps({"appId": fg, "returnValue": True}) if fg is not None else ""
    return (
        f"{extra}sam_fg={sam}\nlsm_fg={lsm_fg}\nlsm_state={lsm_state}\nrunning={run}\n"
        f"pid.wam={wam}\npid.lsm={lsm}\nuptime=1.0\nTV FACTS END\n"
    )


LAUNCHED = 'launch={"returnValue":true,"processId":"1"}\nfront_wait=3\n'
SHOT = dict(size=[1920, 1080], nonblack=0.6)


class AppsTest(unittest.TestCase):
    ROW = dict(present=True, id="com.palm.app.settings", type="web")

    def test_plan(self):
        expect = {
            "apps": {
                "settings": dict(
                    present=True, id="com.palm.app.settings", type="web", main="index.html"
                ),
                "livetv": dict(
                    present=True,
                    id="com.webos.app.livetv",
                    type="native",
                    main="file:///usr/bin/com.webos.app.inputcommon",
                ),
                "dashboard": dict(
                    present=False,
                    source="no usr/palm/applications/com.webos.app.homeconnect/appinfo.json",
                ),
            }
        }
        run, skips = tvsuite.app_plan(expect, "graphics")
        roles = [r for r, _ in run]
        self.assertIn("settings", roles)
        self.assertIn("browser", roles)  # not in the table: run, and it fails
        self.assertEqual(skips, [("app.dashboard", "SKIP", expect["apps"]["dashboard"]["source"])])
        run, _ = tvsuite.app_plan(expect, "headless")
        self.assertEqual([r for r, _ in run][:1], ["settings"])  # Settings first, in both lanes
        self.assertEqual(tvsuite.headless_of(expect["apps"]["settings"])["runs"], False)
        self.assertEqual(
            tvsuite.headless_of(expect["apps"]["livetv"])["runs"], False
        )  # the stand-in ends
        self.assertEqual(
            tvsuite.judge_app("browser", dict(present=True, id=None), "", "", "")[1], "FAIL"
        )

    def test_good(self):
        L = LAUNCHED + state("com.palm.app.settings", running=[("com.palm.app.settings", "")])
        A = state("com.palm.app.settings", running=[("com.palm.app.settings", "")])
        C = 'close={"returnValue":true}\ngone_wait=1\n' + state("com.webos.app.livetv")
        c, s, why = tvsuite.judge_app("settings", self.ROW, L, A, C, SHOT)
        self.assertEqual((c, s), ("app.settings", "PASS"), why)

    def test_terms_first(self):
        """An app whose terms the set has not agreed to: LG's terms screen in its place (front_id)
        is judged as the app would be; the app itself in front is judged as usual."""
        t = tvsuite.TERMS_SCREEN
        row = dict(
            present=True,
            id="com.webos.app.browser",
            type="native_builtin",
            main="chrome",
            eula=dict(terms="generalTerms", screen=t, source="appinfo.json: requiredEULA"),
        )
        L = LAUNCHED + f"front_id={t}\n" + state(t, running=[(t, "")])
        A = state(t, running=[(t, "")])
        C = 'close={"returnValue":true}\ngone_wait=1\n' + state("com.webos.app.home")
        self.assertEqual(tvsuite.terms_first(row, L), t)
        c, s, why = tvsuite.judge_app("browser", row, L, A, C, SHOT)
        self.assertEqual((c, s), ("app.browser", "PASS"), why)
        self.assertIn("the terms first", why)
        # the terms screen without the table's eula: not the app, not in front
        plain = {k: v for k, v in row.items() if k != "eula"}
        self.assertIsNone(tvsuite.terms_first(plain, L))
        self.assertEqual(tvsuite.judge_app("browser", plain, L, A, C, SHOT)[1], "FAIL")
        # agreed: the browser itself comes up and is judged as any app
        b = "com.webos.app.browser"
        L2 = LAUNCHED + f"front_id={b}\n" + state(b, running=[(b, "")])
        A2 = state(b, running=[(b, "")])
        self.assertIsNone(tvsuite.terms_first(row, L2))
        c, s, why = tvsuite.judge_app("browser", row, L2, A2, C, SHOT)
        self.assertEqual(s, "PASS", why)
        self.assertNotIn("terms", why)
        # a terms screen that waits for LG's download: looked at after its timeout, only in front
        self.assertEqual(tvsuite.terms_wait(row, L), 0)
        timed = dict(row, eula=dict(row["eula"], wait=dict(s=30, source="main.js: this.timeout")))
        self.assertEqual(tvsuite.terms_wait(timed, L), 30)
        self.assertEqual(tvsuite.terms_wait(timed, L2), 0)
        c, s, why = tvsuite.judge_app("browser", timed, L, A, C, SHOT)
        self.assertEqual(s, "PASS", why)
        self.assertIn("after its 30 s download timeout", why)

    def test_judge_apps_photo(self):
        """The input apps' items run as a gap where the target's photo state is unimplemented (their
        no-signal screen is the photo screensaver); unknown and other apps stay as they are."""
        CapState = tvsuite._targets().CapState
        items = [
            ("app.hdmi1", "FAIL", "black"),
            ("app.livetv", "PASS", "ok"),
            ("app.settings", "FAIL", "black"),
        ]
        no = CapState("unimplemented", reason="no /dev/video23")
        out = tvsuite.judge_apps(items, {"photo": no})
        self.assertEqual([s for _, s, _ in out], ["GAP", "PASS", "FAIL"])
        self.assertTrue(out[0][2].startswith("gap ("), out[0][2])
        # a terms screen in the input app's place is no no-signal screen
        self.assertEqual(tvsuite.judge_apps(items, {"photo": no}, {"hdmi1"})[0], items[0])
        self.assertEqual(tvsuite.judge_apps(items, {"photo": CapState("unknown")}), items)
        self.assertEqual(tvsuite.judge_apps(items, {}), items)
        self.assertEqual(tvsuite.lane_states("lm21u-kisscurl")["photo"].state, "unimplemented")

    def test_banner_wait(self):
        """The input apps' banner time before their screenshot: the generator's, from
        InputBanner.qml; none where the terms screen is in front."""

        class Fw:
            def find(self, path, order=None):
                return ("rootfs.pak", path)

            def read(self, pak, path):
                return (
                    b'case "simple":\n        case "moving":\n            hideTimer.interval = '
                    b"(globalVars.systemValue.audioGuidance)? 10 * 1000 : 5 * 1000;"
                )

        b = gen.input_banner_of(Fw(), ["rootfs.pak"])
        self.assertEqual(b["s"], 5)
        self.assertIn("InputBanner.qml", b["source"])
        t = tvsuite.TERMS_SCREEN
        row = dict(id="com.webos.app.hdmi1", banner=b)
        L = LAUNCHED + "front_id=com.webos.app.hdmi1\n"
        self.assertEqual(tvsuite.banner_wait(row, L), 5)
        self.assertEqual(tvsuite.banner_wait(dict(id="x"), L), 0)
        termed = dict(row, eula=dict(terms="chp", screen=t, source="s"))
        self.assertEqual(tvsuite.banner_wait(termed, LAUNCHED + f"front_id={t}\n"), 0)

    def test_terms_wait_of(self):
        """The generator's eula.wait: a terms screen's main.js that asks sdx for the terms and shows
        its server error after this.timeout; none without those."""

        class Fw:
            def __init__(self, js):
                self.js = js

            def read(self, pak, path):
                return self.js

        js = b'getEulaDownloadStatus,this.timer=null,this.timeout=3e4,"A server error has occurred'
        w = gen.terms_wait_of(Fw(js), "rootfs.pak", "usr/palm/applications/com.webos.app.eula")
        self.assertEqual(w["s"], 30)
        self.assertIn("rootfs.pak:/usr/palm/applications/com.webos.app.eula/main.js", w["source"])
        self.assertIsNone(gen.terms_wait_of(Fw(b"this.timeout=3e4,"), "rootfs.pak", "x"))
        self.assertIsNone(gen.terms_wait_of(Fw(b""), "rootfs.pak", "x"))

    def test_not_present(self):
        """An app the table has but sam does not know at run time: not launched, its own FAIL."""
        L = (
            'appinfo={"returnValue":false,"errorCode":-101,"errorText":"no app"}\npresent=no\n'
            + state("com.webos.app.livetv")
        )
        row = dict(
            self.ROW, source="rootfs.pak:/usr/palm/applications/com.palm.app.settings/appinfo.json"
        )
        c, s, why = tvsuite.judge_app("settings", row, L, "", "")
        self.assertEqual((c, s), ("app.settings", "FAIL"))
        self.assertIn("app not present", why)
        self.assertIn("rootfs.pak:/usr/palm", why)

    def test_overlay_in_front_by_the_compositor(self):
        L = LAUNCHED + state(
            "com.webos.app.livetv",
            lsm_fg='{"foregroundAppInfo":[{"appId":"com.webos.app.home"}]}',
            running=[("com.webos.app.home", "7")],
        )
        C = "gone_wait=0\n" + state("com.webos.app.livetv")
        row = dict(present=True, id="com.webos.app.home", type="native")
        self.assertEqual(tvsuite.judge_app("home", row, L, L, C, SHOT)[1], "PASS")

    def test_home_stays(self):
        row = dict(
            present=True,
            id="com.webos.app.home",
            type="native",
            stays=dict(source="appinfo.json: 2"),
        )
        L = LAUNCHED + state("com.webos.app.home", running=[("com.webos.app.home", "7")])
        before = (
            'close_before={"id":"com.webos.app.home","processid":"7"}\nclose={"returnValue":true}\n'
        )
        up = (
            before
            + "gone_wait=none\n"
            + state("com.webos.app.livetv", running=[("com.webos.app.home", "7")])
        )
        c, s, why = tvsuite.judge_app("home", row, L, L, up, SHOT)
        self.assertEqual(s, "PASS", why)
        self.assertIn("stays up", why)
        respawned = (
            before
            + "gone_wait=none\n"
            + state("com.webos.app.livetv", running=[("com.webos.app.home", "9")])
        )
        self.assertIn("respawned", tvsuite.judge_app("home", row, L, L, respawned, SHOT)[2])
        gone = before + "gone_wait=1\n" + state("com.webos.app.livetv", running=[])
        self.assertIn(
            "gone after closeByAppId", tvsuite.judge_app("home", row, L, L, gone, SHOT)[2]
        )

    def test_failures(self):
        ok = LAUNCHED + state("com.palm.app.settings", running=[("com.palm.app.settings", "")])
        gone = "gone_wait=1\n" + state("x")
        refused = 'launch={"returnValue":false,"errorText":"no app"}\nfront_wait=none\n' + state(
            "x"
        )
        self.assertIn(
            "launch refused", tvsuite.judge_app("settings", self.ROW, refused, "", gone, SHOT)[2]
        )
        late = LAUNCHED.replace("front_wait=3", "front_wait=none") + state("com.webos.app.livetv")
        self.assertIn(
            "not in front", tvsuite.judge_app("settings", self.ROW, late, "", gone, SHOT)[2]
        )
        crashed = state("com.webos.app.livetv", running=[])
        why = tvsuite.judge_app("settings", self.ROW, ok, crashed, gone, SHOT)[2]
        self.assertIn("not in front after the keys", why)
        self.assertIn("crashed", why)
        wam = state("com.palm.app.settings", running=[("com.palm.app.settings", "")], wam="101")
        self.assertIn(
            "WebAppMgr restarted", tvsuite.judge_app("settings", self.ROW, ok, wam, gone, SHOT)[2]
        )
        black = dict(size=[1920, 1080], nonblack=0.001)
        self.assertIn("black", tvsuite.judge_app("settings", self.ROW, ok, ok, gone, black)[2])
        stays = "gone_wait=none\n" + state("com.palm.app.settings")
        self.assertIn(
            "still running", tvsuite.judge_app("settings", self.ROW, ok, ok, stays, SHOT)[2]
        )
        native = dict(present=True, id="com.webos.app.hdmi1", type="native")
        L = LAUNCHED + state("com.webos.app.hdmi1", running=[("com.webos.app.hdmi1", "10")])
        A = state("com.webos.app.hdmi1", running=[("com.webos.app.hdmi1", "11")])
        self.assertIn("respawned", tvsuite.judge_app("hdmi1", native, L, A, gone, SHOT)[2])

    def test_headless_by_design(self):
        row = dict(
            present=True,
            id="com.palm.app.settings",
            type="web",
            headless=dict(runs=False, source="a web app: no WebAppMgr headless"),
        )
        L = "launch=\nfront_wait=none\n" + state(None)
        c, s, why = tvsuite.judge_app(
            "settings", row, L, state(None), "gone_wait=0\n" + state(None), None, "headless"
        )
        self.assertEqual(s, "PASS", why)
        self.assertIn("absent by design", why)
        # a process that came and went before the look passes too
        up = LAUNCHED + state(None, running=[("com.palm.app.settings", "9")])
        self.assertEqual(
            tvsuite.judge_app("settings", row, up, state(None), "", None, "headless")[1], "PASS"
        )
        self.assertEqual(
            tvsuite.judge_app("settings", row, up, up, "", None, "headless")[1], "FAIL"
        )
        dead = state(None).replace('"returnValue": true', '"returnValue": false')
        self.assertIn(
            "did not answer", tvsuite.judge_app("settings", row, L, dead, "", None, "headless")[2]
        )

    def test_crash_reports(self):
        row = dict(present=True, id="com.webos.app.mystarter", type="qml")
        L = LAUNCHED + state(
            "com.webos.app.mystarter",
            running=[("com.webos.app.mystarter", "")],
            extra="crashes=tPRM.10 \n",
        )
        A = state(
            "com.webos.app.mystarter",
            running=[("com.webos.app.mystarter", "")],
            extra="crashes=tPRM.10 tPRM.11 qml-runner.12 \n",
        )
        C = "gone_wait=1\n" + state(
            "com.webos.app.livetv", extra="crashes=tPRM.10 tPRM.11 qml-runner.12 \n"
        )
        c, s, why = tvsuite.judge_app("home", row, L, A, C, SHOT, before={"tPRM.10"})
        self.assertEqual(s, "FAIL")
        self.assertIn("crash reports qml-runner.12", why)
        self.assertIn("other crash reports meanwhile: tPRM.11", why)
        A2 = A.replace(" qml-runner.12", "")
        c, s, why = tvsuite.judge_app("home", row, L, A2, C.replace(" qml-runner.12", ""), SHOT)
        self.assertEqual(s, "PASS", why)
        self.assertIn("tPRM.11", why)
        native = dict(type="native", main="file:///usr/bin/com.webos.app.inputcommon")
        self.assertEqual(
            tvsuite.crashed(native, {"com.webos.app.i.5", "tPRM.1"}), ["com.webos.app.i.5"]
        )

    def test_expected_browser_crashes(self):
        # the browser's process is the one its launcher script execs (the expected table's process)
        row = dict(
            present=True,
            id="com.webos.app.browser",
            type="native_builtin",
            main="run_webbrowser",
            process=dict(name="chrome"),
            headless=dict(runs=False, source="no compositor"),
        )
        app = [("com.webos.app.browser", "7")]
        L = LAUNCHED + state("com.webos.app.browser", running=app)
        abort = (
            "crashsig.7=chrome 6 __libc_do_syscall+0x5 __cxa_pure_virtual+0x12 "
            "_ZN7Browser33OnFirstUseErrorReportDialogClosedEbRKNSt7__cxx1112basic_stringItN4base18"
            "string16_internals20string16_char_traitsESaItEEE+0x6e _ZN7Browser12CloseBrowserEb+0x1be\n"
        )
        C = "gone_wait=1\n" + state("com.webos.app.home", extra="crashes=chrome.7 \n" + abort)
        c, s, why = tvsuite.judge_app("browser", row, L, L, C, SHOT, target="k6lp-jhericurl")
        self.assertEqual(s, "PASS", why)
        self.assertIn("expected crash report chrome.7", why)
        # the same report on another target, or another signature on W20L, fails
        c, s, why = tvsuite.judge_app("browser", row, L, L, C, SHOT, target="k7lp-kisscurl")
        self.assertEqual(s, "FAIL")
        self.assertIn("crash reports chrome.7", why)
        C2 = "gone_wait=1\n" + state(
            "com.webos.app.home",
            extra="crashes=chrome.7 \ncrashsig.7=chrome 11 TEEC_CloseSession+0x30\n",
        )
        c, s, why = tvsuite.judge_app("browser", row, L, L, C2, SHOT, target="k6lp-jhericurl")
        self.assertEqual(s, "FAIL")
        # headless: the app cannot run; its no-display crash is LG's, any other crash fails
        HL = LAUNCHED + state("", running=app)
        HA = state(
            "",
            extra="crashes=chrome.7 \ncrashsig.7=chrome 11 _ZN7display7DisplayC2ERKS0_+0x3 "
            "_ZN5views26DesktopFactoryOzoneWayland19CreateDesktopScreenEv+0x82\n",
        )
        c, s, why = tvsuite.judge_app(
            "browser", row, HL, HA, "", None, "headless", set(), "k5lp-goldilocks2"
        )
        self.assertEqual(s, "PASS", why)
        self.assertIn("expected crash report chrome.7", why)
        c, s, why = tvsuite.judge_app(
            "browser",
            row,
            HL,
            HA.replace("+0x3", "+0x9"),
            "",
            None,
            "headless",
            set(),
            "k5lp-goldilocks2",
        )
        self.assertEqual(s, "FAIL")
        self.assertIn("crash reports chrome.7", why)

    def test_closed_base_app_comes_back(self):
        row = dict(present=True, id="com.webos.app.livetv", type="native")
        L = LAUNCHED + state("com.webos.app.livetv", running=[("com.webos.app.livetv", "n-807")])
        C = "gone_wait=1\n" + state(
            "com.webos.app.livetv", running=[("com.webos.app.livetv", "n-1895")]
        )
        c, s, why = tvsuite.judge_app("livetv", row, L, L, C, SHOT)
        self.assertEqual(s, "PASS", why)
        self.assertIn("back as pid n-1895", why)

    def test_headless(self):
        row = dict(present=True, id="com.webos.app.livetv", type="native")
        row["headless"] = dict(runs=True, source="test")
        L = LAUNCHED + state(None, running=[("com.webos.app.livetv", "10")])
        C = "gone_wait=2\n" + state(None)
        self.assertEqual(tvsuite.judge_app("livetv", row, L, L, C, None, "headless")[1], "PASS")
        A = state(None, running=[("com.webos.app.livetv", "12")])
        self.assertIn("respawned", tvsuite.judge_app("livetv", row, L, A, C, None, "headless")[2])

    def test_launcher_key(self):
        row = dict(present=True, id=None, kind="key")
        shown = state(
            "com.webos.app.livetv", lsm_state='{"currentState":"home","returnValue":true}'
        )
        hidden = state(
            "com.webos.app.livetv", lsm_state='{"currentState":"none","returnValue":true}'
        )
        self.assertEqual(tvsuite.judge_app("home", row, shown, shown, hidden, SHOT)[1], "PASS")
        self.assertIn("still shown", tvsuite.judge_app("home", row, shown, shown, shown, SHOT)[2])
        self.assertIn(
            "not in front", tvsuite.judge_app("home", row, hidden, shown, hidden, SHOT)[2]
        )

    def test_install(self):
        inst = (
            'devmode_enabled=yes\ninstall={"subscribed":true} {"details":{"state":"installing"}} '
            '{"details":{"state":"installed"}}\nappinfo={"returnValue":true,"appInfo":{}}\nTV FACTS END\n'
        )
        self.assertEqual(tvsuite.judge_install(inst)[1], "PASS")
        self.assertEqual(
            tvsuite.judge_install(inst.replace('"installed"', '"install failed"'))[1], "FAIL"
        )

    def test_install_listed_after_a_delay(self):
        inst = (
            'devmode_enabled=yes\ninstall={"details":{"state":"installed"}}\n'
            'appinfo.wait=1.0\nappinfo={"returnValue":true,"appInfo":{}}\nTV FACTS END\n'
        )
        row = tvsuite.judge_install(inst)
        self.assertEqual(row[1], "PASS")
        self.assertIn("after 1.0 s", row[2])

    def test_install_never_listed(self):
        inst = (
            'devmode_enabled=yes\ninstall={"details":{"state":"installed"}}\n'
            "app_listed=never\nappinfo.wait=10.0\n"
            'appinfo={"returnValue":false,"errorText":"Invalid appId specified"}\nTV FACTS END\n'
        )
        row = tvsuite.judge_install(inst)
        self.assertEqual(row[1], "FAIL")
        self.assertIn("never listed", row[2])


class DrawTest(unittest.TestCase):
    def paint(self, mode, size=(1280, 720), drop=None, black=False, nowebgl=False):
        from PIL import Image, ImageDraw

        pat = tvsuite.pattern()
        W, H = size
        im = Image.new(
            "RGB",
            size,
            (0, 0, 0) if black else tuple(pat["nowebgl"] if nowebgl else pat["modes"][mode]),
        )
        d = ImageDraw.Draw(im)
        if not (black or nowebgl):
            for p in pat["patches"]:
                if p["name"] == drop:
                    continue
                x, y, w, h = p["rect"]
                d.rectangle([x * W, y * H, (x + w) * W - 1, (y + h) * H - 1], fill=tuple(p["rgb"]))
        path = os.path.join(self.tmp, f"{mode}.png")
        im.save(path)
        return tvsuite.image_facts(path)

    def setUp(self):
        import tempfile

        self.tmp = tempfile.mkdtemp()

    def test_pattern_and_judge(self):
        for mode in ("canvas", "webgl"):
            self.assertEqual(tvsuite.judge_draw(mode, self.paint(mode))[1], "PASS", mode)
            self.assertEqual(
                tvsuite.judge_draw(mode, self.paint(mode, (1920, 1080)))[1], "PASS", mode
            )
        why = tvsuite.judge_draw("canvas", self.paint("canvas", drop="green"))[2]
        self.assertIn("green", why)
        self.assertIn("black", tvsuite.judge_draw("canvas", self.paint("canvas", black=True))[2])
        self.assertIn("no WebGL", tvsuite.judge_draw("webgl", self.paint("webgl", nowebgl=True))[2])
        # the other mode's background: a stale frame does not pass
        self.assertIn("background", tvsuite.judge_draw("webgl", self.paint("canvas"))[2])
        self.assertEqual(tvsuite.judge_draw("canvas", dict(error="x"))[1], "FAIL")

    def splash(self, spinner=True):
        from PIL import Image, ImageDraw

        im = Image.new("RGB", (1920, 1080), tvsuite.SPLASH_RGB)
        if spinner:
            ImageDraw.Draw(im).ellipse([930, 510, 990, 570], fill=(255, 255, 255))
        path = os.path.join(self.tmp, "splash.png")
        im.save(path)
        return tvsuite.image_facts(path)

    def test_splash_is_detected_and_fails(self):
        img = self.splash()
        self.assertTrue(tvsuite.is_splash(img))
        self.assertFalse(tvsuite.is_splash(self.paint("webgl")))
        self.assertFalse(tvsuite.is_splash(self.paint("canvas")))
        self.assertFalse(tvsuite.is_splash(dict(error="x")))
        self.assertFalse(tvsuite.is_splash(None))
        item = tvsuite.judge_draw("webgl", img)
        self.assertEqual(item[1], "FAIL")
        self.assertIn("never shown", item[2])

    def test_wait_shown(self):
        clock = [0.0]
        slept = []

        def sleep(s):
            slept.append(s)
            clock[0] += s

        # the splash for 3 grabs, then the pattern: the pattern is judged
        shots = [self.splash(), self.splash(), self.splash(), self.paint("webgl")]
        img = tvsuite.wait_shown(lambda: shots.pop(0), 20, lambda: clock[0], sleep)
        self.assertEqual(len(slept), 3)
        self.assertNotIn("never_shown", img)
        self.assertEqual(tvsuite.judge_draw("webgl", img)[1], "PASS")
        # the splash stays: FAIL after the limit, with the reason
        clock[0], calls = 0.0, []
        img = tvsuite.wait_shown(
            lambda: calls.append(1) or self.splash(), 5, lambda: clock[0], sleep
        )
        self.assertEqual(img["never_shown"], 5)
        self.assertEqual(len(calls), 6)
        item = tvsuite.judge_draw("webgl", img)
        self.assertEqual(item[1], "FAIL")
        self.assertIn("after 5 s", item[2])
        # an error or no screenshot is returned as it is, no waiting
        self.assertEqual(tvsuite.wait_shown(lambda: None, 5, lambda: 0.0, sleep), None)

    def test_app_and_judge_share_the_pattern(self):
        with open(os.path.join(tvsuite.TEST_APP_DIR, "index.html")) as f:
            html = f.read()
        self.assertIn('src="pattern.js"', html)
        with open(os.path.join(tvsuite.TEST_APP_DIR, "appinfo.json")) as f:
            self.assertEqual(json.load(f)["id"], tvsuite.TEST_APP)
        self.assertEqual(set(tvsuite.pattern()["modes"]), {"canvas", "webgl"})


TEE_ROW = dict(
    tee=dict(
        clients=[
            "rootfs.pak:/usr/bin/tee-supplicant",
            "bsppart.pak:/bsp/usr/lib/libkadaptor.so.1.0.0",
        ],
        tas=["82d6c0db-17b2-4ffc-b8ead3d5afc0e753", "db746f3c-a412-260c-df7a-f02ead429afa"],
        source="test",
    )
)


def tee_guest(huk, crashes="", tamper=None):
    """tv.sh tee's facts as rtk.ko's TA (teeref) would make them under huk (bytes): tamper names an
    answer to spoil."""
    P = tvsuite.PROBE
    n = lambda d: len(d) + teeref.BLOB_EXTRA  # noqa: E731
    header = tvsuite.struct_header(P["header"], len(P["inputs"]))
    data = bytes((i * 13 + 1) & 0xFF for i in range(72))
    box = bytes(32) + data[32:]
    nonce = os.urandom(16)
    key = teeref.cipher_key(huk, header, P["inputs"])
    ct = teeref.stream(key, nonce, box[32:])
    boxed = nonce + teeref._mac(key, b"tag", nonce, ct)[:16] + ct
    image = bytearray((i * 7 + 3) & 0xFF for i in range(P["image"]))
    image[:2] = b"SE"
    lines = [
        "tee_dev=char",
        "lib=/usr/lib/libkadaptor.so.1.0.0",
        f"open.{tvsuite.SSTORE_UUID}=0 0",
        "open.82d6c0db-17b2-4ffc-b8ead3d5afc0e753=0xffff0008 3",
        "open.db746f3c-a412-260c-df7a-f02ead429afa=0 4",
        "probe_open_rc=0",
        "sstore.checkvalid=0",
        "sstore.reencrypt=0 64",
        "sstore.reencrypt.roundtrip=ok",
        f"sstore.newdata=0 {len(P['newdata']) + 4}",
        f"sstore.newdata.out={teeref.new_data(huk, P['newdata_value'], P['newdata']).hex()}",
    ]
    lines += [f"sstore.unsupported.{c:#x}=0xffff000a" for c in (0x1619, 0x400, 0x401, 0x10000)]
    for name, d in (("clearkey", P["clearkey"]), ("key", P["key"])):
        if name == "key":
            lines.append(f"sstore.key.probe=0 {n(d)}")
        lines += [
            f"sstore.{name}=0 {n(d)}",
            f"sstore.{name}.blob={teeref.wrap(huk, d, os.urandom(16)).hex()}",
            f"sstore.{name}.len=0 {len(d)}",
            f"sstore.{name}.get=0 {len(d)}",
            f"sstore.{name}.roundtrip=ok",
            f"sstore.{name}.altered=0xffff3071",
        ]
    lines += [
        "sstore.cipher.encrypt=0 72",
        f"sstore.cipher.data={data.hex()}",
        f"sstore.cipher.enc={teeref.cipher(huk, header, P['inputs'], data).hex()}",
        "sstore.cipher.decrypt=0 72",
        "sstore.cipher.roundtrip=ok",
        "sstore.box.encrypt=0 72",
        f"sstore.box.data={box.hex()}",
        f"sstore.box.enc={boxed.hex()}",
        "sstore.box.decrypt=0 72",
        "sstore.box.roundtrip=ok",
        "sstore.box.altered=0xffff3071",
        "sstore.storemac=0 32",
        f"sstore.storemac.mac={teeref.store_mac(huk, bytes(image)).hex()}",
        "sstore.storecheck=0",
        "sstore.storecheck.altered=0xffff3071",
        "sstore.hmac=0 32",
        f"sstore.hmac.tag={teeref.hmac_of(huk, 4, P['hmac'], P['hmac_p2']).hex()}",
        "sstore.hmaccheck=0",
        "sstore.hmaccheck.altered=0xffff3071",
        "sstore.fails=0",
        "probe_sstore_rc=0",
        "crashes=",
        f"tee_crashes={crashes}",
        "TV FACTS END",
    ]
    if tamper:
        lines = [ln if not ln.startswith(tamper + "=") else tamper + "=0xffff000a" for ln in lines]
    return "\n".join(lines)


class TeeTest(unittest.TestCase):
    def test_stand_in_tas(self):
        """The stood-in TAs come from rtk.ko's own table: sstore and the histogram TA."""
        tas = tvsuite.stand_in_tas()
        self.assertEqual(tas[tvsuite.SSTORE_UUID], "sstore")
        self.assertEqual(tas["db746f3c-a412-260c-df7a-f02ead429afa"], "histogram")

    def test_reference(self):
        """teeref: what one HUK wraps only it opens; altered, not at all; the ciphers invert."""
        a, b = os.urandom(32), os.urandom(32)
        blob = teeref.wrap(a, b"secret", os.urandom(16))
        self.assertEqual(len(blob), 6 + 176)
        self.assertEqual(teeref.unwrap(a, blob), b"secret")
        self.assertIsNone(teeref.unwrap(b, blob))
        self.assertIsNone(teeref.unwrap(a, blob[:30] + bytes([blob[30] ^ 1]) + blob[31:]))
        h = tvsuite.struct_header((1, 12), 3)
        data = os.urandom(100)
        self.assertEqual(teeref.cipher(a, h, b"abc", teeref.cipher(a, h, b"abc", data)), data)
        self.assertNotEqual(teeref.cipher(a, h, b"abc", data), teeref.cipher(b, h, b"abc", data))
        self.assertEqual(len(teeref.new_data(a, 7, b"xyz")), 7)
        self.assertNotEqual(teeref.store_mac(a, bytes(64)), teeref.store_mac(b, bytes(64)))
        # the store's MAC leaves its own slot out
        img = bytearray(os.urandom(256))
        mac = teeref.store_mac(a, bytes(img))
        img[teeref.STORE_SLOT : teeref.STORE_SLOT + 32] = mac
        self.assertEqual(teeref.store_mac(a, bytes(img)), mac)

    def test_judge(self):
        huk = os.urandom(32)
        items = items_of(tvsuite.judge_tee(tee_guest(huk), TEE_ROW, huk.hex()))
        self.assertEqual({c for c, (st, _) in items.items() if st != "PASS"}, set(), items)
        self.assertIn("tee.open.82d6c0db-17b2-4ffc-b8ead3d5afc0e753", items)
        # a TA rtk.ko stands in for opens; item not found from it is a FAIL
        self.assertEqual(items["tee.open.histogram"][0], "PASS")
        self.assertNotIn("tee.open.db746f3c-a412-260c-df7a-f02ead429afa", items)
        unserved = items_of(
            tvsuite.judge_tee(
                tee_guest(huk).replace(
                    "open.db746f3c-a412-260c-df7a-f02ead429afa=0 4",
                    "open.db746f3c-a412-260c-df7a-f02ead429afa=0xffff0008 3",
                ),
                TEE_ROW,
                huk.hex(),
            )
        )
        self.assertEqual(unserved["tee.open.histogram"][0], "FAIL")
        # another VM's key: every derived answer fails
        other = items_of(tvsuite.judge_tee(tee_guest(huk), TEE_ROW, os.urandom(32).hex()))
        bad = {c for c, (st, _) in other.items() if st == "FAIL"}
        self.assertEqual(
            bad,
            {
                "tee.newdata.out",
                "tee.clearkey.blob",
                "tee.key.blob",
                "tee.cipher.enc",
                "tee.box.enc",
                "tee.storemac.mac",
                "tee.hmac.tag",
            },
        )
        self.assertEqual(
            items_of(tvsuite.judge_tee(tee_guest(huk), TEE_ROW, None))["tee.key.blob"][0], "FAIL"
        )
        crashed = items_of(
            tvsuite.judge_tee(tee_guest(huk, crashes="chrome.5733"), TEE_ROW, huk.hex())
        )
        self.assertEqual(crashed["tee.crashes"][0], "FAIL")
        self.assertIn("chrome.5733", crashed["tee.crashes"][1])
        spoilt = items_of(
            tvsuite.judge_tee(tee_guest(huk, tamper="sstore.checkvalid"), TEE_ROW, huk.hex())
        )
        self.assertEqual(spoilt["tee.checkvalid"][0], "FAIL")
        self.assertEqual(
            items_of(tvsuite.judge_tee("lib=dlopen failed\nTV FACTS END", TEE_ROW, huk.hex()))[
                "tee.client"
            ][0],
            "FAIL",
        )
        # a fact tee-probe did not print: a FAIL that names it, not a crash
        lost = items_of(
            tvsuite.judge_tee(
                "\n".join(
                    ln
                    for ln in tee_guest(huk).splitlines()
                    if not ln.startswith("sstore.clearkey.blob=")
                ),
                TEE_ROW,
                huk.hex(),
            )
        )
        self.assertEqual(
            lost["tee.clearkey.blob"],
            ("FAIL", "the blob opens to the data: tee-probe printed no sstore.clearkey.blob"),
        )
        # no /dev/tee0 (a firmware with a TEE client on a chip without rtk.ko's TEE): the device's FAIL alone
        gone = tvsuite.judge_tee(
            tee_guest(huk).replace(
                "tee_dev=char", "tee_dev=ls: /dev/tee0: No such file or directory"
            ),
            TEE_ROW,
            huk.hex(),
        )
        self.assertEqual(
            gone, [("tee.device", "FAIL", "/dev/tee0: ls: /dev/tee0: No such file or directory")]
        )

    def test_no_node_judge(self):
        """A chip with no TEE module (MStar): absent node, a clean ITEM_NOT_FOUND init, no crash."""
        row = dict(
            tee=dict(
                clients=["bsppart.pak:/bsp/usr/lib/libkadaptor.so"],
                tas=[],
                source="test",
                node=False,
                node_source="no module has tee=1",
            )
        )
        facts = (
            "tee_dev=ls: /dev/tee0: No such file or directory\nlib=/usr/lib/libkadaptor.so\n"
            f"open.{tvsuite.SSTORE_UUID}=init:0xffff0008\nprobe_open_rc=0\n"
            "sstore.fails=7\nprobe_sstore_rc=1\ntee_crashes=\nTV FACTS END"
        )
        items = items_of(tvsuite.judge_tee(facts, row))
        self.assertEqual(set(items), {"tee.device", "tee.init", "tee.crashes"})
        self.assertEqual({st for st, _ in items.values()}, {"PASS"}, items)
        crashed = items_of(tvsuite.judge_tee(facts.replace("tee_crashes=", "tee_crashes=x.1"), row))
        self.assertEqual(crashed["tee.crashes"][0], "FAIL")
        other = items_of(
            tvsuite.judge_tee(facts.replace("init:0xffff0008", "init:0xffff0000"), row)
        )
        self.assertEqual(other["tee.init"][0], "FAIL")
        # a node after all: the table is stale
        node = items_of(
            tvsuite.judge_tee(
                facts.replace("No such file or directory", "x").replace(
                    "tee_dev=ls: /dev/tee0: x", "tee_dev=char"
                ),
                row,
            )
        )
        self.assertEqual(node["tee.device"][0], "FAIL")
        # Realtek's row (node true) keeps the full checks
        huk = os.urandom(32)
        real = dict(tee=dict(TEE_ROW["tee"], node=True))
        self.assertIn("tee.key.blob", items_of(tvsuite.judge_tee(tee_guest(huk), real, huk.hex())))

    def test_no_ta_judge(self):
        """A chip with no module's TAs whose firmware has OP-TEE's client (lgemu.ko tee=1, MStar's
        LM21A family): a character device, every open TEEC_ERROR_ITEM_NOT_FOUND from the TEE, no
        crash."""
        row = dict(
            tee=dict(
                clients=["bsppart.pak:/bsp/usr/lib/libkadaptor.so"],
                tas=["f235e3dc-b4a5-11e8-96f8-529269fb1459"],
                source="test",
                node=True,
                node_source="lgemu.ko makes /dev/tee0 with no TA",
                node_tas=False,
            )
        )
        facts = (
            "tee_dev=char\nlib=/usr/lib/libkadaptor.so\n"
            f"open.{tvsuite.SSTORE_UUID}=0xffff0008 3\n"
            "open.f235e3dc-b4a5-11e8-96f8-529269fb1459=0xffff0008 3\nprobe_open_rc=0\n"
            "sstore.fails=7\nprobe_sstore_rc=1\ntee_crashes=\nTV FACTS END"
        )
        items = items_of(tvsuite.judge_tee(facts, row))
        self.assertEqual(
            set(items),
            {
                "tee.device",
                "tee.open.sstore",
                "tee.open.f235e3dc-b4a5-11e8-96f8-529269fb1459",
                "tee.crashes",
            },
        )
        self.assertEqual({st for st, _ in items.values()}, {"PASS"}, items)
        # no device: the device's FAIL alone
        gone = tvsuite.judge_tee(
            facts.replace("tee_dev=char", "tee_dev=ls: /dev/tee0: No such file or directory"), row
        )
        self.assertEqual([c for c, st, _ in gone], ["tee.device"])
        self.assertEqual(gone[0][1], "FAIL")
        # a TA that opened, or an init failure: FAIL
        opened = items_of(
            tvsuite.judge_tee(
                facts.replace(
                    f"{tvsuite.SSTORE_UUID}=0xffff0008 3", f"{tvsuite.SSTORE_UUID}=0x0 4"
                ),
                row,
            )
        )
        self.assertEqual(opened["tee.open.sstore"][0], "FAIL")
        crashed = items_of(tvsuite.judge_tee(facts.replace("tee_crashes=", "tee_crashes=x.1"), row))
        self.assertEqual(crashed["tee.crashes"][0], "FAIL")

    def test_skip_without_a_client(self):
        row = dict(
            tee=dict(
                clients=[], tas=[], source="no TEE client: none of the 900 ELF files names /dev/tee"
            )
        )
        self.assertEqual(tvsuite.judge_tee("", row), [("tee", "SKIP", row["tee"]["source"])])
        self.assertIsNone(tvsuite.tee_plan(row, "m3-goldilocks"))
        # tee-supplicant alone is no client library
        row = dict(tee=dict(clients=["rootfs.pak:/usr/bin/tee-supplicant"], tas=[], source="x"))
        self.assertIsNone(tvsuite.tee_plan(row, "k7lp-kisscurl"))

    def test_plan(self):
        """The library's path in the guest: bsppart's bsp/ is a lower layer at /."""
        self.assertEqual(
            tvsuite.tee_plan(TEE_ROW, "k7lp-kisscurl"),
            ("/usr/lib/libkadaptor.so.1.0.0", TEE_ROW["tee"]["tas"]),
        )

    def test_plan_missing_pak(self):
        """A client in a pak the VM does not attach fails with the pak and path, not as no client."""
        row = dict(tee=dict(clients=["nosuch.pak:/bsp/usr/lib/libkadaptor.so.0.1.0"], tas=[]))
        with self.assertRaises(ValueError) as e:
            tvsuite.tee_plan(row, "k7lp-kisscurl")
        self.assertIn("nosuch.pak", str(e.exception))
        self.assertIn("/bsp/usr/lib/libkadaptor.so.0.1.0", str(e.exception))

    def test_plan_firmware_paks(self):
        """W18A's ATSC firmware names its bsppart pak bsppart-atsc.pak: found among the paks of
        the firmware, not of the default (DVB) names."""
        fw = "05.50.70.01-HE_DTV_W18A_AFADATAA"
        try:
            found = probe.find_firmware(fw)
        except Exception:
            found = None
        if found is None:  # find_firmware answers None for a firmware no collection has
            self.skipTest("firmware not in this host's collections")
        row = expect_table()["lm18a-goldilocks"]
        with self.assertRaises(ValueError):
            tvsuite.tee_plan(row, "lm18a-goldilocks")
        plan = tvsuite.tee_plan(row, "lm18a-goldilocks", fw)
        self.assertEqual(plan[0], "/usr/lib/libkadaptor.so.0.1.0")

    def test_expect_table_tee(self):
        """Every target's row says whether its firmware has a TEE client, with the evidence."""
        table = expect_table()
        for target, row in table.items():
            self.assertTrue(row["tee"]["source"], target)
            try:
                plan = tvsuite.tee_plan(row, target)
            except ValueError:  # a firmware line's own pak (ATSC's), test_plan_firmware_paks
                self.assertTrue(any("-atsc.pak" in c for c in row["tee"]["clients"]), target)
                continue
            # a row with a client says whether the VM has the node: a chip module's with its TAs
            # (rtk.ko's tee=1), else lgemu.ko's with none where the rootfs has OP-TEE's
            # supplicant (node_tas false), else none
            if row["tee"]["clients"]:
                module = targets.tee_module(targets.by_name(target)) is not None
                bare = row["tee"].get("node_tas") is False
                self.assertFalse(module and bare, target)
                self.assertEqual(row["tee"].get("node", True), module or bare, target)
                self.assertEqual(
                    bare,
                    not module and f"rootfs.pak:/{targets.TEE_CLIENT}" in row["tee"]["clients"],
                    target,
                )
            # every Realtek firmware from webOS 4 on has a client library (others may: LM21A's; the
            # k2l, k2lp and k3lp of webOS 3 have none, as their rows' evidence says)
            if target.startswith("k") and not target.endswith(("-dreadlocks", "-dreadlocks2")):
                self.assertIsNotNone(plan, target)
            if plan:
                self.assertRegex(plan[0], r"^/usr/lib/lib[^/]+\.so[.0-9]*$", target)
        self.assertEqual(
            tvsuite.tee_plan(table["k7lp-kisscurl"], "k7lp-kisscurl")[0],
            "/usr/lib/libkadaptor.so.1.0.0",
        )


class DoutTest(unittest.TestCase):
    """The digital output mode facts (tv.sh dout_fact: /proc/rtk/dout of the Realtek stand-in)."""

    MAT = "format=MAT(AO_TRANSENC) nonpcm=1 channels=8 pcm_port=-1 changes=3 stream_channels=6 "
    PCM = "format=INIT(PASSTHROUGH) nonpcm=0 channels=2 pcm_port=0 changes=4 stream_channels=0 "

    def test_parse(self):
        f = tvsuite.parse(f"dout.run={self.MAT}\ndout.after={self.PCM}\n")
        self.assertEqual(
            tvsuite.dout_mode(f, "run"),
            {
                "format": "MAT(AO_TRANSENC)",
                "nonpcm": 1,
                "channels": 8,
                "pcm_port": -1,
                "changes": 3,
                "stream_channels": 6,
            },
        )
        self.assertEqual(tvsuite.dout_mode(f, "after")["pcm_port"], 0)
        self.assertEqual(
            tvsuite.dout_note(f, "run"), "digital out MAT(AO_TRANSENC) 8 ch non-PCM, 3 changes"
        )
        self.assertEqual(
            tvsuite.dout_note(f, "after"),
            "digital out INIT(PASSTHROUGH) 2 ch PCM (port 0 forced PCM), 4 changes",
        )

    def test_absent_or_malformed(self):
        for text in (
            "",
            "dout.run=",
            "dout.run=format=X nonpcm=1",
            "dout.run=" + self.MAT.replace("=8", "=x"),
        ):
            f = tvsuite.parse(text)
            self.assertIsNone(tvsuite.dout_mode(f, "run"), text)
            self.assertEqual(tvsuite.dout_note(f, "run"), "")


def float_wav(path, rows, mask=0, seconds=10.0):
    """A float WAV as the viewer writes a digital recording: channel c the sum of rows[c]'s
    {Hz: dB}."""
    import array
    import math
    import struct

    ch, n = len(rows), int(seconds * 48000)
    second = []
    for i in range(48000):
        for row in rows:
            second.append(
                sum(
                    10 ** (db / 20) * math.sin(2 * math.pi * f * i / 48000) for f, db in row.items()
                )
            )
    body = (array.array("f", second).tobytes() * int(seconds + 1))[: n * ch * 4]
    fmt = struct.pack("<HHIIHH", 0xFFFE if ch > 2 else 3, ch, 48000, 48000 * 4 * ch, 4 * ch, 32)
    if ch > 2:
        fmt += struct.pack("<HHI", 22, 32, mask) + bytes(16)
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 20 + len(fmt) + len(body)) + b"WAVE")
        f.write(b"fmt " + struct.pack("<I", len(fmt)) + fmt)
        f.write(b"data" + struct.pack("<I", len(body)) + body)


class OpusJudgeTest(unittest.TestCase):
    """The ndl step's Opus layout runs (judge_opus) on the speakers' mix, made here."""

    NDL = "ndl=api=ndl2-opus frames=0 fed_frames=0 chunks=500 fed_chunks=500 gaveup=0\n"
    SMP = "smp=opus units=399 refused=0\nsmp=frames=240 fed_ms=7967 gaveup=0\n"
    # the source channel each output channel carries: in place, and a WAVE-order header as written
    PLACED = (0, 1, 2, 3, 4, 5)
    AS_WRITTEN = (0, 2, 1, 5, 3, 4)

    def mix(self, carries, channels=6):
        tones = tvsuite.DOUT_TONES if channels == 6 else (440, 550)
        rows = []
        for side in (0, 1):
            rows.append(
                {
                    tones[s]: -30.0 + tvsuite.OPUS_MIX[channels][out][side]
                    for out, s in enumerate(carries)
                    if tvsuite.OPUS_MIX[channels][out][side] is not None
                }
            )
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "media.wav")
            float_wav(path, rows, 0, 8.0)
            return tvsuite.recording_facts(path)

    def judge(self, item, speaker, chip="o22", release="ombre"):
        text = self.SMP if "smp" in item else self.NDL
        media = dict(speaker=speaker, opus=["6 channels, from the header"])
        return tvsuite.judge_opus(item, chip, release, text, media)

    def test_every_channel_in_place(self):
        for item, channels in (("ndl.opus-51", 6), ("ndl.opus-smp-20", 2)):
            got = self.judge(item, self.mix(range(channels), channels))
            self.assertEqual(got[1], "PASS", got)

    def test_channels_swapped(self):
        got = self.judge("ndl.opus-smp-51", self.mix(self.AS_WRITTEN))
        self.assertEqual(got[1], "FAIL", got)

    def test_a_wave_order_header_by_the_target(self):
        item = "ndl.opus-smp-wav51"
        placed, written = self.mix(self.PLACED), self.mix(self.AS_WRITTEN)
        # O22 and M23 from ombre on read the header; before, and the others, they do not
        for chip, release, want, other in (
            ("o22", "ombre", written, placed),
            ("m23", "queue", written, placed),
            ("o22", "number1", placed, written),
            ("lm21ann", "ombre", placed, written),
            ("k8hpp", "queue", placed, written),
        ):
            self.assertEqual(self.judge(item, want, chip, release)[1], "PASS", (chip, release))
            self.assertEqual(self.judge(item, other, chip, release)[1], "FAIL", (chip, release))

    def test_plan(self):
        plan = tvsuite.opus_plan
        self.assertEqual(len(plan("o22", "ombre", ["ndl2"], ["normal"])), 5)
        self.assertEqual(
            [x[0] for x in plan("lm21ann", "ombre", ["ndl2"], ["normal"])],
            ["ndl.opus-51", "ndl.opus-20"],
        )
        self.assertEqual(plan("o18", "goldilocks", ["ndl1"], ["normal"]), [])
        self.assertEqual(plan("k6hp", "jhericurl", ["ndl2"], ["normal", "stockaudio"]), [])


class DoutJudgeTest(unittest.TestCase):
    """ndl.dout and ndl.dout-av (judge_ndl_dout) on recordings made here, good and bad."""

    OWN = [{f: -30.0} for f in tvsuite.DOUT_TONES]
    STEREO = [{f: -30.0 + db for f, db in side.items()} for side in tvsuite.DOUT_DOWNMIX]
    GAIN = 8231  # about -18 dB

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.made = {}

    def facts(self, rows, mask=0, seconds=8.0):
        key = repr((rows, mask, seconds))
        if key not in self.made:
            path = os.path.join(self.tmp.name, f"dout-{len(self.made)}-{len(rows)}ch.wav")
            float_wav(path, rows, mask, seconds)
            self.made[key] = tvsuite.recording_facts(path)
        return self.made[key]

    def speaker(self, rows=None):
        down = tvsuite.gain_db(self.GAIN)
        return self.facts([{f: db + down for f, db in r.items()} for r in rows or self.STEREO])

    MAT = "format=MAT(AO_TRANSENC) nonpcm=1 channels=8 pcm_port=-1 changes=1 stream_channels=6"
    PCM = "format=INIT(PASSTHROUGH) nonpcm=0 channels=2 pcm_port=4 changes=2 stream_channels=2"
    OPEN6 = "channel 3: digital output: 6 channels, channel-mask=(bitmask)0x000000000000003f"
    OPEN2 = "channel 4: digital output: 2 channels, channel-mask=(bitmask)0x0000000000000003"
    TO_MAT = "[AO] [eARC] DPHY: nonpcm(1), ch(8), source_sel(0)"
    TO_PCM = "[AO] [eARC] DPHY: nonpcm(0), ch(2), source_sel(0)"
    # the stand-in's log: MAT throughout, and the change to PCM
    STAYS = [(1.0, TO_MAT), (1.1, OPEN6), (9.0, "channel 3 closed: 9 chunks, 9 sent, 0 dropped")]
    SWITCHES = [
        (1.0, TO_MAT),
        (1.1, OPEN6),
        (1.3, TO_PCM),
        (1.31, "channel 3 closed: 2 chunks, 2 sent, 0 dropped"),
        (1.31, OPEN2),
        (9.0, "channel 4 closed: 9 chunks, 9 sent, 0 dropped"),
    ]

    def judge(
        self, check, digital, events=None, end=None, speaker=None, userland="native", **media
    ):
        """{item: (status, why)}"""
        api = dict(tvsuite.DOUT_RUNS)[check]
        av = check == "ndl.dout-av"
        events = (self.SWITCHES if av else self.STAYS) if events is None else events
        end = end or (self.PCM if av else self.MAT)
        text = f"ndl=api={api} frames=0 fed_frames=0 chunks=500 fed_chunks=500 gaveup=0\n"
        text += f"dout.start={self.PCM}\n" + "".join(f"dout.ev={t} {e}\n" for t, e in events)
        text += f"dout.run={end}\n"
        facts = dict(
            digital=digital,
            speaker=speaker or self.speaker(),
            gain=self.GAIN,
            mute=False,
            video=[dict(codec="h264", decoded=300)],
        )
        facts.update(media)
        got = tvsuite.judge_ndl_dout(check, text, facts, userland)
        return {item: (status, why) for item, status, why in got}

    def status(self, got):
        return {item: v[0] for item, v in got.items()}

    def test_audio_only_passes(self):
        got = self.judge("ndl.dout", [self.facts(self.OWN, 0x3F)])
        self.assertEqual(self.status(got), {"ndl.dout": "PASS"}, got)

    def test_av_passes_on_pcm(self):
        digital = [self.facts(self.OWN, 0x3F, 0.5), self.facts(self.STEREO)]
        for userland in ("native", "qemu-user"):
            got = self.judge("ndl.dout-av", digital, userland=userland)
            self.assertEqual(
                self.status(got), {"ndl.dout-av": "PASS", "ndl.dout-av-pcm": "PASS"}, got
            )

    def test_av_that_stayed_on_mat(self):
        digital = [self.facts(self.OWN, 0x3F)]
        for userland, pcm in (("native", "FAIL"), ("qemu-user", "SKIP")):
            got = self.judge("ndl.dout-av", digital, self.STAYS, self.MAT, userland=userland)
            self.assertEqual(self.status(got), {"ndl.dout-av": "PASS", "ndl.dout-av-pcm": pcm}, got)
            self.assertIn("MAT(AO_TRANSENC)", got["ndl.dout-av-pcm"][1])
        # what is heard on MAT is still judged
        swapped = [self.OWN[1], self.OWN[0], *self.OWN[2:]]
        got = self.judge(
            "ndl.dout-av", [self.facts(swapped, 0x3F)], self.STAYS, self.MAT, userland="qemu-user"
        )
        self.assertEqual(got["ndl.dout-av"][0], "FAIL", got)

    def test_sessions_follow_the_mode(self):
        pcm = self.facts(self.STEREO)
        closed = (9.0, "channel 4 closed: 9 chunks, 9 sent, 0 dropped")
        for events, why in (
            ([], "no digital session"),
            ([(1.0, self.TO_MAT), (1.1, self.OPEN2), closed], "the mode MAT"),
            ([(1.0, self.TO_PCM), (1.1, self.OPEN6)], "the mode PCM"),
            (
                [(1.0, self.TO_MAT), (1.1, self.OPEN6), (1.3, self.TO_PCM)],
                "was kept when the mode changed",
            ),
            (
                [
                    (1.0, self.TO_MAT),
                    (1.1, self.OPEN6),
                    (1.3, self.TO_PCM),
                    (5.0, "channel 3 closed: 9 chunks, 9 sent, 0 dropped"),
                    (5.0, self.OPEN2),
                ],
                "kept 3.7 s past a change",
            ),
            ([(1.0, self.TO_PCM), (1.1, self.OPEN6.replace("3f", "3f")), closed], "the mode PCM"),
        ):
            got = self.judge("ndl.dout-av", [pcm], events)
            self.assertEqual(got["ndl.dout-av"][0], "FAIL", why)
            self.assertIn(why, got["ndl.dout-av"][1])
        # a recording no session accounts for
        got = self.judge("ndl.dout-av", [self.facts(self.OWN, 0x3F), pcm], [(1.0, self.OPEN2)])
        self.assertIn("without a session", got["ndl.dout-av"][1])

    def test_audio_only_failures(self):
        swapped = [self.OWN[1], self.OWN[0], *self.OWN[2:]]
        leak = [{440: -30.0, 550: -55.0}, *self.OWN[1:]]
        quiet = [{440: -32.0}, *self.OWN[1:]]
        for digital, why in (
            ([], "got none"),
            ([self.facts(self.STEREO)], "got 2 ch"),
            ([self.facts(self.OWN, 0x3F), self.facts(self.STEREO)], "got 6 ch, 2 ch"),
            ([self.facts(swapped, 0x3F)], "440 Hz at -200.0"),
            ([self.facts(leak, 0x3F)], "550 Hz at -55.0 dBFS, not its tone"),
            ([self.facts(quiet, 0x3F)], "440 Hz at -32.0"),
            ([self.facts(self.OWN, 0x60F)], "channel mask 0x60f"),
            ([self.facts(self.OWN, 0x3F, 3.0)], "3.0 s of sound"),
        ):
            got = self.judge("ndl.dout", digital)["ndl.dout"]
            self.assertEqual(got[0], "FAIL", why)
            self.assertIn(why, got[1])

    def test_speaker_mix_judged(self):
        # a mix without the centre
        rows = [{440: -30.0, 880: -36.02}, self.STEREO[1]]
        own = [self.facts(self.OWN, 0x3F)]
        got = self.judge("ndl.dout", own, speaker=self.speaker(rows))
        self.assertIn("speaker left: 660 Hz", got["ndl.dout"][1])
        self.assertEqual(self.judge("ndl.dout", own, mute=True)["ndl.dout"][0], "FAIL")

    def test_av_failures(self):
        got = self.judge("ndl.dout-av", [self.facts(self.OWN, 0x3F)])
        self.assertEqual(got["ndl.dout-av-pcm"][0], "FAIL", got)
        got = self.judge("ndl.dout-av", [self.facts([{440: -30.0}, {550: -30.0}])])
        self.assertIn("digital left: 660 Hz", got["ndl.dout-av"][1])
        got = self.judge("ndl.dout-av", [self.facts(self.STEREO)], video=[])
        self.assertIn("no H.264", got["ndl.dout-av"][1])

    def test_no_summary_fails(self):
        got = tvsuite.judge_ndl_dout("ndl.dout-av", "ndl=launch {}\nwait=60\n", {})
        self.assertEqual([s for _, s, _ in got], ["FAIL", "FAIL"])

    def test_plan(self):
        full = list(tvsuite.DOUT_RUNS)
        layers = ["normal", "gl", "devmode", "stockaudio"]
        self.assertEqual(tvsuite.dout_plan("k6hp", layers, ["ndl2"]), full)
        for chip, have, run in (
            ("k6hp", layers[:3], ["ndl2"]),
            ("k6lp", layers, ["ndl2"]),
            ("k6hp", layers, ["ndl1"]),
        ):
            self.assertEqual(tvsuite.dout_plan(chip, have, run), [])


class AudioTest(unittest.TestCase):
    ROW = dict(
        service=tvsuite.AUDIO_SERVICE,
        api=dict(present=True, source="test"),
        webaudio=dict(present=True, source="test"),
        alsa_hw=dict(present=True, device="hw:0,6", source="test"),
    )

    def wav(self, parts):
        """A recording like QEMU's wavcapture: (Hz or 0 for silence, seconds, dBFS peak) parts."""
        import math
        import struct
        import tempfile
        import wave

        f = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        f.close()
        self.addCleanup(os.unlink, f.name)
        frames = bytearray()
        for hz, sec, db in parts:
            a = 32767 * 10 ** (db / 20)
            for i in range(int(sec * 44100)):
                s = int(a * math.sin(2 * math.pi * hz * i / 44100)) if hz else 0
                frames += struct.pack("<hh", s, s)
        with wave.open(f.name, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(bytes(frames))
        return f.name

    def facts(self, vols=(10, 5, 5), muted=(False, False, True), hw="rc=0", sounds=None):
        """tv.sh audio's output; sounds: {phase: lgemu.ko's line while its tone played}."""
        names = [n for n, _ in tvsuite.AUDIO_PHASES]
        lines = [f"sound.{n}={line}" for n, line in (sounds or {}).items()] + [
            "pulse=100",
            'warm.down={"returnValue":true}',
            'warm.up={"returnValue":true}',
            "hw.suspend_wait=3",
            "play.hw=" + hw,
        ]
        for n, v, m in zip(names, vols, muted):
            lines.append(
                'vol.%s={"returnValue":true,"volume":%d,"muted":%s}'
                % (n, v, "true" if m else "false")
            )
            lines.append("play.%s=rc=0" % n)
        lines += ['down.%d={"returnValue":true}' % i for i in range(tvsuite.AUDIO_STEPS)]
        return "\n".join(lines + ["TV FACTS END"])

    def test_tones_and_judge(self):
        hz = dict(tvsuite.AUDIO_PHASES)
        alsa = dict(tvsuite.ALSA_TONES)
        rec = self.wav(
            [
                (hz["native"], 2, -47),
                (0, 1, 0),
                (alsa["hw"], 2, -30),
                (0, 1, 0),
                (hz["down"], 2, -62),
                (0, 2, 0),
            ]
        )
        tf = tvsuite.tone_facts(
            rec, [f for _, f in tvsuite.AUDIO_PHASES + tvsuite.ALSA_TONES] + [tvsuite.WEBAUDIO_HZ]
        )
        self.assertAlmostEqual(tf["tones"][str(hz["native"])]["dbfs"], -50.0, delta=0.1)
        self.assertEqual(tf["tones"][str(hz["muted"])]["seconds"], 0)
        web = self.wav([(tvsuite.WEBAUDIO_HZ, 2, -47)])
        wf = tvsuite.tone_facts(web, [tvsuite.WEBAUDIO_HZ])
        items = tvsuite.judge_audio((self.facts(), tf), ("TV FACTS END", wf), self.ROW)
        self.assertEqual(
            {i: s for i, s, _ in items},
            {
                "audio.native": "PASS",
                "audio.volumeDown": "PASS",
                "audio.muted": "PASS",
                "audio.alsa-hw": "PASS",
                "audio.webaudio": "PASS",
            },
        )

    def test_full_scale_card_as_a_player_plays_it(self):
        """The card at full scale in every phase: each tone judged at the gain lgemu.ko reported
        while it played (sound.NAME), as a player following the TV's volume plays it; the WebAudio
        tone against the native one as recorded (the same TV volume)."""
        hz = dict(tvsuite.AUDIO_PHASES)
        alsa = dict(tvsuite.ALSA_TONES)
        rec = self.wav(
            [
                (hz["native"], 2, -12),
                (0, 1, 0),
                (alsa["hw"], 2, -12),
                (0, 1, 0),
                (hz["down"], 2, -12),
                (0, 1, 0),
                (hz["muted"], 2, -12),
            ]
        )
        tf = tvsuite.tone_facts(
            rec, [f for _, f in tvsuite.AUDIO_PHASES + tvsuite.ALSA_TONES] + [tvsuite.WEBAUDIO_HZ]
        )
        sounds = {
            "native": "level=0x7300 mute=0 gain=16422",
            "hw": "level=0x7300 mute=0 gain=16422",
            "down": "level=0x5c00 mute=0 gain=1165",
            "muted": "level=0x5c00 mute=1 gain=0",
        }
        web = self.wav([(tvsuite.WEBAUDIO_HZ, 2, -12)])
        wf = tvsuite.tone_facts(web, [tvsuite.WEBAUDIO_HZ])
        items = {
            i: (s, w)
            for i, s, w in tvsuite.judge_audio(
                (self.facts(sounds=sounds), tf), ("TV FACTS END", wf), self.ROW
            )
        }
        self.assertEqual({i: s for i, (s, _) in items.items()}, {
            "audio.native": "PASS",
            "audio.volumeDown": "PASS",
            "audio.muted": "PASS",
            "audio.alsa-hw": "PASS",
            "audio.webaudio": "PASS",
        })  # fmt: skip
        self.assertIn("22.98 dB lower", items["audio.volumeDown"][1])
        self.assertIn("at -27.", items["audio.native"][1])
        # without the lines the card is taken as it is: no volume after the PCM
        items = dict((i, s) for i, s, _ in tvsuite.judge_audio((self.facts(), tf), None, self.ROW))
        self.assertEqual(items["audio.volumeDown"], "FAIL")
        self.assertEqual(items["audio.muted"], "FAIL")

    def test_alsa(self):
        """aplay to the hw PCM heard; a busy PCM, one that returned 0 unheard, a missing row and
        an absent route."""
        hz = dict(tvsuite.AUDIO_PHASES)
        freqs = [f for _, f in tvsuite.AUDIO_PHASES + tvsuite.ALSA_TONES]
        rec = self.wav([(hz["native"], 2, -47), (0, 1, 0)])
        tf = tvsuite.tone_facts(rec, freqs)
        busy = "aplay: main:828: audio open error: Device or resource busy rc=1"
        items = {
            i: (s, w) for i, s, w in tvsuite.judge_audio((self.facts(hw=busy), tf), None, self.ROW)
        }
        self.assertEqual(items["audio.alsa-hw"][0], "FAIL")
        self.assertIn("busy", items["audio.alsa-hw"][1])
        self.assertIn("3 s waiting", items["audio.alsa-hw"][1])
        # returned 0 but nothing reached the card
        items = dict((i, s) for i, s, _ in tvsuite.judge_audio((self.facts(), tf), None, self.ROW))
        self.assertEqual(items["audio.alsa-hw"], "FAIL")
        row = dict(self.ROW, alsa_hw=dict(present=False, source="no usr/bin/aplay"))
        items = {i: (s, w) for i, s, w in tvsuite.judge_audio((self.facts(), tf), None, row)}
        self.assertEqual(items["audio.alsa-hw"], ("SKIP", "no usr/bin/aplay"))
        del row["alsa_hw"]
        items = {i: (s, w) for i, s, w in tvsuite.judge_audio((self.facts(), tf), None, row)}
        self.assertEqual(items["audio.alsa-hw"][0], "FAIL")

    def test_failures(self):
        hz = dict(tvsuite.AUDIO_PHASES)
        # no volume after the PCM: every phase at the same level, the muted one audible
        rec = self.wav(
            [
                (hz["native"], 2, -12),
                (0, 1, 0),
                (hz["down"], 2, -12),
                (0, 1, 0),
                (hz["muted"], 2, -12),
            ]
        )
        tf = tvsuite.tone_facts(rec, [f for _, f in tvsuite.AUDIO_PHASES])
        items = dict(
            (i, s)
            for i, s, _ in tvsuite.judge_audio((self.facts(vols=(10, 10, 10)), tf), None, self.ROW)
        )
        self.assertEqual(items["audio.volumeDown"], "FAIL")
        self.assertEqual(items["audio.muted"], "FAIL")
        self.assertNotIn("audio.readback", items)
        bad = tvsuite.judge_audio((self.facts(), dict(error="no tap")), None, self.ROW)
        self.assertTrue(all(s == "FAIL" for _, s, _ in bad))

    def test_webaudio_level(self):
        """A WebAudio stream on a sink with its own policy volume (W21P's pfeedback, -8.08 dB) is
        judged against paplay's tone plus that level."""
        web = self.wav([(tvsuite.WEBAUDIO_HZ, 2, -55.1)])
        wf = tvsuite.tone_facts(web, [tvsuite.WEBAUDIO_HZ])
        row = dict(
            self.ROW,
            webaudio=dict(present=True, source="test", level_db=-8.08, level_source="test"),
        )
        ((_, st, why),) = tvsuite.judge_webaudio(("TV FACTS END", wf), row, -50.0)
        self.assertEqual(st, "PASS", why)
        self.assertIn("expected -8.08", why)
        ((_, st, _),) = tvsuite.judge_webaudio(("TV FACTS END", wf), self.ROW, -50.0)
        self.assertEqual(st, "FAIL")

    LAUNCH_CRASHED = (
        "launch=\nfront_wait=none\nfront_id=\n"
        'sam_fg={"returnValue":true,"appId":"com.webos.app.livetv","processId":""}\n'
        'lsm_state={ "returnValue": true, "currentState": "alertView" }\n'
        "crashes=WebAppMgr.2248 \n"
        "crashsig.2248=WebAppMgr 6 __libc_do_syscall+0x5 poll+0x38 g_main_loop_run+0xbc\n"
        "uptime=230.48\nTV FACTS END\n"
    )

    def test_webaudio_names_crash_and_alert(self):
        """A launch that failed behind a crash alert names the crashed process, not a backtrace."""
        web = self.wav([(tvsuite.WEBAUDIO_HZ, 2, -55.1)])
        wf = tvsuite.tone_facts(web, [tvsuite.WEBAUDIO_HZ])
        ((_, st, why),) = tvsuite.judge_webaudio((self.LAUNCH_CRASHED, wf), self.ROW, -50.0)
        self.assertEqual(st, "FAIL")
        self.assertEqual(
            why, "the test app is not in front: WebAppMgr crashed (signal 6); an alert is up"
        )

    LAUNCH_HISTOGRAM = (
        "present=yes\nTerminated\nlaunch=\nfront_wait=none\nfront_id=\n"
        'sam_fg={"returnValue":true,"appId":"com.webos.app.livetv","processId":""}\n'
        'lsm_state={ "returnValue": true, "currentState": "alertView" }\n'
        "crashes=WebAppMgr.2234 \n"
        "crashsig.2234=WebAppMgr 6 __libc_do_syscall+0x5 poll+0x38 g_get_monotonic_time+0x624 "
        "g_main_loop_run+0xbc start_thread+0x11c __clone3+0x28\n"
        "uptime=234.83\nTV FACTS END\n"
    )

    def test_not_in_front_names_cause_for_histogram_launch(self):
        """The histogram launch behind a crash alert names the crash, not the backtrace tail."""
        self.assertEqual(
            tvsuite.not_in_front(self.LAUNCH_HISTOGRAM),
            "the test app is not in front: WebAppMgr crashed (signal 6); an alert is up",
        )

    def test_not_in_front_falls_back_to_the_tail(self):
        self.assertEqual(
            tvsuite.not_in_front("front_wait=none\nTV FACTS END\n"),
            "the test app is not in front: front_wait=none\nTV FACTS END",
        )

    def test_front_cause(self):
        f = tvsuite.parse(self.LAUNCH_CRASHED)
        self.assertEqual(tvsuite.front_cause(f), "WebAppMgr crashed (signal 6); an alert is up")
        alert = '{"currentState":"alertView"}'
        self.assertEqual(
            tvsuite.front_cause(dict(f, crashes="", lsm_state=alert)), "an alert is up"
        )
        home = '{"currentState":"home"}'
        self.assertEqual(
            tvsuite.front_cause(dict(f, lsm_state=home)), "WebAppMgr crashed (signal 6)"
        )
        self.assertEqual(tvsuite.front_cause(dict(f, crashes="", lsm_state="")), "")

    def test_master_readback(self):
        """webOS 5 on: the read-back is master/getVolume's volumeStatus."""
        a = tvsuite.answer(
            '{"volumeStatus":{"volume":10,"muteStatus":true,"soundOutput":"tv_speaker"},'
            '"returnValue":true}'
        )
        self.assertEqual(tvsuite.volume_of(a), (10, True))
        self.assertEqual(tvsuite.volume_of({"volume": 5, "muted": False}), (5, False))

    def test_skips(self):
        row = dict(
            api=dict(present=False, source="no audiod"),
            webaudio=dict(present=False, source="no engine"),
        )
        items = tvsuite.judge_audio(None, ("", None), row)
        self.assertTrue(all(s == "SKIP" for _, s, _ in items))
        self.assertIn("audio.webaudio", [i for i, _, _ in items])

    def test_expect_table_audio(self):
        """Every target's row has the Audio API and WebAudio with their evidence."""
        table = expect_table()
        for target, row in table.items():
            self.assertEqual(row["audio"]["service"], tvsuite.AUDIO_SERVICE, target)
            for k in ("api", "webaudio", "alsa_hw"):
                self.assertTrue(row["audio"][k]["source"], target)
            web = row["audio"]["webaudio"]
            if web["present"]:
                self.assertTrue(web["level_source"], target)
                # 0 dB as pcm_output, or the policy level of the device the engine opens
                self.assertLessEqual(web["level_db"], 0.0, target)
                self.assertEqual(
                    web["level_db"] == 0.0,
                    "at 0 dB" in web["level_source"]
                    or "audiod's policy level" not in web["level_source"],
                    target,
                )
            if row["audio"]["alsa_hw"]["present"]:
                self.assertRegex(row["audio"]["alsa_hw"]["device"], r"^hw:\d+,\d+$", target)
        self.assertEqual(table["k7lp-kisscurl"]["audio"]["webaudio"]["level_db"], -8.08)


CLIP = tvsuite.DECODE_CLIP
# where the smp and ndl apps' clip has its code on the whole screen of a 960x540 capture, as
# media_facts finds it (mediacode.code_at: centre, side, turn)
FULL = dict(code_at=[[0, 129.5, 123.5, 111.0, 0]], capture=[960, 540])


def web_dir(
    d,
    codec="h264",
    shown=int(CLIP * 25),
    pts=(0.0, CLIP - 0.04),
    eos=True,
    colours=True,
    audio=True,
    window=True,
    whole=True,
    quiet=False,
    codes="file.h264",
    number=1,
):
    """A web case's viewer directory as the web step's viewer leaves it: viewer.log, captures, media.wav;
    the captures with the clip's QR code (codes: its stream, None for none) as the clip has it,
    the audio with track number's DTMF marks (None: a tone without)."""
    import math
    import struct

    from beanjar import mediacode
    from PIL import Image

    helper = [
        "media 0: open video vdecsink (pid 9, channel 0, pad 0)",
        f"media 0: caps (video) video/x-{codec}, stream-format=avc",
        f"media 0: decoder {codec} (software)",
        f"decode 0 video session=1 (closed): {codec} sw packets={int(CLIP * 25)} decoded={int(CLIP * 25)} dropped=0 errors=0 decode=1.00 ms/packet",
    ]
    lines = [
        f"present 0 video session=1 (closed): received={shown} shown={shown} picked={shown} late_drops=0 lateness avg=1.0 max=2.0 ms pts={pts[0]:.3f}..{pts[1]:.3f} s"
    ]
    if eos:
        helper.append("media 0: end of stream (video)")
    if audio:
        helper += [
            "media 1: open audio adecsink (pid 9, channel 0, pad 0)",
            "media 1: decoder aac (software)",
            "decode 1 audio session=1 (closed): aac sw packets=900 decoded=900 dropped=0 errors=0 decode=0.01 ms/packet",
        ]
        lines.append(
            f"present 1 audio session=1 (closed): frames={int(CLIP * 48000)} slip avg=1.0 max=2.0 ms resyncs=0 nudges=0 underruns=0"
        )
    lines.append(
        f"video_packets={20 if window else 0} video_changes=2 video_draws={300 if window else 0} "
        f"video_pictures={300 if window else 0}"
    )
    for filename, contents in (("viewer.log", lines), ("media-helper.log", helper)):
        with open(os.path.join(d, filename), "w") as f:
            f.write("\n".join(contents) + "\n")
    if codes:
        qr = mediacode.write_qr(os.path.join(d, "qr"), codes, int(CLIP * 25))
    for i in range(int(CLIP)):
        im = Image.new("RGB", (960, 540), (32, 48, 64))
        if colours:
            # the clip's picture at the page's video rect (160,90 480x270 of a 960x540 capture):
            # testsrc2's six bars and the label box, its text moving; not whole: 1.5 times too large
            # from 40,23 into the rect, as a scaler window in the wrong place draws it
            pic = Image.new("RGB", (480, 270))
            for k, c in enumerate(
                ((255, 0, 0), (0, 255, 0), (255, 255, 0), (0, 0, 255), (255, 0, 255), (0, 255, 255))
            ):
                pic.paste(c, (k * 80, 0, (k + 1) * 80, 270))
            pic.paste((0, 0, 0), (100, 232, 380, 254))
            pic.paste((255, 255, 255), (120 + i * 10, 238, 200 + i * 10, 248))
            if not whole:
                pic = pic.resize((720, 405)).crop((-40, -23, 440, 247))
            if codes:
                # the frame's code as the clip has it in its corner (make-clips.sh: 5 pixels a
                # module at 60,54), at the capture's scale
                code = Image.open(qr % (i * 25 + 12)).convert("RGB")
                side = round(code.width * 2.5)
                pic.paste(code.resize((side, side), Image.NEAREST), (30, 27))
            im.paste(pic, (160, 90))
        im.save(os.path.join(d, f"shot-{i * 1000:06d}.ppm"))
    if codes:
        import shutil

        shutil.rmtree(os.path.join(d, "qr"))
    rate = 48000
    n = int(rate * CLIP)
    # the clip's 1 kHz tone at -18 dBFS and its marks; quiet: 36 dB down
    level = 0.016 if quiet else 1.0
    marks = mediacode._tones(mediacode.schedule(number, CLIP), n, rate) if number else [0.0] * n
    w = 2 * math.pi * 1000 / rate
    samples = []
    for i in range(n):
        v = level * (0.125 * math.sin(w * i) + marks[i]) if audio else 0.0
        samples += [v, v]
    with open(os.path.join(d, "media.wav"), "wb") as f:
        data = struct.pack("<%df" % (2 * n), *samples)
        f.write(
            b"RIFF"
            + struct.pack("<I", 36 + len(data))
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 3, 2, rate, rate * 8, 8, 32)
            + b"data"
            + struct.pack("<I", len(data))
            + data
        )


class SoundGainTest(unittest.TestCase):
    """The web check's audio floor follows the TV's gain in sound-status (Q16, 65536 unity)."""

    def test_parse(self):
        ss = tvsuite.sound_status
        self.assertEqual(ss("level=0x1 mute=0 gain=2117\n"), (2117, False))
        self.assertEqual(ss("gain=10 mute=0\nlevel=0x2 mute=1 gain=0\n"), (0, True))
        self.assertEqual(ss("gain=99999\n"), (65536, False))
        self.assertEqual(ss("gain=5\ngain=7"), (5, False))  # the last line is not whole
        self.assertIsNone(ss(""))
        self.assertIsNone(ss(None))

    def test_unity(self):
        ok, why = tvsuite.judge_media_level(-30.0, (65536, False))
        self.assertTrue(ok, why)
        self.assertFalse(tvsuite.judge_media_level(-45.0, (65536, False))[0])
        self.assertFalse(tvsuite.judge_media_level(None, None)[0])

    def test_tv_volume(self):
        ok, why = tvsuite.judge_media_level(-53.3, (2117, False))  # -29.8 dB
        self.assertTrue(ok, why)
        self.assertIn("gain 2117", why)
        self.assertFalse(tvsuite.judge_media_level(-71.0, (2117, False))[0])

    def test_mute(self):
        ok, why = tvsuite.judge_media_level(None, (2117, True))
        self.assertFalse(ok)
        self.assertIn("muted", why)
        self.assertFalse(tvsuite.judge_media_level(-20.0, (0, False))[0])
        self.assertIn("yet -20.0", tvsuite.judge_media_level(-20.0, (0, True))[1])

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_web_reads_the_file(self):
        import tempfile

        page = tvsuite.page_facts(PAGE)
        for status, verdict, text in (
            (None, "FAIL", "-inf"),  # no file: unity; set below to a quiet recording
            ("level=0x1 mute=0 gain=2117\n", "PASS", "gain 2117"),
            ("level=0x1 mute=1 gain=0\n", "FAIL", "muted"),
        ):
            with tempfile.TemporaryDirectory() as d:
                web_dir(d, quiet=status is None or "gain=2117" in status)
                if status:
                    with open(os.path.join(d, "sound-status"), "w") as f:
                        f.write(status)
                m = tvsuite.media_facts(d)
                item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)
            if status is None:
                self.assertEqual(m["gain"], 65536)
                self.assertEqual(item[1], "FAIL")
                self.assertIn("recorded media audio", item[2])
            else:
                self.assertEqual(item[1], verdict, item)
                self.assertIn(text, item[2])


PAGE = """page=start file media/file-h264.mp4
page=canPlayType "video/mp4; codecs=\\"avc1.4d401f, mp4a.40.2\\"" = "probably"
page=event loadedmetadata t=0.000 size=960x540 duration=8
page=event playing t=0.000
page=time t=1.010
page=time t=19.980
page=event ended t=20.000
page=end ended top=20.000 t=20.000 paused=false ended=true error=none events=playing@0.0,ended@20.0
crashes=
TV FACTS END
"""


class DecodeTest(unittest.TestCase):
    def facts(self, **kw):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            web_dir(d, **kw)
            return tvsuite.media_facts(d)

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_pass(self):
        m = self.facts()
        self.assertEqual(m["pictures"], 10)
        self.assertEqual(m["moving"], 9)
        self.assertEqual(m["whole"], 10)
        self.assertEqual([c[1:] for c in m["codes"][:2]], [["file.h264", 12], ["file.h264", 37]])
        self.assertEqual([x[1:] for x in m["marks"][:2]], [[1, 0], [1, 1]])
        self.assertGreater(m["wav_db"], -40)
        page = tvsuite.page_facts(PAGE)
        self.assertEqual(page["end"], "ended")
        self.assertEqual(
            page["canplay"], {'video/mp4; codecs="avc1.4d401f, mp4a.40.2"': "probably"}
        )
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)
        self.assertEqual(item[1], "PASS", item)

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_sound_on_the_card(self):
        """No helper sink played (playsink took PulseAudio): the card's recording counts, at the
        card's level and seconds; a silent or quiet card fails; the helper path is as before."""
        page = tvsuite.page_facts(PAGE)

        def judge(**card):
            m = self.facts(audio=False)
            m.update({"marks": [[float(i), 1, i] for i in range(10)]}, **card)
            return tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)

        item = judge(card_db=-30.0, card_s=10.0)
        self.assertEqual(item[1], "PASS", item)
        self.assertIn("the sound card", item[2])
        item = judge(card_db=-30.0, card_s=10.0, marks=[])
        self.assertEqual(item[1], "FAIL")
        self.assertIn("no DTMF heard", item[2])
        item = judge(card_db=None, card_s=0.0)
        self.assertEqual(item[1], "FAIL")
        self.assertIn("sound card audio -inf dBFS", item[2])
        item = judge(card_db=-60.0, card_s=10.0)
        self.assertEqual(item[1], "FAIL")
        self.assertIn("sound card audio -60.0 dBFS", item[2])
        # the card plays at full scale: judged as a player following the TV's volume plays it, at
        # a low TV gain (volume 10, -35 dB) a card at -25 dBFS plays at -60, loud enough for it
        item = judge(card_db=-25.0, card_s=10.0, gain=1165)
        self.assertEqual(item[1], "PASS", item)
        self.assertIn("(the sound card), -60.0 dBFS (TV gain 1165", item[2])
        item = judge(card_db=-60.0, card_s=10.0, gain=1165)
        self.assertEqual(item[1], "FAIL", item)
        # muted: the player plays silence, whatever the card holds
        item = judge(card_db=-20.0, card_s=10.0, gain=0, mute=True)
        self.assertEqual(item[1], "FAIL", item)
        self.assertIn("silence, no evidence of audio", item[2])
        # no recording of the card at all: as without the card
        self.assertIn("no audio reached the host", judge()[2])

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_card_does_not_stand_in_for_the_helper_sink(self):
        """A helper sink that played is judged on the media audio, whatever the card holds."""
        page = tvsuite.page_facts(PAGE)
        m = self.facts()
        m.update(card_db=-20.0, card_s=10.0, wav_db=-80.0)
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)
        self.assertEqual(item[1], "FAIL")
        self.assertIn("recorded media audio -80.0 dBFS", item[2])

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_failures(self):
        page = tvsuite.page_facts(PAGE)
        for kw, why in (
            (dict(codec="hevc"), "no h264 video decoded"),
            (dict(shown=40), "40 of 250 pictures"),
            (dict(pts=(0.0, 3.0)), "pts span"),
            (dict(eos=False), "no video end of stream"),
            (dict(colours=False), "decoded, not shown: the viewer presented 250 pictures"),
            (dict(codes="file.vp9"), "file.vp9 on screen, file.h264 expected"),
            (dict(number=2), "track 1 expected, 2 heard"),
            (dict(number=None), "no DTMF heard"),
            (dict(audio=False), "no audio reached the host"),
            (dict(whole=False), "captures: 0 with the whole picture"),
            (dict(window=False), "0 video window message(s)"),
        ):
            item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, self.facts(**kw))
            self.assertEqual(item[1], "FAIL", kw)
            self.assertIn(why, item[2], kw)
        bad = tvsuite.page_facts(
            PAGE.replace("page=event ended t=20.000\n", "page=event error t=2.000 code=4\n")
            .replace("page=time t=19.980\n", "")
            .replace("top=20.000", "top=2.000")
        )
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, bad, self.facts())
        self.assertEqual(item[1], "FAIL")
        for why in ("media error error(4)", "no ended event", "currentTime reached 2.0 s"):
            self.assertIn(why, item[2])
        mse = tvsuite.page_facts(
            PAGE.replace("page=start file", "page=mse api none\npage=start file")
        )
        item = tvsuite.judge_web("mse.h264", "mse", "h264", "aac", {}, mse, self.facts())
        self.assertIn("no MSE api", item[2])
        item = tvsuite.judge_web(
            "file.h264", "file", "h264", "aac", {}, page, dict(error="no viewer log")
        )
        self.assertEqual(item[1], "FAIL")

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_case_the_engine_cannot_play(self):
        """A case whose row says the firmware's own engine cannot play it (plays expected false):
        failing as its page sign says (no playing, no crash report) a SKIP citing the evidence,
        whatever reached the viewer; another failure, or its playing, a FAIL. The pages are W15U's
        VP9 cases' (file: stalled; MSE: media error 4)."""

        def exp(sign):
            return dict(
                present=True,
                source="x",
                plays=dict(expected=False, page=sign, source="engine evidence"),
            )

        stalled = tvsuite.page_facts(
            "page=start file media/file-vp9.webm\npage=event waiting t=0.000\n"
            "page=event loadstart t=0.000\npage=event stalled t=0.000\n"
            "page=end timeout top=0.000 t=0.000 paused=false ended=false error=none\n"
        )
        error4 = tvsuite.page_facts(
            "page=mse api MediaSource\npage=start mse 1 track(s)\npage=event waiting t=0.000\n"
            "page=event loadstart t=0.000\npage=event error t=0.000 code=4\n"
            "page=end timeout top=0.000 t=0.000 paused=false ended=false error=4\n"
        )
        none = dict(error="the viewer logged nothing while the case played")
        for case, path, page, sign in (
            ("file.vp9", "file", stalled, "stalled"),
            ("mse.vp9", "mse", error4, "error(4)"),
        ):
            item = tvsuite.judge_web(case, path, "vp9", None, exp(sign), page, none)
            self.assertEqual(item[1], "SKIP", case)
            self.assertIn("engine evidence", item[2])
            self.assertIn(sign.split("(")[0], item[2])
        # failing another way: no such page sign (the viewer broke, a wrong error code)
        item = tvsuite.judge_web("file.vp9", "file", "vp9", None, exp("error(4)"), stalled, none)
        self.assertEqual(item[1], "FAIL")
        self.assertIn("not the failure expected (page error(4)): no viewer facts", item[2])
        item = tvsuite.judge_web("mse.vp9", "mse", "vp9", None, exp("error(3)"), error4, none)
        self.assertEqual(item[1], "FAIL")
        # the sign, but a crash report came with it
        crashed = dict(error4, crashes=["core.QtWebProcess.1"])
        item = tvsuite.judge_web("mse.vp9", "mse", "vp9", None, exp("error(4)"), crashed, none)
        self.assertEqual(item[1], "FAIL")
        # it plays
        page = tvsuite.page_facts(PAGE)
        item = tvsuite.judge_web(
            "file.h264", "file", "h264", "aac", exp("stalled"), page, self.facts()
        )
        self.assertEqual(item[1], "FAIL")
        self.assertIn("plays, but", item[2])
        self.assertIn("engine evidence", item[2])

    def test_audio_alone_is_judged_by_its_sound(self):
        """file.mp3 (<audio>): no picture to judge; its sound at the host, its end of stream and
        its DTMF decide. W22O queue's page said playing with currentTime at 0 and nothing reached
        the host."""
        n = tvsuite.WEB_NUMBER["file.mp3"]
        page = tvsuite.page_facts(PAGE)
        heard = dict(
            video=[],
            audio=[
                dict(codec="mp3float", mode="sw", packets=385, decoded=385, errors=0, frames=480000)
            ],
            eos=["audio"],
            marks=[(s + 0.01, n, s) for s in range(10)],
            wav_db=-20.0,
        )
        item = tvsuite.judge_web("file.mp3", "file", None, "mp3float", {}, page, heard)
        self.assertEqual(item[1], "PASS", item)
        self.assertIn(f"track {n} heard, 10 of 10 seconds", item[2])
        stuck = tvsuite.page_facts(
            "page=event playing t=0.000\npage=end timeout top=0.000 t=0.000\nTV FACTS END\n"
        )
        item = tvsuite.judge_web(
            "file.mp3", "file", None, "mp3float", {}, stuck, dict(video=[], audio=[], eos=[])
        )
        self.assertEqual(item[1], "FAIL", item)
        for why in (
            "currentTime reached 0.0 s",
            "no audio reached the host",
            "no audio end of stream",
        ):
            self.assertIn(why, item[2])

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_audio_played_by_any_session(self):
        """The clip's sound counts however it was played: passed through as AAC, or decoded on the
        host, returned to the guest and played as PCM (GStreamer 1.2's audioconvert in front of the
        sink: the AAC session 0 frames, the PCM one the whole clip)."""
        page = tvsuite.page_facts(PAGE)
        m = self.facts()
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)
        self.assertEqual(item[1], "PASS", item)
        m["audio"] = [
            {
                "codec": "pcm_s16le",
                "mode": "sw",
                "packets": 469,
                "decoded": 462,
                "errors": 7,
                "frames": 474096,
            },
            {
                "codec": "aac",
                "mode": "sw",
                "packets": 462,
                "decoded": 462,
                "errors": 0,
                "frames": 0,
            },
        ]
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)
        self.assertEqual(item[1], "PASS", item)
        self.assertIn("pcm_s16le", item[2])
        # without the marks (a muted TV) the frames decide, summed over the sessions
        muted = dict(m, marks=[], mute=True)
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, muted)
        self.assertNotIn("s of audio played", item[2])
        silent = dict(muted, audio=[dict(a, frames=0) for a in m["audio"]])
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, silent)
        self.assertEqual(item[1], "FAIL", item)
        self.assertIn("0.0 s of audio played", item[2])

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg")
    def test_port_reuse_joins_on_session(self):
        """H.264 then HEVC on the same port: the HEVC stream's presentation must not be credited to
        an H.264 stream that showed nothing (the reports join on kind, port and session)."""
        import tempfile

        page = tvsuite.page_facts(PAGE)
        with tempfile.TemporaryDirectory() as d:
            web_dir(d)
            full = int(CLIP * 25)
            with open(os.path.join(d, "media-helper.log"), "a") as f:
                f.write(
                    "media 0: open video vdecsink (pid 9, channel 0, pad 0)\nmedia 0: decoder hevc (software)\n"
                    f"decode 0 video session=3 (closed): hevc sw packets={full} decoded={full} dropped=0 "
                    "errors=0 decode=1.00 ms/packet\n"
                )
            with open(os.path.join(d, "viewer.log")) as f:
                log = f.read()
            # the H.264 stream (session 1) showed nothing; the HEVC one (session 3) showed everything
            log = log.replace(
                f"received={full} shown={full} picked={full}", "received=0 shown=0 picked=0", 1
            )
            log += (
                f"present 0 video session=3 (closed): received={full} shown={full} picked={full} late_drops=0 "
                f"lateness avg=1.0 max=2.0 ms pts=0.000..{CLIP - 0.04:.3f} s\n"
            )
            with open(os.path.join(d, "viewer.log"), "w") as f:
                f.write(log)
            m = tvsuite.media_facts(d)
        rows = {v["codec"]: v for v in m["video"]}
        self.assertEqual((rows["h264"]["shown"], rows["hevc"]["shown"]), (0, full))
        item = tvsuite.judge_web("file.h264", "file", "h264", "aac", {}, page, m)
        self.assertEqual(item[1], "FAIL", item)
        self.assertIn(f"0 of {full} pictures", item[2])

    def test_beacons(self):
        served = "\n".join(
            f'REQUEST 127.0.0.1 "GET /tok/file.h264/{n}/{q} HTTP/1.1" 404 -'
            for n, q in (
                (1, "event%20playing%20t%3D0.000"),
                (0, "start%20file%20media%2Ffile-h264.mp4"),
                (2, "end%20ended%20top%3D20.000"),
            )
        )
        served += '\nREQUEST 127.0.0.1 "GET /tok/file.hevc/0/start HTTP/1.1" 404 -'
        self.assertEqual(
            tvsuite.beacon_lines(served, "tok", "file.h264"),
            ["start file media/file-h264.mp4", "event playing t=0.000", "end ended top=20.000"],
        )
        self.assertEqual(tvsuite.media_facts("/nonexistent")["error"][:14], "no viewer log:")

    def test_empty_viewer_log_with_sound_on_the_card(self):
        """An mp3's PCM went to the sound card, so the viewer had no audio session and logged
        nothing: the card's recording is judged; without sound on the card it is still a failure."""
        import math
        import struct
        import wave

        with tempfile.TemporaryDirectory() as d:
            for n in ("viewer.log", "media-helper.log"):
                open(os.path.join(d, n), "w").close()
            self.assertEqual(
                tvsuite.media_facts(d)["error"], "the viewer logged nothing while the case played"
            )
            with wave.open(os.path.join(d, "card.wav"), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(48000)
                w.writeframes(b"\0\0" * 2 * 4800)
            self.assertIn("error", tvsuite.media_facts(d))
            with wave.open(os.path.join(d, "card.wav"), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(48000)
                for i in range(48000 * 3):
                    v = int(8000 * math.sin(i * 0.1)) or 1
                    w.writeframes(struct.pack("<hh", v, v))
            m = tvsuite.media_facts(d)
            self.assertNotIn("error", m)
            self.assertAlmostEqual(m["card_s"], 3.0, delta=0.1)
            self.assertLess(m["card_db"], 0)
            self.assertEqual(m["audio"], [])

    def test_codec_claims(self):
        """The generator's evidence: gst-omx's sections and the capability table, or LG's pad caps."""

        class Fw:
            def __init__(self, files):
                self.f = files

            def find(self, path, paks=None):
                return ("rootfs.pak", path) if path in self.f else None

            def read(self, pak, path):
                return self.f[path]

        omx = Fw(
            {
                gen.GSTOMX_CONF: b"[omxh264dec]\nx=1\n[omxh265dec]\n[omxaacdec]\n[omxmpegvideodec]\n",
                gen.CODEC_JSON: json.dumps(
                    {
                        "videoCodecs": [{"name": "H.264"}, {"name": "MPEG2"}],
                        "audioCodecs": [{"name": "AAC"}],
                    }
                ).encode(),
                "usr/lib/gstreamer-1.0/libgstisomp4.so": b"",
                "usr/lib/gstreamer-1.0/libgstmpegtsdemux.so": b"",
            }
        )
        c = gen.codec_claims(omx)
        self.assertTrue(c["h264"][0])
        self.assertFalse(c["hevc"][0])
        self.assertIn("lists no HEVC or H.265", c["hevc"][1])
        self.assertFalse(c["vp9"][0])
        self.assertIn("no [omxvp9dec]", c["vp9"][1])
        lg = Fw(
            {
                "usr/lib/gstreamer-1.0/libgstlxvdecbin-1.0.so": b"\0video/x-h264;video/x-h265;video/mpeg, systemstream;",
                "usr/lib/gstreamer-1.0/libgstadecsink-1.0.so": b"\0audio/mpeg; audio/x-ac3",
                "usr/lib/gstreamer-1.0/libgstisomp4.so": b"",
                "usr/lib/gstreamer-1.0/libgstmatroska.so": b"",
            }
        )
        c = gen.codec_claims(lg)
        self.assertEqual(
            {k: v[0] for k, v in c.items()},
            dict(
                h264=True,
                hevc=True,
                vp9=False,
                mpeg2video=True,
                aac=True,
                libdav1d=False,
                opus=False,
                mp3float=True,  # adecsink's audio/mpeg
            ),
        )
        row = gen.web_of(lg, {"mse.h264": (True, "engine")})
        self.assertFalse(row["file.mp3"]["present"])  # no audioparsers (mpegaudioparse)
        self.assertTrue(row["file.h264"]["present"])
        self.assertFalse(row["file.vp9"]["present"])
        self.assertFalse(row["file.mpeg2"]["present"])  # no tsdemux
        self.assertIn("libgstmpegtsdemux.so", row["file.mpeg2"]["source"])
        self.assertTrue(row["mse.h264"]["present"])
        self.assertFalse(row["mse.hevc"]["present"])
        self.assertEqual(set(row), {c for c, *_ in tvsuite.WEB_CASES})
        # Opus and AV1 (o22's lxvideodec and lgaudiodec; W16R's gstomx.conf has neither)
        o22 = Fw(
            {
                "usr/lib/gstreamer-1.0/libgstlxvideodec.so": b"\0video/x-vp9;video/x-av1;",
                "usr/lib/gstreamer-1.0/libgstlgaudiodec.so": b"\0audio/mpeg;audio/x-opus;",
                gen.CODEC_JSON: json.dumps(
                    {
                        "videoCodecs": [{"name": "VP9"}, {"name": "AV1"}],
                        "audioCodecs": [{"name": "OPUS"}],
                    }
                ).encode(),
                "usr/lib/gstreamer-1.0/libgstmatroska.so": b"",
            }
        )
        c = gen.codec_claims(o22)
        self.assertTrue(c["libdav1d"][0] and c["opus"][0])
        self.assertIn("lists OPUS", c["opus"][1])
        self.assertFalse(c["aac"][0])  # no AAC in this table
        row = gen.web_of(o22, {"mse.av1": (True, "engine")})
        self.assertTrue(row["file.av1"]["present"] and row["file.vp9-opus"]["present"])
        self.assertTrue(row["mse.av1"]["present"])
        self.assertFalse(row["mse.vp9-opus"]["present"])  # no MSE evidence given
        # an engine build seen not to play a case it claims: that case's row says so, by its hash
        engine = b"an engine build"
        o22.f["usr/lib/libQt5WebKit.so.5"] = engine
        seen = ("stalled", "seen")
        fails = {hashlib.sha256(engine).hexdigest(): {"file.av1": seen, "mse.vp9-opus": seen}}
        with mock.patch.dict(gen.WEB_ENGINE_FAILS, fails):
            row = gen.web_of(o22, {"mse.av1": (True, "engine")})
        self.assertEqual(
            row["file.av1"]["plays"],
            dict(
                expected=False, page="stalled", source="rootfs.pak:/usr/lib/libQt5WebKit.so.5: seen"
            ),
        )
        self.assertNotIn("plays", row["file.h264"])
        self.assertNotIn("plays", row["mse.vp9-opus"])  # absent: SKIPped, nothing to expect
        self.assertNotIn("plays", gen.web_of(o22, {})["file.av1"])  # another build
        m2 = Fw({gen.GSTOMX_CONF: b"[omxvp9dec]\n[omxaacdec]\n"})
        c = gen.codec_claims(m2)
        self.assertFalse(c["opus"][0])
        self.assertIn("no [omxopusdec]", c["opus"][1])

    class EngineFw:
        def __init__(self, data, engine):
            self.data, self.engine = data, engine

        def find(self, path, paks=None):
            return ("rootfs.pak", path) if path == self.engine else None

        def read(self, pak, path):
            return self.data

    def test_mse_claims_webkit(self):
        """QtWebKit: each source buffer's MIME type and codec name must be the engine's strings."""
        qt = gen.WEB_ENGINES[-1]
        both = b"MediaSource addSourceBuffer video/webm vp09 av01 audio/webm opus video/mp4 avc1"
        c = gen.mse_of(self.EngineFw(both, qt))
        self.assertTrue(c["mse.av1"][0] and c["mse.vp9-opus"][0] and c["mse.h264"][0])
        self.assertIn("video/webm, av01, audio/webm, opus", c["mse.av1"][1])
        c = gen.mse_of(self.EngineFw(both.replace(b"av01", b""), qt))
        self.assertFalse(c["mse.av1"][0])
        self.assertIn("names no av01 codec string", c["mse.av1"][1])
        c = gen.mse_of(self.EngineFw(both.replace(b"audio/webm", b""), qt))
        self.assertFalse(c["mse.vp9-opus"][0])
        self.assertTrue(c["mse.vp9"][0])

    def test_mse_claims_chromium(self):
        """Chromium: each source buffer's type must be in StreamParserFactory's table and one of
        its codec patterns must match the buffer's codec string."""
        table = {
            "video/webm": ["vp8", "vp9", "vp09.*", "vorbis", "opus", "av01.*"],
            "audio/webm": ["vorbis", "opus"],
            "video/mp4": ["avc1.*", "hvc1.*"],
            "audio/mp4": ["mp4a.40.*"],
        }
        real = gen.mse_parsers
        try:
            gen.mse_parsers = lambda data: table
            fw = self.EngineFw(b"MediaSource addSourceBuffer", gen.CBE[0])
            c = gen.mse_of(fw)
            self.assertTrue(all(ok for ok, _ in c.values()), c)
            self.assertIn("video/webm av01.0.04M.08 (av01.*)", c["mse.av1"][1])
            del table["audio/webm"]  # webOS 4.5: video/webm takes opus, audio/webm is no type
            c = gen.mse_of(fw)
            self.assertFalse(c["mse.vp9-opus"][0])
            self.assertIn("take no audio/webm", c["mse.vp9-opus"][1])
            self.assertTrue(c["mse.vp9"][0])
            # webOS 5: AV1 only for an app that opts in, which the test app does not
            c = gen.mse_of(
                self.EngineFw(b"MediaSource addSourceBuffer mse_enable_av1=%d", gen.CBE[0])
            )
            self.assertFalse(c["mse.av1"][0])
            self.assertIn("mse.enableAV1", c["mse.av1"][1])
            self.assertTrue(c["mse.vp9"][0])
            pref = b"MediaSource addSourceBuffer mse_enable_av1=%d : is_av1_decoder_enabled_="
            c = gen.mse_of(self.EngineFw(pref, gen.CBE[0]))  # no audio/webm here: that reason only
            self.assertIn("take no audio/webm", c["mse.av1"][1])
            table["video/webm"].remove("av01.*")
            self.assertIn("takes no av01.0.04M.08", gen.mse_of(fw)["mse.av1"][1])
            gen.mse_parsers = lambda data: None
            with self.assertRaises(SystemExit):
                gen.mse_of(fw)
        finally:
            gen.mse_parsers = real

    def test_mse_buffers_are_the_clips(self):
        """MSE_BUFFERS are the MIME types make-clips.sh --web gives the page's source buffers."""
        with open(os.path.join(REGRESS, "video", "make-clips.sh")) as f:
            text = f.read()
        names = dict(re.findall(r"\b(AVC|AAC|HVC|AV01)='([^']+)'", text))
        mimes, case = {}, None
        for line in text.replace("\\", "").splitlines():
            c = re.search(r'"((?:file|mse)\.[\w-]+)":', line)
            case = c.group(1) if c else case
            m = re.search(r'"mime": "(\w+/\w+); codecs="([^"]+)"', line)
            if m and case and case.startswith("mse."):
                codec = re.sub(r"\$(\w+)", lambda x: names[x.group(1)], m.group(2))
                mimes.setdefault(case, []).append((m.group(1), codec))
        self.assertEqual(mimes, {k: list(v) for k, v in gen.MSE_BUFFERS.items()})

    def test_replace_tables(self):
        """--table web rewrites the [web] table of the existing file and nothing else."""
        import tempfile

        text = 'firmware = "FW"\n\n[audio]\nx = 1\n\n[web]\n"old" = 1\n\n[smp]\npresent = true\n'
        real = gen.TABLE_ROWS["web"]
        try:
            gen.TABLE_ROWS["web"] = lambda fw: {"mse.h264": {"present": False, "source": "s"}}
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "t.toml"), "w") as f:
                    f.write(text)
                gen.replace_tables(d, "t", "FW", None, ["web"])
                with open(os.path.join(d, "t.toml")) as f:
                    self.assertEqual(
                        f.read(),
                        text.replace('"old" = 1', '"mse.h264" = { present = false, source = "s" }'),
                    )
                with self.assertRaises(SystemExit):
                    gen.replace_tables(d, "t", "OTHER", None, ["web"])
        finally:
            gen.TABLE_ROWS["web"] = real

    def test_mse_parsers_firmware(self):
        """StreamParserFactory tables of webOS 4.5, 6 and 24 engines, where the firmware is here."""
        sys.path.insert(
            0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "host", "core")
        )

        from beanjar.firmware import probe

        fws = {
            n: probe.find_firmware(n) or ""
            for n in ("05.40.97.01-HE_DTV_W19P_AFADABAA", "03.70.25.01-HE_DTV_W21P_AFADATAA")
        }
        if not all(os.path.isfile(os.path.join(d, "rootfs.pak")) for d in fws.values()):
            self.skipTest("no W19P or W21P firmware here")
        w19p = gen.mse_parsers(
            gen.Firmware(fws["05.40.97.01-HE_DTV_W19P_AFADABAA"]).read(
                "rootfs.pak", "usr/lib/libcbe.so"
            )
        )
        self.assertNotIn("audio/webm", w19p)
        self.assertIn("opus", w19p["video/webm"])
        self.assertIn("mp4a.40.*", w19p["audio/mp4"])
        w21p = gen.mse_parsers(
            gen.Firmware(fws["03.70.25.01-HE_DTV_W21P_AFADATAA"]).read(
                "rootfs.pak", "usr/lib/libcbe.so"
            )
        )
        self.assertIn("opus", w21p["audio/webm"])
        self.assertIn("av01.*", w21p["video/webm"])
        w24g = probe.find_firmware("02.68.80.01-HE_DTV_W24G_AFABATAA") or ""
        if os.path.isfile(os.path.join(w24g, "rootfs.pak")):  # string views and spans
            cbe = "usr/palm/services/com.palm.webruntime/lib/libcbe.so"
            w24g = gen.mse_parsers(gen.Firmware(w24g).read("rootfs.pak", cbe))
            self.assertEqual(w24g["audio/webm"], ["vorbis", "opus", "Opus"])
            self.assertIn("av01.*", w24g["video/webm"])

    def test_slice_prune_sheet(self):
        import tempfile

        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "all.wav")
            with open(src, "wb") as f:
                f.write(b"\0" * 44 + b"A" * 80 + b"B" * 83)
            tvsuite.slice_file(src, 44 + 80, os.path.join(d, "case.wav"))
            with open(os.path.join(d, "case.wav"), "rb") as f:
                data = f.read()
            self.assertEqual((data[:4], data[44:]), (b"RIFF", b"B" * 80))  # whole 8-byte frames
            # a WAV the viewer made after the mark: the silence from the mark to its making (the
            # watcher's wav-born, not the file system's birth time, which NFSv3 has not) first
            born = os.path.join(d, "wav-born")
            with open(born, "w") as f:
                f.write("1000.500000000\n")
            tvsuite.slice_file(src, 0, os.path.join(d, "late.wav"), "1000.0", born)
            tvsuite.slice_file(src, 44 + 80, os.path.join(d, "kept.wav"), "1000.0", born)
            tvsuite.slice_file(src, 0, os.path.join(d, "unseen.wav"), "1000.0", born + ".none")
            with open(os.path.join(d, "late.wav"), "rb") as f:
                data = f.read()
            self.assertEqual((len(data[44:]), data[44:192044]), (192000 + 160, bytes(192000)))
            self.assertEqual(os.path.getsize(os.path.join(d, "kept.wav")), 44 + 80)
            self.assertEqual(os.path.getsize(os.path.join(d, "unseen.wav")), 44 + 160)
            tvsuite.slice_file(os.path.join(d, "missing.log"), 0, os.path.join(d, "x.log"))
            self.assertEqual(os.path.getsize(os.path.join(d, "x.log")), 0)
            # the helper's log, rotated since the mark: the rest of .1, then the new file
            log = os.path.join(d, "media-helper.log")
            with open(log, "w") as f:
                f.write("before\nmarked\n")
            tvsuite.slice_file(log, 7, os.path.join(d, "same.log"))
            with open(os.path.join(d, "same.log")) as f:
                self.assertEqual(f.read(), "marked\n")
            os.rename(log, log + ".1")
            with open(log, "w") as f:
                f.write("after\n")
            tvsuite.slice_file(log, 7, os.path.join(d, "rotated.log"))
            with open(os.path.join(d, "rotated.log")) as f:
                self.assertEqual(f.read(), "marked\nafter\n")
            case = os.path.join(d, "h13-afro", "web", "file.h264")
            web_dir(case if os.makedirs(case) is None else case)
            tvsuite.prune_captures(case, at_ms=2000)
            self.assertEqual(
                sorted(f for f in os.listdir(case) if "shot" in f or "sheet" in f),
                ["sheet-002000.png"],
            )
            sheet = tvsuite.web_sheet(d)
            self.assertEqual(Image.open(sheet).size, (4 * 480, 270 + 24))

    def test_plan(self):
        row = {
            "file.vp9": dict(present=False, source="no video/x-vp9 in the sink's caps"),
            "file.h264": dict(present=True, source="caps"),
        }
        run, items = tvsuite.web_plan(row, "graphics")
        self.assertEqual(
            [c for c, *_ in run], [c for c, *_ in tvsuite.WEB_CASES if c != "file.vp9"]
        )
        self.assertEqual(items, [("web.file.vp9", "SKIP", "no video/x-vp9 in the sink's caps")])
        run, items = tvsuite.web_plan(row, "headless")
        self.assertEqual(run, [])
        self.assertEqual({s for _, s, _ in items}, {"SKIP"})
        self.assertEqual(len(items), len(tvsuite.WEB_CASES))


class SmpTest(unittest.TestCase):
    NEEDS = [("A",), ("B", "B2"), ("C",)]

    def test_needs_from_the_app(self):
        """The library and the lookups come from tests/regress/smp/smpcheck.c itself."""
        lib, needs = tvsuite.smp_needs()
        self.assertEqual(lib, "libplayerAPIs.so.1")
        self.assertIn(("_ZN17StarfishMediaAPIsC1EPKc",), needs)
        self.assertIn(
            ("_ZN17StarfishMediaAPIs4FeedEPKc", "_ZN17StarfishMediaAPIs4FeedB5cxx11EPKc"), needs
        )
        self.assertEqual(len(needs), 8)

    def test_needs_of_the_old_abi(self):
        """webOS 1 and 2: the shared lookups, and that ABI's constructor and Load, not the newer ones."""
        _, old = tvsuite.smp_needs(abi="old")
        _, new = tvsuite.smp_needs()
        self.assertEqual(len(old), 8)
        self.assertIn(("_ZN17StarfishMediaAPIs4LoadEPKcPFvixS1_E",), old)
        self.assertIn(("_ZN17StarfishMediaAPIsC1EPKc", "_ZN17StarfishMediaAPIsC1Ev"), old)
        self.assertNotIn(("_ZN17StarfishMediaAPIs4LoadEPKcPFvixS1_PvES2_",), old)
        self.assertNotIn(("_ZN17StarfishMediaAPIs4LoadEPKcPFvixS1_E",), new)
        self.assertEqual(
            set(new) & set(old), set(new) - {n for n in new if "Load" in n[0] or "C1E" in n[0]}
        )

    def test_missing(self):
        self.assertEqual(tvsuite.smp_missing({"A", "B2", "C"}, self.NEEDS), [])
        self.assertEqual(tvsuite.smp_missing({"B"}, self.NEEDS), ["A", "C"])

    def test_plan(self):
        """SKIP only where the row says absent; a firmware with the API, or no row, runs."""
        self.assertEqual(tvsuite.smp_plan({"smp": dict(present=True, source="x")}), [])
        self.assertEqual(tvsuite.smp_plan({}), [])
        ((check, status, why),) = tvsuite.smp_plan(
            {"smp": dict(present=False, source="lib exports no A")}
        )
        self.assertEqual((check, status), ("smp.frameready", "SKIP"))
        self.assertIn("lib exports no A", why)
        ((check, status, why),) = tvsuite.smp_plan(
            {"smp": dict(present=True, driven=False, source="old ABI")}
        )
        self.assertEqual((check, status, why), ("smp.frameready", "SKIP", "old ABI"))
        # the old ABI the app drives: runs
        self.assertEqual(
            tvsuite.smp_plan({"smp": dict(present=True, abi="old", driven=True, source="x")}), []
        )

    def test_judge_old_abi(self):
        """webOS 1 and 2: the item says old, LOADCOMPLETED may be 21 or 22, and the playing and
        end-of-stream events, Feed answering Ok and currentTime reaching the clip's end are asserted."""
        head = "smp=abi old\n"
        cbs = "".join(f"smp=1 cb type={t} num=0\n" for t in (21, 25, 0, 27))
        tail = (
            "smp=frames=240 fed_ms=8000 frameready=40 first=0 last=7900 backwards=0 "
            "after_feed=1 abi=old feed_bad=0 gaveup=0\n"
        )
        video = [dict(codec="h264", decoded=240, shown=240, mode="sw", errors=0)]
        codes = [[t, "smp", t * 30] for t in range(8)]
        media = dict(FULL, video=video, codes=codes)
        check, status, why = tvsuite.judge_smp(head + cbs + tail, media)
        self.assertEqual((check, status), ("smp.frameready.old", "PASS"), why)
        self.assertIn("old ABI: 40 currentTime", why)
        self.assertIn("(ms)", why)
        # the row's abi names the item with no summary at all
        check, status, _ = tvsuite.judge_smp("smp=no library: x\n", {}, "old")
        self.assertEqual((check, status), ("smp.frameready.old", "SKIP"))
        # the webOS 3+ item and rules stay as they were
        self.assertEqual(tvsuite.judge_smp("smp=no library: x\n", {})[0], "smp.frameready")
        for text, what in (
            (head + cbs.replace("type=21", "type=9") + tail, "no LOADCOMPLETED"),
            (head + cbs.replace("type=25", "type=9") + tail, "no playing event"),
            (head + cbs.replace("type=27", "type=9") + tail, "no end of stream event"),
            (head + cbs + tail.replace("gaveup=0", "gaveup=1"), "Feed never answered Ok"),
            (head + cbs + tail.replace("last=7900", "last=3000"), "currentTime ended at 3.00 s"),
            (head + cbs + tail.replace("backwards=0", "backwards=2"), "currentTime went back 2"),
            (head + cbs + tail.replace("frameready=40", "frameready=1"), "1 currentTime events"),
        ):
            check, status, got = tvsuite.judge_smp(text, media)
            self.assertEqual((check, status), ("smp.frameready.old", "FAIL"), what)
            self.assertIn(what, got)
        # 22 loads too; the position in seconds and in ns are read
        for unit_text in (
            tail.replace("last=7900", "last=7"),
            tail.replace("last=7900", "last=7900000000"),
        ):
            status, why = tvsuite.judge_smp(head + cbs.replace("21", "22") + unit_text, media)[1:]
            self.assertEqual(status, "PASS", why)

    PAUSE_RUN = (
        "smp=abi new\n"
        "smp=35 cb type=22 num=0 str=true\n"
        "smp=2966 pause\n"
        "smp=2966 paused 1\n"
        "smp=2967 seek\n"
        "smp=2969 cb type=27 num=0 str=true\n"
        "smp=2969 cb type=25 num=0 str=true\n"
        "smp=2969 sought 1\n"
        "smp=6976 resume\n"
        "smp=6976 resumed 1\n"
        "smp=6977 cb type=26 num=0 str=true\n"
        "smp=frames=240 fed_ms=13976 frameready=49 first=133333333 last=7933333333 backwards=1 "
        "after_feed=3 abi=new feed_bad=0 gaveup=0\n"
    )

    def test_judge_smp_with_the_pause(self):
        """The one run that pauses and seeks back: FRAMEREADY's one step back (the seek) and the
        pause's seconds are no fault; the screen's frames are judged either side of the seek (the
        picture held while paused is no freeze); a freeze outside the pause still fails."""
        video = [dict(codec="h264", decoded=240, shown=240, mode="sw", errors=0)]
        before = [[t, "smp", 20 + 30 * t] for t in range(3)]
        after = [[7 + t, "smp", 40 + 40 * t] for t in range(5)] + [[13, "smp", 239]]
        held = before + [[3, None, None]] + [[t, "smp", 30] for t in (4, 5, 6)] + after
        check, status, why = tvsuite.judge_smp(self.PAUSE_RUN, dict(FULL, video=video, codes=held))
        self.assertEqual((check, status), ("smp.frameready", "PASS"), why)
        frozen = before + [[t, "smp", 30] for t in (4, 5, 6)] + [[7, "smp", 70], [8, "smp", 70]]
        frozen += [[9, "smp", 70], [10, "smp", 100], [13, "smp", 239]]
        status, why = tvsuite.judge_smp(self.PAUSE_RUN, dict(FULL, video=video, codes=frozen))[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("froze at frame 70", why)
        # a second step back in FRAMEREADY is a fault
        status, why = tvsuite.judge_smp(
            self.PAUSE_RUN.replace("backwards=1", "backwards=2"),
            dict(FULL, video=video, codes=held),
        )[1:]
        self.assertIn("FRAMEREADY went back 1 times", why)

    def test_judge_pause(self):
        """The pause in the one run (W18R's, 2026-12-08): PAUSED after Pause, PLAYING after Play, and the
        seek's frame on screen through the pause; black while paused (the host's codec kept the
        prerolled frame) fails, as does a missing PAUSED, and no Pause or Seek in the library is a
        SKIP."""
        before = [[t, "smp", 20 + 30 * t] for t in range(3)]
        after = [[7 + t, "smp", 40 + 40 * t] for t in range(5)] + [[13, "smp", 239]]
        held = before + [[3, None, None]] + [[t, "smp", 30] for t in (4, 5, 6)] + after
        check, status, why = tvsuite.judge_smp_pause(self.PAUSE_RUN, dict(FULL, codes=held))
        self.assertEqual((check, status), ("smp.pause", "PASS"), why)
        self.assertIn("callbacks 27,25,26", why)
        self.assertIn("frame 30 held in 3 captures", why)
        black = before + [[t, None, None] for t in (3, 4, 5, 6)] + after
        status, why = tvsuite.judge_smp_pause(self.PAUSE_RUN, dict(FULL, codes=black))[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("the seek's picture (frame 30) in 0 captures while paused", why)
        status, why = tvsuite.judge_smp_pause(
            self.PAUSE_RUN.replace("type=27", "type=9"), dict(FULL, codes=held)
        )[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("no PAUSED callback", why)
        status, why = tvsuite.judge_smp_pause(
            self.PAUSE_RUN.replace("sought 1", "sought 0"), dict(FULL, codes=held)
        )[1:]
        self.assertIn("Seek answered false", why)
        stopped = before + [[t, "smp", 30] for t in (4, 5, 6)]
        why = tvsuite.judge_smp_pause(self.PAUSE_RUN, dict(FULL, codes=stopped))[2]
        self.assertIn("showed up to frame 80 of 240", why)
        self.assertEqual(
            tvsuite.judge_smp_pause("smp=no Pause or Seek\n", {})[:2], ("smp.pause", "SKIP")
        )

    def test_judge_pause_playing_logged_first(self):
        """Wave-1214 m3-goldilocks: the callback thread logged PLAYING (cb 26) before the main
        thread's line after Play returned, and the old order read that as "no PLAYING after Play".
        "resume" is now logged before the call, so cb 26 is always below it; a PLAYING from before
        the call (above the line) still does not count."""
        before = [[t, "smp", 20 + 30 * t] for t in range(3)]
        after = [[7 + t, "smp", 40 + 40 * t] for t in range(5)] + [[13, "smp", 239]]
        held = before + [[3, None, None]] + [[t, "smp", 30] for t in (4, 5, 6)] + after
        tail = "smp=6976 resume\nsmp=6976 resumed 1\nsmp=6977 cb type=26 num=0 str=true\n"
        self.assertIn(tail, self.PAUSE_RUN)
        # the callback thread is quicker than Play's return: PLAYING between the two lines
        fast = "smp=6976 resume\nsmp=6977 cb type=26 num=0 str=true\nsmp=6977 resumed 1\n"
        run = self.PAUSE_RUN.replace(tail, fast)
        check, status, why = tvsuite.judge_smp_pause(run, dict(FULL, codes=held))
        self.assertEqual((check, status), ("smp.pause", "PASS"), why)
        # the old line order, as logged in wave-1214: PLAYING above the resume line
        old = "smp=6977 cb type=26 num=0 str=true\nsmp=6975 resume\nsmp=6975 resumed 1\n"
        status, why = tvsuite.judge_smp_pause(
            self.PAUSE_RUN.replace(tail, old), dict(FULL, codes=held)
        )[1:]
        self.assertIn("no PLAYING callback", why)
        # Play answered false still fails
        status, why = tvsuite.judge_smp_pause(
            self.PAUSE_RUN.replace("resumed 1", "resumed 0"), dict(FULL, codes=held)
        )[1:]
        self.assertIn("Resume answered false", why)

    def test_judge_pause_seek_callbacks_logged_first(self):
        """Wave-1214 o22n3-ponytail: the callback thread logged PAUSED (cb 27) above the main thread's
        line after Pause returned ("cb 27, pause 1, seek 1, cb 25"), and the judge read no PAUSED.
        "pause" and "seek" are now logged before the call, so the callbacks are always below them; a
        callback above the marker still does not count."""
        before = [[t, "smp", 20 + 30 * t] for t in range(3)]
        after = [[7 + t, "smp", 40 + 40 * t] for t in range(5)] + [[13, "smp", 239]]
        held = before + [[3, None, None]] + [[t, "smp", 30] for t in (4, 5, 6)] + after
        run = self.PAUSE_RUN
        # the callbacks between a call's marker and its answer
        fast = run.replace(
            "smp=2966 pause\nsmp=2966 paused 1\nsmp=2967 seek\nsmp=2969 cb type=27 num=0 str=true\n"
            "smp=2969 cb type=25 num=0 str=true\n",
            "smp=2966 pause\nsmp=2966 cb type=27 num=0 str=true\nsmp=2966 paused 1\n"
            "smp=2967 seek\nsmp=2967 cb type=25 num=0 str=true\n",
        )
        self.assertNotEqual(fast, run)
        check, status, why = tvsuite.judge_smp_pause(fast, dict(FULL, codes=held))
        self.assertEqual((check, status), ("smp.pause", "PASS"), why)
        # PAUSED above the "pause" marker does not count
        late = run.replace(
            "smp=2966 pause\n", "smp=2966 cb type=27 num=0 str=true\nsmp=2966 pause\n"
        )
        late = late.replace("smp=2969 cb type=27 num=0 str=true\n", "")
        status, why = tvsuite.judge_smp_pause(late, dict(FULL, codes=held))[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("no PAUSED callback", why)

    def test_missing_symbol_fails_where_the_api_is(self):
        """Run (the row says present), the app's own "no symbol" is a FAIL."""
        check, status, why = tvsuite.judge_smp("smp=no symbol _ZN17StarfishMediaAPIsC1EPKc\n", {})
        self.assertEqual(status, "FAIL")
        self.assertIn("no symbol", why)

    def test_judge_by_the_screen(self):
        """The app's callbacks and the host's counts pass only with the clip's codes on screen,
        advancing to its end; decoded but not on screen says so."""
        text = (
            "smp=cb type=22\n"
            "smp=frames=240 fed_ms=8000 frameready=200 first=0 last=7966666666 backwards=0\n"
        )
        video = [dict(codec="h264", decoded=240, shown=240, mode="sw", errors=0)]
        codes = [[t, "smp", t * 30] for t in range(8)]
        status, why = tvsuite.judge_smp(text, dict(FULL, video=video, codes=codes))[1:]
        self.assertEqual(status, "PASS", why)
        self.assertIn("on screen frames 0..210 of 240", why)
        status, why = tvsuite.judge_smp(text, dict(FULL, video=video, codes=[[0, None, None]]))[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("decoded, not shown: the viewer presented 240 pictures", why)
        frozen = [[t, "smp", min(t, 3) * 30] for t in range(8)]
        why = tvsuite.judge_smp(text, dict(FULL, video=video, codes=frozen + [[8, "smp", 210]]))[2]
        self.assertIn("froze at frame 90", why)
        # a real freeze fails: frame 0 alone, frame 0 then the last, a middle frame held
        for shape, why in (
            ([[t, "smp", 0] for t in range(8)], "no advance seen"),
            ([[0, "smp", 0], [1, "smp", 0], [2, "smp", 239], [3, "smp", 239]], "2 of the clip"),
            (
                [[t, "smp", f] for t, f in enumerate((0, 30, 60, 60, 60, 90, 120, 150, 180, 210))],
                "froze at frame 60",
            ),
        ):
            status, got = tvsuite.judge_smp(text, dict(FULL, video=video, codes=shape))[1:]
            self.assertEqual(status, "FAIL", shape)
            self.assertIn(why, got)
        # the first picture held before it plays and the last one after its end are no freeze
        held = [[0, "smp", 0], [1, "smp", 0]] + [[t + 1, "smp", t * 30] for t in range(1, 8)]
        held += [[9, "smp", 210], [10, "smp", 210]]
        status, why = tvsuite.judge_smp(text, dict(FULL, video=video, codes=held))[1:]
        self.assertEqual(status, "PASS", why)

    def test_a_hold_at_the_clip_end_is_no_freeze(self):
        """The captures of a k8 target's smp case (8 s, 240 frames at 30): the picture at frame 235
        for three seconds, then the last, 239: the pictures at the end of the stream flush after
        the clip's own time. Not a freeze; a hold earlier still is."""
        text = (
            "smp=cb type=22\n"
            "smp=frames=240 fed_ms=8000 frameready=200 first=0 last=7966666666 backwards=0\n"
        )
        video = [dict(codec="h264", decoded=240, shown=237, mode="sw", errors=0)]
        seen = (0, 28, 58, 88, 118, 148, 178, 208, 235, 235, 235, 239, 239)
        codes = [[0.0, None, None]] * 4 + [[4.0 + i, "smp", f] for i, f in enumerate(seen)]
        status, why = tvsuite.judge_smp(text, dict(FULL, video=video, codes=codes))[1:]
        self.assertEqual(status, "PASS", why)
        early = [[4.0 + i, "smp", f] for i, f in enumerate((0, 28, 58, 58, 58, 88, 118, 148, 239))]
        status, why = tvsuite.judge_smp(text, dict(FULL, video=video, codes=early))[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("froze at frame 58", why)

    def test_judge_heard_is_coverage(self):
        """The track's marks, increasing, most of the clip's seconds: misread or missed seconds
        (k8 targets' tones read twice) do not fail; another track, a wrong order or too few do."""

        def marks(seconds, number=20):
            return {"marks": [[i * 1.0, number, s] for i, s in enumerate(seconds)]}

        # k8hpp-number1's recording read 7 of 10 seconds, k8hp-number1's 5 and k8hp-queue's 7
        for heard in ([0, 1, 2, 4, 5, 6, 9], [0, 1, 3, 4, 5, 6, 7], [0, 1, 2, 3, 4, 5]):
            self.assertEqual(tvsuite.judge_heard(marks(heard), 20, 10)[0], [], heard)
        bad = tvsuite.judge_heard(marks([0, 1, 5, 7, 9]), 20, 10)[0]
        self.assertEqual(bad, ["5 seconds of the sound heard of 10, 6 wanted"])
        bad = tvsuite.judge_heard(marks([0, 1, 4, 3, 5, 6, 7]), 20, 10)[0]
        self.assertIn("out of order", bad[0])
        bad = tvsuite.judge_heard(marks([0, 1, 2, 3, 4, 5, 6], number=21), 20, 10)[0]
        self.assertIn("track 20 expected, 21 heard", bad[0])
        self.assertIn("no DTMF heard", tvsuite.judge_heard({"marks": []}, 20, 10)[0][0])

    def test_smp_of(self):
        """The generator's row from the library's exported names (imports do not count)."""

        class Fw:
            paks = ["rootfs.pak"]

            def __init__(self, files):
                self.files_ = files

            def find(self, path):
                return ("rootfs.pak", path + ".1.0.0") if path in self.files_ else None

            def read(self, pak, path):
                return b"elf"

        real_exports, real_needs = gen.exports, tvsuite.smp_needs
        old_needs = [("A",), ("B", "B2"), ("O",), ("_ZN17StarfishMediaAPIsC1Ev",)]
        tvsuite.smp_needs = lambda abi="new": (
            "libplayerAPIs.so.1",
            old_needs if abi == "old" else self.NEEDS,
        )
        try:
            gen.exports = lambda data: {"A", "B2"}
            row = gen.smp_of(Fw({"usr/lib/libplayerAPIs.so.1"}))
            self.assertEqual((row["present"], row["missing"]), (False, ["C"]))
            self.assertIn(
                "rootfs.pak:/usr/lib/libplayerAPIs.so.1.1.0.0 exports no C", row["source"]
            )
            # the class with the old ABI's names: driven as such
            gen.exports = lambda data: {"A", "B2", "O", "_ZN17StarfishMediaAPIsC1Ev"}
            row = gen.smp_of(Fw({"usr/lib/libplayerAPIs.so.1"}))
            self.assertEqual((row["present"], row["driven"], row["abi"]), (True, True, "old"))
            self.assertIn("webOS 1 and 2 ABI", row["source"])
            # the class with neither ABI's names: present, not driven
            gen.exports = lambda data: {"A", "B2", "_ZN17StarfishMediaAPIsC1Ev"}
            row = gen.smp_of(Fw({"usr/lib/libplayerAPIs.so.1"}))
            self.assertEqual((row["present"], row["driven"]), (True, False))
            self.assertEqual(row["missing"], ["O"])
            self.assertIn(tvsuite.SMP_OLD_ABI, row["source"])
            gen.exports = lambda data: {"A", "B", "C"}
            self.assertTrue(gen.smp_of(Fw({"usr/lib/libplayerAPIs.so.1"}))["present"])
            gen.exports = lambda data: None  # unreadable: no evidence of absence
            self.assertTrue(gen.smp_of(Fw({"usr/lib/libplayerAPIs.so.1"}))["present"])
            self.assertFalse(gen.smp_of(Fw(set()))["present"])
        finally:
            gen.exports, tvsuite.smp_needs = real_exports, real_needs

    def test_exports_defined_only(self):
        libc = next(
            (
                p
                for p in ("/lib/x86_64-linux-gnu/libc.so.6", "/lib/aarch64-linux-gnu/libc.so.6")
                if os.path.exists(p)
            ),
            None,
        )
        if not libc:
            self.skipTest("no libc to read")
        with open(libc, "rb") as f:
            names = gen.exports(f.read())
        self.assertIn("malloc", names)
        self.assertNotIn("_dl_argv", names)  # ld.so's, imported
        self.assertIsNone(gen.exports(b"not an elf"))

    def test_expect_table_smp(self):
        """webOS 1 (no StarfishMediaAPIs(const char *)) and 2 (Load without user data) have the API in
        its older ABI, which the app drives: present, driven, abi old; the rest have no abi."""
        old_abi = (
            "h13-afro",
            "m14-afro",
            "m14-beehive",
            "h15-beehive",
            "lm15u-beehive",
            "lm14a-beehive",
            "lm14alite-beehive",
            "mtka5lr-beehive",
        )
        table = expect_table()
        for target, row in table.items():
            self.assertTrue(row["smp"]["present"], target)
            self.assertTrue(row["smp"].get("driven", True), target)
            self.assertEqual(row["smp"].get("abi"), "old" if target in old_abi else None, target)
        self.assertIn(
            "StarfishMediaAPIs4LoadEPKcPFvixS1_PvES2_", table["m14-beehive"]["smp"]["source"]
        )

    def test_nyx_rows_without_plugin_directory(self):
        """W22 builds link nyx-cmd's OSInfo and DeviceInfo in (no nyxcmd/libnyxcmdModule*.so) and
        name the modules nyx<M>.module: the rows come from usr/bin/nyx-cmd and those modules."""

        class Fw:
            files = {
                "usr/bin/nyx-cmd": b"hardware_id nduid core_os_release webos_release",
                "usr/lib/nyx/modules/nyxOSInfo.module": b"",
                "usr/lib/nyx/modules/nyxDeviceInfo.module": b"",
            }

            def find(self, path, paks=None):
                return ("rootfs.pak", path) if path in self.files else None

            def read(self, pak, path):
                return self.files[path]

        rows = gen.nyx_rows(Fw(), ["rootfs.pak"])
        self.assertEqual(
            rows["nyx.DeviceInfo.hardware_id"],
            (True, "rootfs.pak:/usr/lib/nyx/modules/nyxDeviceInfo.module"),
        )
        self.assertTrue(rows["nyx.OSInfo.webos_release"][0])
        present, src = rows["nyx.DeviceInfo.storage_free"]
        self.assertFalse(present)
        self.assertIn("rootfs.pak:/usr/bin/nyx-cmd has no query storage_free", src)

    def test_no_signal_blank(self):
        """The input apps' no-signal screen is empty where the screensaver is on by default and
        none of the photos it names is in the firmware; one photo there, or the setting off: not."""
        photos = (
            'var oledList = {\n    "parentPath": "/mnt/lg/appstore/preload/igallery/files/data",\n'
            '    "list": [\n        /* modernart */\n        "/modernart/modernart_0.jpg"\n    ]\n};\n'
            'var uhdList = {\n    "parentPath": "/usr/palm/applications/com.webos.app.mediadiscovery/'
            'assets/samples/",\n    "list": [\n        "Slovenia Bled.jpg"\n    ]\n};\n'
        ).encode()

        def fw(setting, extra=()):
            class Fw:
                files = {
                    gen.NO_SIGNAL_PHOTOS: photos,
                    "etc/palm/defaultSettings.json": json.dumps(
                        [{"category": "general", "value": {"noSignalScreenSaver": setting}}]
                    ).encode(),
                    **{p: b"" for p in extra},
                }

                def find(self, path, paks=None):
                    path = path.lstrip("/")
                    return ("rootfs.pak", path) if path in self.files else None

                def read(self, pak, path):
                    return self.files[path]

            return Fw()

        blank = gen.no_signal_blank(fw("on"), ["rootfs.pak"])
        self.assertIn("names 2 photos", blank["source"])
        self.assertIn("noSignalScreenSaver on", blank["source"])
        sample = (
            "usr/palm/applications/com.webos.app.mediadiscovery/assets/samples/Slovenia Bled.jpg"
        )
        self.assertIsNone(gen.no_signal_blank(fw("on", [sample]), ["rootfs.pak"]))
        self.assertIsNone(gen.no_signal_blank(fw("off"), ["rootfs.pak"]))

    def test_screensaver_gate(self):
        """The screensaver fact: the gate is there where the input apps' model ends a saver that is
        not its own, with the cases isScreenSaverRequested accepts; a firmware without the file, or
        whose closeScreenSaver does not end it, has none."""
        qml = (
            "    function closeScreenSaver() {\n"
            "        if (tvPowerService.screensaverState === false) return;\n"
            "        if (isScreenSaverRequested() === true) return;\n"
            "        tvPowerService.turnOnScreen();\n"
            "    }\n"
            "    function isScreenSaverRequested() {\n"
            '        if (modelManager.getModel("dvrModel").requestScreenSaver) return true;\n'
            '        if (modelManager.getModel("hybridTvModel").isDmostScreenSaver) return true;\n'
            "        return false;\n"
            "    }\n"
        )

        def fw(text):
            class Fw:
                paks = ["rootfs.pak"]

                def find(self, path, paks=None):
                    return ("rootfs.pak", path) if text is not None else None

                def read(self, pak, path):
                    return text.encode()

            return Fw()

        row = gen.screensaver_of(fw(qml))
        self.assertTrue(row["gate"])
        self.assertIn("(requestScreenSaver, isDmostScreenSaver)", row["source"])
        self.assertFalse(gen.screensaver_of(fw(None))["gate"])
        self.assertFalse(gen.screensaver_of(fw(qml.replace("turnOnScreen", "other")))["gate"])
        self.assertFalse(row["screenmanager"])

    def test_screensaver_screenmanager(self):
        """The screensaver fact's screenmanager: true, with its evidence, where the firmware's
        screenmanager logs "full screen playing" and calls tvpower's turnOnScreen."""
        files = {
            "usr/sbin/screenmanager": b"\0full screen playing : %s\0"
            b"luna://com.webos.service.tvpower/power/turnOnScreen\0"
        }

        def fw(files):
            class Fw:
                paks = ["rootfs.pak"]

                def find(self, path, paks=None):
                    return ("rootfs.pak", path) if path in files else None

                def read(self, pak, path):
                    return files[path]

            return Fw()

        row = gen.screensaver_of(fw(files))
        self.assertTrue(row["screenmanager"])
        self.assertFalse(row["gate"])
        self.assertIn("rootfs.pak:/usr/sbin/screenmanager ends a Screen Saver", row["source"])
        self.assertFalse(gen.screensaver_of(fw({}))["screenmanager"])
        other = {"usr/sbin/screenmanager": b"luna://com.webos.service.tvpower/power/turnOnScreen"}
        self.assertFalse(gen.screensaver_of(fw(other))["screenmanager"])

    def test_screensaver_acb(self):
        """The screensaver fact's acb: true, with its evidence, where AcbService has
        ScreenSaverMgr::turnOnScreen and calls tvpower's turnOnScreen."""
        files = {
            "usr/sbin/AcbService": b"\0_ZN14ScreenSaverMgr12turnOnScreenEb\0/power/turnOnScreen\0"
        }

        class Fw:
            paks = ["rootfs.pak"]

            def __init__(self, files):
                self.files = files

            def find(self, path, paks=None):
                return ("rootfs.pak", path) if path in self.files else None

            def read(self, pak, path):
                return self.files[path]

        row = gen.screensaver_of(Fw(files))
        self.assertTrue(row["acb"])
        self.assertFalse(row["screenmanager"])
        self.assertIn("rootfs.pak:/usr/sbin/AcbService ScreenSaverMgr::turnOnScreen", row["source"])
        self.assertFalse(gen.screensaver_of(Fw({}))["acb"])
        no_call = {"usr/sbin/AcbService": b"_ZN14ScreenSaverMgr12turnOnScreenEb"}
        self.assertFalse(gen.screensaver_of(Fw(no_call))["acb"])
        no_sym = {"usr/sbin/AcbService": b"/power/turnOnScreen\0"}
        self.assertFalse(gen.screensaver_of(Fw(no_sym))["acb"])


class StandbyFactTest(unittest.TestCase):
    """The standby fact: lginput2_prepare_suspend is false where this lginput2 never answers
    btmngr's Prepare Suspend."""

    FUNCS = [
        (0x1000, 0x40, "xpa_power_registerPrepareSuspendCallback"),
        (0x1100, 0x40, "_xpa_power_checkDisconnectThread"),
        (0x1200, 0x40, "xpa_power_registerPrepareSuspendSubscribe"),
        (0x1300, 0x40, "xpa_wbs_gap_responseBtPrepareSuspendDone"),
        (0x1400, 0x40, "xpa_power_registerPower"),
        (0x1500, 0x40, "doSuspend"),
    ]

    def row(self, branches, present=True):
        syms = {
            "xpa_power_registerPrepareSuspendSubscribe": (0x1200, 0x40),
            "xpa_wbs_gap_responseBtPrepareSuspendDone": (0x1300, 0x40),
        }

        class Code:
            def __init__(self, data):
                pass

            def symbol(self, name):
                return syms.get(name) if present else None

            def disassemble(self):
                return "\n".join(f"   {a:x}:\tf7ff fad6 \tbl\t{t:x} <x>" for a, t in branches)

        class Fw:
            paks = ["rootfs.pak"]

            def find(self, path, paks=None):
                return ("rootfs.pak", path)

            def read(self, pak, path):
                return b""

        with (
            mock.patch.object(gen, "Code", Code),
            mock.patch.object(gen, "_function_ranges", lambda data: self.FUNCS),
        ):
            return gen.standby_of(Fw())

    def test_answer_only_from_the_callback(self):
        """No call to the subscribe function, and the answer called from the callback and its
        thread only: false, with the evidence."""
        row = self.row([(0x1010, 0x1300), (0x1110, 0x1300)])
        self.assertFalse(row["lginput2_prepare_suspend"])
        self.assertIn("rootfs.pak:/usr/sbin/lginput2", row["source"])
        self.assertIn("nothing calls it", row["source"])

    def test_subscribed(self):
        """The subscribe function is called (W21A): true."""
        row = self.row([(0x1410, 0x1200), (0x1010, 0x1300)])
        self.assertTrue(row["lginput2_prepare_suspend"])

    def test_answered_elsewhere(self):
        """No subscribe, but the answer is called from the power state code (W22H): true."""
        row = self.row([(0x1010, 0x1300), (0x1510, 0x1300)])
        self.assertTrue(row["lginput2_prepare_suspend"])
        self.assertIn("0x1510", row["source"])

    def test_no_such_functions(self):
        """A lginput2 without the functions: true."""
        self.assertTrue(self.row([], present=False)["lginput2_prepare_suspend"])


class NdlAreaTest(unittest.TestCase):
    """judge_ndl_area: an ACB timeout is no result; else MAIN must leave the stale full screen."""

    LOG = (
        "video: n4 connect, 2 context(s)\n"
        "video:   MAIN SHOWN registered=1 connected=1 mute=0 window=0,0 3840x2160 (full screen)"
        " stream=1216x684@30.000 input=3:0\n"
        "video:   SUB registered=1 connected=0 mute=0 window=0,0 0x0 stream=0x0@0.000 input=0:0\n"
        "video: n10 rect, 2 context(s)\n"
        "video:   MAIN SHOWN registered=1 connected=1 mute=0 window=0,0 7680x4320"
        " stream=1280x720@30.000 input=3:0\n"
    )

    def test_rects(self):
        self.assertEqual(
            tvsuite.main_rects(self.LOG),
            [[0, 0, 3840, 2160, True, 1216, 684], [0, 0, 7680, 4320, True, 1280, 720]],
        )

    def test_applied(self):
        item = tvsuite.judge_ndl_area(dict(main=tvsuite.main_rects(self.LOG)), "ACB OK\nacb_rc=0")
        self.assertEqual(item[:2], ("ndl.area", "PASS"))
        self.assertIn("7680x4320", item[2])

    def test_stale(self):
        main = tvsuite.main_rects(self.LOG)[:1]
        item = tvsuite.judge_ndl_area(dict(main=main), "ACB OK")
        self.assertEqual(item[1], "FAIL")

    def test_timeout_is_no_result(self):
        """Whatever MAIN shows, a timed-out AcbService is neither a pass nor a fail."""
        for main in ([], tvsuite.main_rects(self.LOG), tvsuite.main_rects(self.LOG)[:1]):
            item = tvsuite.judge_ndl_area(dict(main=main), "ACB TIMEOUT 2: gave up\nacb_rc=3")
            self.assertEqual(item[1], "SKIP")
            self.assertIn("no result", item[2])

    def test_no_answer_or_window(self):
        self.assertEqual(tvsuite.judge_ndl_area(dict(main=[]), "")[1], "FAIL")
        self.assertEqual(tvsuite.judge_ndl_area(dict(main=[]), "ACB OK")[1], "FAIL")
        self.assertEqual(tvsuite.judge_ndl_area(dict(error="x"), "ACB OK")[1], "FAIL")


class NdlTest(unittest.TestCase):
    TEXT = (
        "ndl=launch {{}}\n"
        "ndl=0 first unit taken\n"
        "ndl=120 cb event 22 \n"
        "ndl=api={api} frames=300 fed_frames=300 chunks=469 fed_chunks=469 fed_ms=10010 refused=3 "
        "gaveup=0 events=2 done={done} first=0 last=299 backwards=0\n"
    )
    VIDEO = [dict(codec="h264", decoded=300, shown=300, mode="sw", errors=0)]

    def media(self, **kw):
        m = dict(
            video=self.VIDEO,
            codes=[[t, "ndl", t * 30] for t in range(11)],
            **FULL,
            marks=[[t + 0.05, 20, t] for t in range(10)],
            heard_from="media audio",
        )
        m.update(kw)
        return m

    def text(self, api="ndl2", done=0):
        return self.TEXT.format(api=api, done=done)

    def test_needs_from_the_app(self):
        """Each API's library and lookups come from its file of tests/regress/ndl."""
        libs = {api: tvsuite.ndl_needs(api)[0] for api, _ in tvsuite.NDL_APIS}
        self.assertEqual(
            libs,
            {
                "ndl2": "libNDL_directmedia.so.1",
                "ndl1": "libNDL_directmedia.so.1",
                "esplayer": "libndl-directmedia2.so.1",
                "lgnc": "liblgncopenapi.so.2",
            },
        )
        self.assertIn(("NDL_DirectMediaLoad",), tvsuite.ndl_needs("ndl2")[1])
        self.assertIn(("NDL_DirectVideoPlayWithCallback",), tvsuite.ndl_needs("ndl1")[1])
        self.assertNotIn(("NDL_DirectMediaLoad",), tvsuite.ndl_needs("ndl1")[1])
        self.assertIn(("LGNC_DIRECTAUDIO_Play",), tvsuite.ndl_needs("lgnc")[1])

    def test_plan(self):
        """The newest API present, and LGNC where it is there besides; none: SKIP citing the row;
        no row: FAIL."""
        yes, no = dict(present=True, source="y"), dict(present=False, source="lib exports no X")
        row = dict(ndl2=no, ndl1=yes, esplayer=no, lgnc=yes)
        self.assertEqual(tvsuite.ndl_plan({"ndl": row}), (["ndl1", "lgnc"], []))
        row = dict(ndl2=yes, ndl1=yes, esplayer=no, lgnc=no)
        self.assertEqual(tvsuite.ndl_plan({"ndl": row}), (["ndl2"], []))
        row = dict(ndl2=no, ndl1=no, esplayer=no, lgnc=yes)
        self.assertEqual(tvsuite.ndl_plan({"ndl": row}), (["lgnc"], []))
        none = dict(ndl2=no, ndl1=no, esplayer=no, lgnc=no)
        run, ((check, status, why),) = tvsuite.ndl_plan({"ndl": none})
        self.assertEqual((run, check, status), ([], "ndl.direct", "SKIP"))
        self.assertIn("lgnc: lib exports no X", why)
        run, ((check, status, why),) = tvsuite.ndl_plan({})
        self.assertEqual((run, status), ([], "FAIL"))
        self.assertIn("--table ndl", why)

    def test_pass(self):
        """Every unit taken, the clip on screen to its end and its marks heard: PASS, with the
        facts and the A/V offset."""
        check, status, why = tvsuite.judge_ndl("ndl2", self.text(), self.media())
        self.assertEqual((check, status), ("ndl.ndl2", "PASS"), why)
        self.assertIn("NDL DirectMedia v2: fed 300/300 video, 469/469 audio units", why)
        self.assertIn("on screen frames 0..300 of 300", why)
        self.assertIn("track 20 heard, 10 of 10 seconds (media audio)", why)
        self.assertIn("callbacks event 22", why)
        self.assertRegex(why, r"A/V [+-]\d+ ms")

    def test_fails(self):
        """Each way it can go wrong names itself."""
        gave = (
            self.text().replace("fed_frames=300", "fed_frames=40").replace("gaveup=0", "gaveup=1")
            + "ndl=900 gave up: video unit 40 refused for 5001 ms (rc 1)\n"
        )
        for api, text, media, want in (
            (
                "ndl2",
                "ndl=launch {}\nndl=no symbol NDL_DirectMediaLoad\n",
                {},
                "no symbol NDL_DirectMediaLoad",
            ),
            ("lgnc", "ndl=launch {}\nndl=video open failed: -1\n", {}, "video open failed: -1"),
            (
                "ndl2",
                "ndl=load failed: x\nndl=no playback: ndl2 did not open\n"
                "media=NDL Err [dmplayer.cpp::Load] Invalid Load Parameter\n",
                {},
                "media stack: NDL Err [dmplayer.cpp::Load] Invalid Load Parameter",
            ),
            ("ndl2", gave, self.media(), "fed 40 of 300 video units and 469 of 469 audio units"),
            ("ndl2", gave, self.media(), "(gave up: video unit 40 refused"),
            ("ndl2", self.text(), self.media(codes=[[0, None, None]]), "decoded, not shown"),
            ("ndl2", self.text(), self.media(marks=[], heard_from=None), "no DTMF heard"),
            ("ndl2", self.text(), self.media(video=[]), "no H.264 decoded on the host"),
            ("ndl1", self.text("ndl1", done=12), self.media(), "12 of 300 units called back done"),
            ("ndl2", self.text("lgnc"), self.media(), "the app ran lgnc, ndl2 asked"),
            (
                "ndl2",
                self.text() + "crashes=ndlcheck.123\n",
                self.media(),
                "crash reports: ndlcheck.123",
            ),
        ):
            check, status, why = tvsuite.judge_ndl(api, text, media)
            self.assertEqual(status, "FAIL", (api, want, why))
            self.assertIn(want, why)
        status, why = tvsuite.judge_ndl("ndl1", self.text("ndl1", done=300), self.media())[1:]
        self.assertEqual(status, "PASS", why)
        self.assertIn("done 300 (0..299)", why)

    def test_place_on_screen(self):
        """The code must be where the app's window puts it: the whole screen, turned with it when
        the capture stands on end; a zoomed picture fails, naming both places."""
        zoomed = self.media(code_at=[[t, 259, 247, 221.5, 0] for t in range(11)])
        why = tvsuite.judge_ndl("esplayer", self.text("esplayer"), zoomed)[2]
        self.assertIn(
            "shown at the wrong place or scale (expected about 130,124 size 112, saw 259,247 "
            "size 222)",
            why,
        )
        portrait = self.media(code_at=[[0, 416.5, 129.5, 111.0, 90]], capture=[540, 960])
        status, why = tvsuite.judge_ndl("ndl2", self.text(), portrait)[1:]
        self.assertEqual(status, "PASS", why)
        level = self.media(code_at=[[0, 129.5, 123.5, 111.0, 0]], capture=[540, 960])
        why = tvsuite.judge_ndl("ndl2", self.text(), level)[2]
        self.assertIn("turned 0 degrees in a portrait capture", why)
        status, why = tvsuite.judge_ndl("ndl2", self.text(), self.media(code_at=[]))[1:]
        self.assertEqual(status, "FAIL")
        self.assertIn("the code's place on screen not read", why)

    RACE = (
        "lgesp=Mar  1 00:00:01 tv ndl_esplayer: [Display] first frame presented\n"
        "ndl=50 cb event 2 HIGH_THRESHOLD_VIDEO\n"
    )

    def race(self, api="esplayer", lg=None, called=()):
        """An Esplayer run's text with the race's markers (lg: the LG lines instead), without the
        callbacks in drop, and its units all taken."""
        text = self.text(api)
        text = text.replace("ndl=120 cb event 22 \n", "") + (self.RACE if lg is None else lg)
        return text + "".join(
            f"ndl=9 cb event {n} {name}\n"
            for n, name in ((0, "FIRST_FRAME_PRESENTED"), (5, "HIGH_THRESHOLD_AUDIO"))
            if name in called
        )

    def test_looper_race_signature(self):
        """LG's MessageLooper startup race: all four markers, and nothing narrower or wider."""
        self.assertTrue(tvsuite.ndl_looper_race("esplayer", self.race()))
        # one marker alone is not it: the callbacks came, or the mediaVideoData line did
        for text in (
            self.race(called=("FIRST_FRAME_PRESENTED",)),
            self.race(called=("HIGH_THRESHOLD_AUDIO",)),
            self.race(lg=self.RACE.split("\n")[0] + "\nlgesp=x [Acb] send mediaVideoData : {}\n"),
            self.race(lg=""),  # the first-frame line not logged
            self.race(api="ndl2"),
            self.race().replace("fed_frames=300", "fed_frames=40"),
            self.race().replace("gaveup=0", "gaveup=1"),
            "ndl=launch {}\nndl=no symbol NDL_EsplayerCreate\n" + self.RACE,
        ):
            self.assertFalse(tvsuite.ndl_looper_race("esplayer", text), text)
        self.assertFalse(tvsuite.ndl_looper_race("ndl2", self.race()))

    def test_looper_race_retry(self):
        """Only a FAIL with the signature is retried; the retry's PASS passes and says why, its FAIL
        (whatever its signature) fails with both attempts."""
        text = self.race()
        failed = ("ndl.esplayer", "FAIL", "no first frame")
        self.assertTrue(tvsuite.ndl_retry("esplayer", failed, text))
        self.assertFalse(tvsuite.ndl_retry("esplayer", ("ndl.esplayer", "PASS", "ok"), text))
        self.assertFalse(tvsuite.ndl_retry("esplayer", failed, self.text("esplayer")))
        self.assertFalse(
            tvsuite.ndl_retry("esplayer", failed, self.race(called=("HIGH_THRESHOLD_AUDIO",)))
        )
        passed = tvsuite.ndl_after_retry(failed, ("ndl.esplayer", "PASS", "facts"))
        self.assertEqual(passed[:2], ("ndl.esplayer", "PASS"))
        self.assertIn("MessageLooper startup race", passed[2])
        self.assertTrue(passed[2].startswith("facts; "))
        again = tvsuite.ndl_after_retry(failed, ("ndl.esplayer", "FAIL", "no DTMF heard"))
        self.assertEqual(again[:2], ("ndl.esplayer", "FAIL"))
        self.assertIn("no DTMF heard", again[2])
        self.assertIn("first attempt: no first frame", again[2])

    def test_card_heard(self):
        """The sound card's recording counts where the media audio has no marks."""
        import tempfile
        from unittest import mock

        heard = {"media.wav": {"marks": []}, "card.wav": {"marks": [[0.1, 20, 0]]}}
        with tempfile.TemporaryDirectory() as d:
            for name, data in (
                ("media.wav", b"\0" * 4096),
                ("card.wav", b"\0" * 4096),
                ("viewer.log", b"x\n"),
                ("media-helper.log", b""),
            ):
                with open(os.path.join(d, name), "wb") as f:
                    f.write(data)
            with (
                mock.patch.object(tvsuite, "sound_codes", lambda w: heard[os.path.basename(w)]),
                mock.patch.object(tvsuite, "screen_codes", lambda shots: {"codes": []}),
            ):
                facts = tvsuite.media_facts(d)
        self.assertEqual((facts["marks"], facts["heard_from"]), ([[0.1, 20, 0]], "the sound card"))

    def test_expect_table_ndl(self):
        """Every target's table has the ndl row; from the firmwares: LGNC on webOS 1 to 5, Esplayer
        on some webOS 2 and 3, NDL v1 on 3.5 to 4.5, v2 from 5 on."""
        table = expect_table()
        newest = {t: tvsuite.ndl_plan(row)[0][:1] for t, row in table.items()}
        self.assertEqual(newest["h13-afro"], ["lgnc"])
        self.assertEqual(newest["lm15u-beehive"], ["esplayer"])
        self.assertEqual(newest["m3-goldilocks"], ["ndl1"])
        self.assertEqual(newest["k8hp-ombre"], ["ndl2"])
        self.assertEqual(tvsuite.ndl_plan(table["k5lp-goldilocks2"])[0], ["ndl1", "lgnc"])
        self.assertFalse(table["o22-queue"]["ndl"]["lgnc"]["present"])
        # webOS 5's LGNC still loads json-c 2, which the firmware does not ship
        for t in ("k6lp-jhericurl", "k6hp-jhericurl"):
            self.assertIn("libjson-c.so.2", table[t]["ndl"]["lgnc"]["source"])
            self.assertEqual(tvsuite.ndl_plan(table[t])[0], ["ndl2"])

    def test_ndl_of(self):
        """The generator's row: each API by its library's exported names."""
        libs = ("usr/lib/libNDL_directmedia.so.1", "usr/lib/liblgncopenapi.so.2")

        class Fw:
            paks = ["rootfs.pak"]

            def find(self, path):
                return ("rootfs.pak", path) if path in libs else None

            def read(self, pak, path):
                return path.encode()

        v1 = {n for (n,) in tvsuite.ndl_needs("ndl1")[1]}
        lgnc = {n for (n,) in tvsuite.ndl_needs("lgnc")[1]} - {"LGNC_PLUGIN_SetAppId"}
        real = gen.exports
        gen.exports = lambda data: v1 if b"NDL" in data else lgnc
        try:
            row = gen.ndl_of(Fw())
        finally:
            gen.exports = real
        self.assertTrue(row["ndl1"]["present"], row["ndl1"])
        self.assertIn("exports all 12 NDL DirectMedia v1 symbols", row["ndl1"]["source"])
        self.assertEqual(row["ndl2"]["missing"][0], "NDL_DirectMediaLoad")
        self.assertFalse(row["esplayer"]["present"])
        self.assertIn("no usr/lib/libndl-directmedia2.so.1", row["esplayer"]["source"])
        self.assertEqual(row["lgnc"]["missing"], ["LGNC_PLUGIN_SetAppId"])

    def test_ndl_of_lgnc_loads(self):
        """LGNC with every symbol but a library it loads by name missing (webOS 5's json-c 2) is
        absent, citing the library; with them all there it is present."""
        files = {"usr/lib/liblgncopenapi.so.2", "usr/lib/libglib-2.0.so.0"}

        class Fw:
            paks = ["rootfs.pak"]

            def find(self, path):
                return ("rootfs.pak", path) if path in files else None

            def read(self, pak, path):
                return path.encode()

        lgnc = {n for (n,) in tvsuite.ndl_needs("lgnc")[1]}
        saved = gen.exports, gen.required_loads, gen.needed
        gen.exports = lambda data: lgnc
        gen.needed = lambda data: []
        gen.required_loads = lambda data: ["libglib-2.0.so.0", "libjson-c.so.2"]
        try:
            row = gen.ndl_of(Fw())["lgnc"]
            self.assertFalse(row["present"], row)
            self.assertIn("loads libjson-c.so.2, which the firmware does not ship", row["source"])
            files.add("usr/lib/libjson-c.so.2")
            self.assertTrue(gen.ndl_of(Fw())["lgnc"]["present"])
        finally:
            gen.exports, gen.required_loads, gen.needed = saved

    def test_required_loads(self):
        """The dlopen table's entries ({name, symbols, count, handle}, each symbol {slot, name})
        count; a plain list of names (the preloads, failures ignored) does not."""
        import struct

        base = 0x1000  # one PT_LOAD at file offset 0, so a VA is base + the offset
        strings = b"\0libjson-c.so.2\0libyajl.so.1\0json_tokener_parse\0"
        json_va = base + 1
        yajl_va = base + strings.index(b"libyajl")
        sym_va = base + strings.index(b"json_tokener_parse")
        body = strings + b"\0" * (-len(strings) % 4)
        syms_va = base + len(body)
        body += struct.pack("<II", 0, sym_va)
        body += struct.pack("<IIII", json_va, syms_va, 1, 0)  # the dlopen table's entry
        body += struct.pack("<II", yajl_va, 0)  # the preload list: names, then 0
        ph_off = 0x34
        data_off = ph_off + 32
        ehdr = (
            b"\x7fELF\x01\x01\x01"
            + b"\0" * 9
            + struct.pack("<HHIIIIIHHHHHH", 3, 40, 1, 0, ph_off, 0, 0, 52, 32, 1, 40, 0, 0)
        )
        img = bytearray(ehdr + b"\0" * (data_off - len(ehdr)))
        img += b"\0" * (0x100 - len(img))
        start = len(img)
        img += body
        # one segment from file offset 0, so the body's offset k is at base + k
        img[ph_off : ph_off + 32] = struct.pack(
            "<IIIIIIII", 1, 0, base - start, base - start, len(img), len(img), 5, 4
        )
        self.assertEqual(gen.required_loads(bytes(img)), ["libjson-c.so.2"])


if __name__ == "__main__":
    unittest.main()


SAVER_SRC = os.path.join(REGRESS, "guest.sh")


def run_screensaver(tmp_path, sender, windows, args, played=True):
    """guest.sh's screensaver function with the guest mocked: a Screen Saver at uptime 10.2 that
    the firmware ends 0.5 s later, tvpowerd naming `sender` (or none), `windows` the window
    playing_at finds, AcbService's log with utp.broadcast's setPlayState playing if `played`.
    Returns (exit status, output)."""
    import subprocess

    funcs = subprocess.run(
        ["sed", "-n", "/^screensaver() {/,/^}/p;/^state_at() /p", SAVER_SRC],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "screensaver()" in funcs and "state_at()" in funcs
    sender_line = f"[ 10.7] tvpowerd TURNON_SENDER {{}} sender: {sender}" if sender else ""
    play_line = (
        "[ 10.6] AcbService [] acb-svc.info INFO {} [AcbService::setPlayState] is called by "
        '"com.webos.service.utp.broadcast". (payload : {"appId":"com.webos.app.livetv",'
        '"pipelineId":"C5a","playState":"playing"})'
        if played
        else ""
    )
    script = f"""
scale=1
CLOCK={tmp_path}/clock
echo 10.0 > $CLOCK
up() {{ cat $CLOCK; }}
sleep() {{ awk -v c=$(cat $CLOCK) 'BEGIN {{ printf "%.1f\\n", c + 1 }}' > $CLOCK; }}
in_webos() {{ case "$1" in *turnOnScreenSaver*) echo '{{"returnValue":true}}' ;; esac; }}
power_watch() {{ :; }}
power_unwatch() {{ :; }}
saver_watch() {{ :; }}
power_states() {{ printf '10.2 ScreenSaver idle\\n10.7 Active idle\\n'; }}
log_since() {{ case "$1" in *setPlayState*) echo '{play_line}' ;; *) echo '{sender_line}' ;; esac; }}
playing_at() {{ echo '{windows}'; }}
last_reply() {{ echo; }}
{funcs}
screensaver 60 {args}
"""
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


ACB = "com.webos.service.acb.client"


def test_screensaver_acb_ends(tmp_path):
    """The firmware's AcbService ends the saver after Live TV plays again: SKIP with the sender
    and the setPlayState, only where tv-expect's screensaver acb is set, tvpowerd names the ACB
    service and AcbService's log has utp.broadcast playing."""
    rc, out = run_screensaver(tmp_path, ACB, "", "0 0 1")
    assert rc == 0 and "SCREENSAVER SKIP: the firmware's AcbService ends" in out, out
    assert f"TURNON_SENDER {ACB}" in out and '"playState":"playing"' in out
    # no fact: the same end is a failure naming the sender
    rc, out = run_screensaver(tmp_path, ACB, "", "0 0 0")
    assert rc == 1 and f"(by {ACB})" in out, out
    # the screenmanager fact alone does not accept the ACB service
    rc, out = run_screensaver(tmp_path, ACB, "window1", "0 1 0")
    assert rc == 1 and "SKIP" not in out, out
    # nothing played again, another sender or none: failures
    rc, out = run_screensaver(tmp_path, ACB, "", "0 0 1", played=False)
    assert rc == 1 and "SKIP" not in out, out
    rc, out = run_screensaver(tmp_path, "com.webos.app.livetv", "", "0 0 1")
    assert rc == 1 and "SKIP" not in out, out
    rc, out = run_screensaver(tmp_path, "", "", "0 0 1")
    assert rc == 1 and "SKIP" not in out, out


def test_screensaver_manager_still_ends(tmp_path):
    """The screenmanager case keeps its SKIP, with or without a sender line."""
    sm = "com.webos.service.screenmanager"
    for sender in (sm, ""):
        rc, out = run_screensaver(tmp_path, sender, "window1", "0 1 0")
        assert rc == 0 and "the firmware's screenmanager ends" in out, out
    rc, out = run_screensaver(tmp_path, ACB, "window1", "0 1 0", played=False)
    assert rc == 1, out
    # a firmware with both facts: the manager's case still needs its window
    rc, out = run_screensaver(tmp_path, "", "", "0 1 1")
    assert rc == 1, out


def test_screensaver_dispatch_passes_acb():
    """guest.sh's screensaver command hands every tv-expect fact (gate, screenmanager, acb) on."""
    with open(SAVER_SRC) as f:
        line = next(x for x in f if x.startswith("screensaver) "))
    assert all(f'"${{{n}:-0}}"' in line for n in (3, 4, 5)), line
