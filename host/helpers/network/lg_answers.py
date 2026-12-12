# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What lg_services = "mock" answers to LG's SDP server and LG's other web hosts (lg_sdp.py): data
only, no code. A TV whose LG account side works, with every logging and upload switch off and no
content.

ROUTES is read in order; the first entry whose host class (lg_hosts.py's "class", "sdp" unless
listed in "classes"), method ("GET" and "POST" unless listed in "methods") and path (a regular
expression searched in the request's path, query left out) match is the answer:
  name     what it is, for the log
  status   the HTTP status (200 unless given)
  body     a JSON value, sent compact; or
  text     a string body, with "type" its Content-Type
  type     the Content-Type (application/json;charset=UTF-8 unless given)
  echo     true: the body is the request itself as JSON, {"result": "Mocked result", "request": the
           request line as received, "headers": every request header as "Name: value" in received
           order}; never the request body. "type" is its Content-Type (JSON unless given)
  headers  extra (name, value) pairs
In strings of body, text and headers: ${now_ms} and ${now_s} are the host's clock (Unix ms and s),
${country}, ${country3} and ${ric} the requesting TV's country (alpha-2, alpha-3) and LG's region
code for it (COUNTRIES, from the request's X-Device-Country, else the SDP host's prefix). A 2xx
answer also carries X-Server-Time (Unix ms), the TV's clock source "sdp".

No match is DEFAULT: a 404 whose JSON body echoes the request, so whoever sees the response knows it was
mocked and what was asked, logged as "unknown" in netns-lgmock.log so the path can be added here.
Shapes are the firmware clients' (docs/dev/architecture/network.md, "LG services").

Python 3 stdlib only, no imports.
"""

# alpha-2: (alpha-3, LG's ric: AIC the Americas, EIC Europe, KIC Korea and Asia)
COUNTRIES = {
    "US": ("USA", "AIC"),
    "CA": ("CAN", "AIC"),
    "MX": ("MEX", "AIC"),
    "BR": ("BRA", "AIC"),
    "GB": ("GBR", "EIC"),
    "DE": ("DEU", "EIC"),
    "FR": ("FRA", "EIC"),
    "IT": ("ITA", "EIC"),
    "ES": ("ESP", "EIC"),
    "NL": ("NLD", "EIC"),
    "KR": ("KOR", "KIC"),
    "JP": ("JPN", "KIC"),
    "AU": ("AUS", "KIC"),
    "IN": ("IND", "KIC"),
}
DEFAULT_COUNTRY = "US"
# LG's region code for a country the table above lacks, by the firmware's RMM group of it (the VM's
# country, lg_mock.py --country): the Americas' groups AIC, Europe's and CIS's EIC, the rest KIC
RIC_BY_GROUP = {"US": "AIC", "BR": "AIC", "EU": "EIC", "CS": "EIC"}

# A path the table does not know: LG's 404 for an unknown resource, without the server time (LG
# sends X-Server-Time on success only), with the request echoed in a JSON object: firmware parsers
# take a reply as JSON (iconnectivity trims it back to its last "}" and spins on one without).
DEFAULT = {"name": "unknown", "status": 404, "echo": True}

# Upload policy with every unit off: uploadd (WT1H to queue) schedules a unit only when its "switch"
# is "on" ("There is no server-side consent for uploading log files." otherwise) and tells rdxd
# (setuploadswitch); pmlogd fetches no whitelist when updateYn starts with "N".
LOG_UNIT = {
    "switch": "off",
    "requestInterval": "86400",
    "retryIntervalOnError": "0",
    "retryIntervalOnFail": "0",
    "retryCount": "0",
}
LOGGING_STATUS = {
    "logUnit": [
        dict(LOG_UNIT, name=name) for name in ("normal_log", "crash_log", "crash_log_nosyslog")
    ],
    "checkInterval": "86400",
    "anonymousInterval": "24",
    "whitelist": {"checksum": "", "updateYn": "N", "url": "", "version": 0},
}

# services.itemList: LG's per-feature server switches (Home, oobe, homeconnect compare to "on");
# the names W22O's clients and LG's own mock data ask for, all off. sdx needs the list present.
ITEM_NAMES = (
    "google_home", "naver_clova", "kakao_home", "channel_plus", "personalized_recommendation",
    "membership_service", "rdp_service", "billing_service", "efs_service", "nudge_service",
    "nudge_server_request", "nudge_log_transfer", "airplay", "home_effect", "cpin_firstuse",
    "music_discovery", "ai_link", "search_recommendation", "room_connect", "amazon_echo",
    "auto_home_launch", "avmsd", "freeview_play", "full_home_boot", "get_now", "get_now_full",
    "lgshop_overlay", "streaming_live_tv", "thetake_acr", "yandex_alice", "igallery_tripadvisor",
    "matter_service",
)  # fmt: skip
COUNTRY = {"code": "${country}", "threecode": "${country3}", "ricCode": "${ric}"}
NOTICE_LIST = {"lastUpdatedTime": "0", "notice": []}
# TermsManager::parse_downloadTermsJson needs eulaList.eulas and eulaMergedFileUrl; no terms are
# listed, so nothing is downloaded and the firmware's own texts stand
EULA_LIST = {"eulas": [], "eulaMergedFileUrl": ""}
EULA_MAPPING_LIST = {"maxEulaMappingGroupId": "GR0000", "eulaInfo": []}
APP_LIST = {"appCount": 0, "appList": []}

# The services object (initservices' and services' answer from v9.2 on, cached by sdx for its
# callers): what LK5900's capture and W22O's parsers have, empty, every switch off. serverDomain's
# version 0 is never newer than the firmware's own (server_addr_version.conf), so no domain list is
# fetched.
SERVICES = {
    "needCheckHardwareFeature": "N",
    "loggingStatus": LOGGING_STATUS,
    "itemList": [{"name": name, "switch": "off"} for name in ITEM_NAMES],
    "noticeList": NOTICE_LIST,
    "country": COUNTRY,
    "eulaList": EULA_LIST,
    "eulaMappingList": EULA_MAPPING_LIST,
    "blockedAppList": APP_LIST,
    "premiumAppList": APP_LIST,
    "launcherPromotion": {"promotionId": "", "promotionCount": 0},
    "serverDomain": {"url": "", "version": "0"},
}

# One authentication object for every layout: sessionID (v9.2 to v14.0, sent back as
# X-Authentication) and accessToken, refreshToken and accessTokenDuration (6.5.0 on:
# AuthState::getCreateTokenData needs deviceSecret, accessToken, refreshToken and deviceUniqueID).
# accessTokenDuration is milliseconds (sdx divides it by 1000), and a token with 600 s or less left
# is "expiring soon": refreshed at once, and initservices is not sent with it. blockStolenTV must be
# "N" (AuthDataManager::set_stolen). No session exists anywhere: the values are fixed strings.
TOKEN_DURATION_MS = 86400000
AUTHENTICATION = {
    "deviceSecret": "emulator-device-secret",
    "sessionID": "emulator-session",
    "deviceUniqueID": "emulator-device",
    "accessToken": "emulator-access-token",
    "refreshToken": "emulator-refresh-token",
    "accessTokenDuration": TOKEN_DURATION_MS,
    "blockStolenTV": "N",
}
COOKIES = (
    ("Set-Cookie", "WMONID=emulator; Expires=Fri, 31-Dec-2049 23:59:59 GMT; Path=/"),
    ("Set-Cookie", "JSESSIONID=emulator; Path=/; HttpOnly"),
)

# The version part of an SDP path: rest/sdp/v14.0/ (v7.0 to v14.0), rest/apps/webos8.0/,
# rest/appstore/v10.0/, or the token layout's <service>/<x.y.z>/ (auth/9.0.0/, init/6.5.0/, ...)
SDP = r"^/(rest/(sdp|appstore|apps)/(v|webos)[0-9.]+|[a-z-]+/[0-9]+\.[0-9]+\.[0-9]+)/"

# sdx's smartConfig (LG's "all" answer, docs/research/voice-recognition-path.md, "The configuration
# answer from LG"): a list of one-key items, one per requester; sdx answers every getConfig
# {"requester": X} with item X's value, "Not supported requester" for a requester without one.
# Only the items a service needs are here. The language maps are LG's shape narrowed to what is
# recorded: of `stt`'s 103 locales, the 38 languages that serve them, each served by itself, and of
# `nlp` and `longDistance`, en-US.
VOICE_LANGUAGES_STT = {
    "ar-AE": "ar-AE",
    "ar-SA": "ar-SA",
    "cs-CZ": "cs-CZ",
    "da-DK": "da-DK",
    "de-DE": "de-DE",
    "el-GR": "el-GR",
    "en-AU": "en-AU",
    "en-CA": "en-CA",
    "en-GB": "en-GB",
    "en-US": "en-US",
    "es-ES": "es-ES",
    "es-MX": "es-MX",
    "fi-FI": "fi-FI",
    "fr-CA": "fr-CA",
    "fr-FR": "fr-FR",
    "he-IL": "he-IL",
    "hr-HR": "hr-HR",
    "hu-HU": "hu-HU",
    "id-ID": "id-ID",
    "it-IT": "it-IT",
    "ja-JP": "ja-JP",
    "ms-MY": "ms-MY",
    "nb-NO": "nb-NO",
    "nl-NL": "nl-NL",
    "pl-PL": "pl-PL",
    "pt-BR": "pt-BR",
    "pt-PT": "pt-PT",
    "ro-RO": "ro-RO",
    "ru-RU": "ru-RU",
    "sk-SK": "sk-SK",
    "sv-SE": "sv-SE",
    "th-TH": "th-TH",
    "tr-TR": "tr-TR",
    "uk-UA": "uk-UA",
    "vi-VN": "vi-VN",
    "zh-Hans-CN": "zh-Hans-CN",
    "zh-Hant-HK": "zh-Hant-HK",
    "zh-Hant-TW": "zh-Hant-TW",
}
SMART_CONFIG = [
    {
        "nlp": {
            "aiAssistant": {"switch": False},
            "voiceFramework": {
                "voiceKeyBindings": {"webOSVoice": ["thinQtv"], "webOSAmazon": ["amazonAlexa"]},
                "voiceModels": {
                    "thinQtv": {
                        "default": True,
                        "requiredPackages": [
                            "lg.thinqai",
                            "com.webos.service.voice.performer",
                            "com.webos.app.voice",
                        ],
                        "components": {
                            "sttEngine": "lg.thinqai.adapter",
                            "textNlpEngine": "lg.thinqai.adapter",
                            "voiceNlpEngine": "lg.thinqai.adapter",
                            "voicePerformer": "com.webos.service.voice.performer.plugin",
                            "allInOneVoiceUi": "@SYSTEM_VOICE_UI@",
                        },
                        "supportedLanguages": {
                            "stt": VOICE_LANGUAGES_STT,
                            "nlp": {"en-US": "en-US"},
                            "longDistance": {"en-US": "en-US"},
                        },
                    },
                },
            },
        }
    },
    # services_info as LG's cached answer has it: itemList's switches are the strings "on" and "off",
    # and both ad-id lists are an appList of {"id"} objects with its appCount
    {
        "services_info": {
            "itemList": [
                {"name": "airplay", "switch": "on"},
                {"name": "nudge_service", "switch": "on"},
                {"name": "matter_service", "switch": "on"},
                {"name": "get_now", "switch": "off"},
                {"name": "freeview_play", "switch": "off"},
            ],
            "blockedAppList": {"appList": [], "appCount": 0},
            "AdIdWhiteList": {"appList": [], "appCount": 0},
            "NewAdIdWhiteList": {"appList": [], "appCount": 0},
        }
    },
]
# smartConfig's version, LG's 32 hex digits: initservices names it in initServices.smartConfigVer,
# and sdx (13.30.56 process_smartConfigVer) fetches getConfig {"requester": "all", "smartConfigVer":
# it} when it differs from its cache's (a fresh TV's "0.0"), keeping the answer only if its
# smartConfigVer is the same string. Without it sdx never fetches. The MD5 of SMART_CONFIG as compact
# sorted JSON (test_lg_smartconfig.py checks it), so a changed SMART_CONFIG is fetched again.
SMART_CONFIG_VER = "b71aead4203423b05c11de895ad4188b"

ROUTES = (
    # --- WT1H, SDP v5.1 (sdx's own parsers, docs/research/appdrm-sdp.md "Endpoints") ---
    # SDX_DeviceAuth: 200, X-Server-Time and Set-Cookie read; SDX_GetDeviceAuthJson the three keys.
    # DELETE too: sdx authenticates again after the terms are agreed.
    {
        "name": "v5.1 authentication",
        "path": r"^/rest/sdp/v5\.1/authentication$",
        "methods": ("GET", "POST", "DELETE"),
        "headers": (("Set-Cookie", "JSESSIONID=emulator; Path=/; HttpOnly"),),
        "body": {
            "authentication": {
                "deviceSecret": "emulator-device-secret",
                "sessionID": "emulator-session",
                "deviceUniqueID": "emulator-device",
            }
        },
    },
    # SDX_GetNotificationJson: noticeList's popupNotice and serviceNotice, each a time and a list
    {
        "name": "v5.1 notice",
        "path": r"^/rest/sdp/v5\.1/notice$",
        "body": {
            "noticeList": {
                "popupNotice": {"time": "0", "notice": []},
                "serviceNotice": {"time": "0", "notice": []},
            }
        },
    },
    # SDX_GetDevProvisioningJson: deviceFeatureResult.fck, an integer, becomes X-Device-FCK
    {
        "name": "v5.1 hardwarefeature",
        "path": r"^/rest/appstore/v5\.1/device/hardwarefeature$",
        "body": {"deviceFeatureResult": {"fck": 0}},
    },
    # appinstalld AppUpdater::onReadyAppUpdate: appUpdateList an object, appUpdateCheck an array
    {
        "name": "v5.1 app update",
        "path": r"^/rest/appstore/v5\.1/app/update$",
        "body": {"appUpdateList": {"appUpdateCheck": []}},
    },
    # SDX_Get{Notification,Country,Terms}JsonFromService pick noticeList, country and account
    # (termsList) from it; uploadd reads loggingStatus. Country without ricCode, as v5.1 has it.
    {
        "name": "v5.1 services",
        "path": r"^/rest/sdp/v5\.1/services$",
        "body": {
            "services": {
                "noticeList": {
                    "popupNotice": {"time": "0", "notice": []},
                    "serviceNotice": {"time": "0", "notice": []},
                },
                "country": {"code": "${country}", "threecode": "${country3}"},
                "account": {"termsList": []},
                "loggingStatus": LOGGING_STATUS,
            }
        },
    },
    {
        "name": "v5.1 loggingstatus",
        "path": r"^/rest/sdp/v5\.1/loggingstatus$",
        "body": {"loggingStatus": LOGGING_STATUS},
    },
    # v5.1's country detection is not answered: sdx's change-country path asks the TV to reboot,
    # and the TV keeps the country it was set up with.
    # --- v7.0 to v14.0 (lgtvsdp.com), 6.5.0 and 9.0.0 (nextlgsdp.com), 11.0.0 (wiselg) ---
    # W19P to W22O: one POST does authentication, provisioning and services
    # (ReqInitServicesHandler, a 200 needed); 9.0.0 reads blockStolenTV at the root
    {
        "name": "initservices",
        "path": SDP + r"initservices$",
        "headers": COOKIES,
        "body": {
            "blockStolenTV": "N",
            "initServices": {
                "authentication": AUTHENTICATION,
                "activationDate": {"updatedActivationDate": "N", "updatedMessage": "0"},
                "deviceFeatureResult": {"fck": 0, "rcmdCategoryCount": 0},
                "services": SERVICES,
                "smartConfigVer": SMART_CONFIG_VER,
            },
        },
    },
    # 6.5.0 on: AuthState::refreshToken (POST, body refreshToken=...): a 200 whose root has
    # accessToken (getRefreshTokenData reads no wrapper; without it "Parsing error" and sdx waits
    # 600 s in ERROR_BY_SERVER) and accessTokenDuration
    {
        "name": "authentication refresh",
        "path": SDP + r"authentication/refresh$",
        "methods": ("POST",),
        "body": {
            "accessToken": AUTHENTICATION["accessToken"],
            "accessTokenDuration": TOKEN_DURATION_MS,
        },
    },
    # AuthState::createToken (POST), a 200 with x-server-time; W22O deletes its session with
    # DELETE before authenticating again after the terms change
    {
        "name": "authentication",
        "path": SDP + r"authentication$",
        "methods": ("GET", "POST", "DELETE"),
        "headers": COOKIES,
        "body": {"authentication": AUTHENTICATION},
    },
    {"name": "services", "path": SDP + r"services$", "body": {"services": SERVICES}},
    {
        "name": "loggingstatus",
        "path": SDP + r"loggingstatus$",
        "body": {"loggingStatus": LOGGING_STATUS},
    },
    {"name": "notice", "path": SDP + r"notice(/target)?$", "body": {"noticeList": NOTICE_LIST}},
    # the terms: none listed, nothing to download; an agreement report and a withdrawal accepted
    {"name": "eula", "path": SDP + r"eula$", "methods": ("GET",), "body": {"eulaList": EULA_LIST}},
    {"name": "eula agreement", "path": SDP + r"eula$", "methods": ("POST",), "body": {}},
    {
        "name": "eulamapping",
        "path": SDP + r"eulamapping$",
        "body": {"eulaMappingList": EULA_MAPPING_LIST},
    },
    {
        "name": "terms withdrawal",
        "path": SDP + r"deviceinfo$",
        "methods": ("GET", "POST", "DELETE"),
        "body": {},
    },
    # ReqSetTimeHandler reads only X-Server-Time from it
    {"name": "server time", "path": SDP + r"serverstatus/status$", "methods": ("GET",), "body": {}},
    {
        "name": "app update",
        "path": SDP + r"app/update$",
        "body": {"appUpdateList": {"appUpdateCheck": []}},
    },
    # app/appResource (POST, app_info=<service id>): iconnectivity (xpa_sdx_getSdpFileInfo, the
    # keyList file), screenmanager (its option file) and broadcast-conf-downloader parse
    # appUpdateList.appCount and its appUpdateCheck array (version, fileURL each); none offered is
    # an appCount of 0, each client stops there. The reply must be JSON ending in "}":
    # iconnectivity trims it back to its last "}" and writes before its buffer without one.
    {
        "name": "app resource",
        "path": SDP + r"app/appResource$",
        "body": {"appUpdateList": {"appCount": 0, "appUpdateCheck": []}},
    },
    # app/resources/packagelist?app_id=aiservice (GET): AIService::checkUpdate needs packageList
    # (name, version, id per entry) and reads listId when present; no packages
    {
        "name": "package list",
        "path": SDP + r"app/resources/packagelist$",
        "body": {"packageList": []},
    },
    # ACR's configuration refused: no ACR or overlay ads start (ReqACRHandler: "Invalid server
    # response")
    {"name": "acrconfig refused", "path": SDP + r"acrconfig$", "status": 404, "body": {}},
    # Country detection (sdx's sdp_detect_country, GET): LG's answer is {"country": {code,
    # threecode, ricCode}}, the ric becoming the host label of LG's "ric" hosts. W22O's sdx asks it
    # when it has no ric yet, as for the smartConfig fetch right after initservices on a fresh TV;
    # unanswered, that fetch goes to "https://.wiseconfig..." and is not retried. The TV's own
    # country, so nothing changes country.
    {
        "name": "country",
        "path": r"^/(rest/sdp/v(?!5\.1/)[0-9.]+|[a-z-]+/[0-9]+\.[0-9]+\.[0-9]+)/country$",
        "methods": ("GET",),
        "body": {"country": COUNTRY},
    },
    # --- LG's other hosts (the "lg" class) ---
    # sdx's smartConfig (<ric>.wiseconfig.lgtvcommon.com/smartConfig/getConfig,
    # service.lgtvcommon.com): SMART_CONFIG. W22O's sdx sends its SDP headers there, Host the SDP
    # server's (US.lgtvsdp.com) whatever the name it connected to, so the SDP class too.
    {
        "name": "smartConfig",
        "path": r"/getConfig$",
        "classes": ("lg", "sdp"),
        "body": {"smartConfigVer": SMART_CONFIG_VER, "smartConfig": SMART_CONFIG},
    },
)
