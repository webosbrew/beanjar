# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The LG mock's smartConfig answer (host/helpers/network/lg_answers.py): the items the voice
service needs, in the shape LG's real answer has (docs/research/voice-recognition-path.md)."""

import hashlib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "host/helpers/network"))
import lg_sdp

HOST = "AIC.wiseconfig.lgtvcommon.com"


def smart_config():
    answer, known = lg_sdp.lookup("POST", HOST, "/smartConfig/getConfig")
    assert known and answer["name"] == "smartConfig"
    status, _headers, body = lg_sdp.render(answer, {}, HOST)
    assert status == 200
    return json.loads(body)


def test_list_of_one_key_items_with_nlp_and_services_info():
    data = smart_config()
    assert re.fullmatch(r"[0-9a-f]{32}", data["smartConfigVer"])
    items = data["smartConfig"]
    assert all(isinstance(i, dict) and len(i) == 1 for i in items)
    names = [next(iter(i)) for i in items]
    assert len(set(names)) == len(names), "one item per requester"
    assert {"nlp", "services_info"} <= set(names)


def test_initservices_names_the_version_getconfig_answers():
    # sdx fetches getConfig only when initServices.smartConfigVer differs from its cache's, and
    # keeps the answer only when its smartConfigVer is the same string
    answer, known = lg_sdp.lookup("POST", "us.lgtvsdp.com", "/rest/sdp/v14.0/initservices")
    assert known and answer["name"] == "initservices"
    _status, _headers, body = lg_sdp.render(answer, {}, "us.lgtvsdp.com")
    version = json.loads(body)["initServices"]["smartConfigVer"]
    assert version == smart_config()["smartConfigVer"] != "0.0"


def test_version_follows_the_content():
    # a changed SMART_CONFIG gets a new version, so TVs that cached the old one fetch it again
    import lg_answers

    compact = json.dumps(lg_answers.SMART_CONFIG, sort_keys=True, separators=(",", ":"))
    assert lg_answers.SMART_CONFIG_VER == hashlib.md5(compact.encode()).hexdigest()


def test_nlp_names_the_voice_model_and_its_languages():
    by = {k: v for i in smart_config()["smartConfig"] for k, v in i.items()}
    fw = by["nlp"]["voiceFramework"]
    assert fw["voiceKeyBindings"]["webOSVoice"] == ["thinQtv"]
    model = fw["voiceModels"]["thinQtv"]
    assert model["default"] is True
    assert model["components"]["sttEngine"] == "lg.thinqai.adapter"
    langs = model["supportedLanguages"]
    assert set(langs) == {"stt", "nlp", "longDistance"}
    # voiceconductor's getSupportedLanguages returns the stt map: en-US served by en-US
    assert langs["stt"]["en-US"] == "en-US" and len(langs["stt"]) == 38
    assert langs["nlp"]["en-US"] == "en-US"
    assert langs["longDistance"]["en-US"] == "en-US"


def test_services_info_has_switches_and_the_block_list():
    by = {k: v for i in smart_config()["smartConfig"] for k, v in i.items()}
    info = by["services_info"]
    assert info["itemList"] and all(set(i) == {"name", "switch"} for i in info["itemList"])
    assert all(i["switch"] in ("on", "off") for i in info["itemList"])
    for key in ("blockedAppList", "AdIdWhiteList", "NewAdIdWhiteList"):
        assert info[key] == {"appList": [], "appCount": 0}


def test_answered_whatever_host_header_sdx_sends():
    # W22O's sdx names the SDP server in Host when it fetches from wiseconfig
    answer, known = lg_sdp.lookup("POST", "US.lgtvsdp.com", "/smartConfig/getConfig")
    assert known and answer["name"] == "smartConfig"


def test_country_detection_answers_the_tvs_own_country_and_ric():
    # W22O's sdx asks it for the ric (the host label of the smartConfig fetch) on a fresh TV
    path = "/rest/sdp/v14.0/country"
    answer, known = lg_sdp.lookup("GET", "us.lgtvsdp.com", path)
    assert known and answer["name"] == "country"
    headers = {"X-Device-Country": "US"}
    _status, _headers, body = lg_sdp.render(answer, headers, "us.lgtvsdp.com", path=path)
    assert json.loads(body) == {"country": {"code": "US", "threecode": "USA", "ricCode": "AIC"}}
    # v5.1's country detection stays unanswered (its change-country path asks for a reboot)
    _answer, known = lg_sdp.lookup("GET", "us.lgtvsdp.com", "/rest/sdp/v5.1/country")
    assert not known
