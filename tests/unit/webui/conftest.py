# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The web pages' unit tests (host/web/beanjar_web/static): one headless Chromium on
--remote-debugging-pipe for the module (tests/lib/cdp.py), each test a tab of its own browser
context whose requests a FakeWeb answers (tests/lib/fakeweb.py). No server, no port. Skipped
without Chromium."""

import cdp
import fakeweb
import pytest


@pytest.fixture(scope="session")
def browser():
    if not cdp.chromium():
        pytest.skip("chromium is not installed")
    b = cdp.PipeBrowser()
    yield b
    b.close()


@pytest.fixture
def web():
    return fakeweb.FakeWeb()


@pytest.fixture
def open_page(browser, web):
    """open_page(path): a tab on fakeweb's origin at path, its requests answered by web."""
    pages = []

    def go(path, wait="document.readyState === 'complete'"):
        page = browser.page(web, fakeweb.SCRIPT)
        pages.append(page)
        page.navigate(fakeweb.ORIGIN + path)
        page.wait(wait)
        return page

    yield go
    for page in pages:
        page.close()
