# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The LG mock's smartConfig answer (host/helpers/network/lg_answers.py): the items the voice
service needs, in the shape LG's real answer has (docs/research/voice-recognition-path.md)."""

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
    assert all(isinstance(i["switch"], bool) for i in info["itemList"])
    assert info["blockedAppList"] == {"appList": [], "appCount": 0}
