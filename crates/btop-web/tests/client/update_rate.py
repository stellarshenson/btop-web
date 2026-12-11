"""ACC-CONF-239-RATE-REMEMBERED in a real browser: with --readonly
--allow-refresh-rate the update-rate row stores the chosen value in
localStorage; after the server restarts at its default, the next page load sets
the input from storage and POSTs it once, and the top bar follows.

python3 -I update_rate.py URL PROFILE set|restore

`make test-client` runs it through the ignored e2e test, against the recorded
tree. Needs Playwright with its bundled chromium; PROFILE is a user data
directory, so the two runs share one browser's storage.
"""

import sys

from playwright.sync_api import sync_playwright

URL, PROFILE, MODE = sys.argv[1], sys.argv[2], sys.argv[3]
KEY = "btop-web-update-ms"

with sync_playwright() as p:
    context = p.chromium.launch_persistent_context(PROFILE, headless=True)
    page = context.pages[0] if context.pages else context.new_page()
    page.goto(URL)
    page.wait_for_selector("form[data-rate-remember]", state="attached")
    if MODE == "set":
        page.click(".config-toggle")
        page.fill("#cfg-update_ms", "1000")
        page.dispatch_event("#cfg-update_ms", "change")
        page.wait_for_function(
            "key => localStorage.getItem(key) === '1000'", arg=KEY, timeout=15000
        )
        page.wait_for_function(
            "() => document.querySelector('#update-interval').textContent.trim() === '1000 ms'",
            timeout=15000,
        )
    else:
        # The restart forgot the in-memory rate; the page must send it again.
        page.wait_for_function(
            "() => document.querySelector('#update-interval').textContent.trim() === '1000 ms'",
            timeout=15000,
        )
        assert page.evaluate("key => localStorage.getItem(key)", KEY) == "1000"
    context.close()
