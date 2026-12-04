#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""http-status.py URL [SECONDS]: the HTTP status URL answers the VM host with, its redirects not
followed (as `curl -s -o /dev/null -w '%{http_code}'`, which not every VM host has: the ROCK Pis'
base does not); "000 <why>" when there is no answer within SECONDS (default 10). The --tv network
step's view of the firmware's online check from the host (tests/regress/lib/tvsuite.py HOST_PROBE)."""

import sys
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main(argv):
    url, wait = argv[0], float(argv[1]) if len(argv) > 1 else 10.0
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(url, timeout=wait) as r:
            print(r.status)
    except urllib.error.HTTPError as e:
        print(e.code)
    except Exception as e:  # noqa: BLE001 - any failure is "no answer"
        print(f"000 {type(e).__name__}: {e}"[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
