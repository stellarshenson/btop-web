"""ACC-VIEW-176-PROC-POPUP in a real browser: a click on a process row opens a
popup with that pid, its plots and its whole command line; Escape, a click
outside and the close control each close it; focus moves in and falls to the body.
ACC-VIEW-199-POPUP-DIM: the config scrim shows with the popup and goes with it.
ACC-VIEW-201-ROW-FOCUS: no row takes the focus, so no row draws an outline.
ACC-VIEW-211-ROW-KEYS: Tab goes from the last header past the list body, and no key opens a row.
DEF-GRAPH-128-PLOT-JUMP: under a delayed fetch a plot's curve only moves left.
DEF-GRAPH-125-TAIL-GAP: it reaches the plot's right edge in every frame.

python3 -I proc_popup.py URL [OUT.png]

`make test-client` runs it through the ignored e2e test, against the recorded
tree tests/fixtures/proc-gpu. Needs Playwright with its bundled chromium.

DEF-GRAPH-129-PROC-PLOT: the first body's curve covers the time the server has run.
DEF-GRAPH-130-PLOT-STEPS: a delayed and a held body stop no curve.
ACC-VIEW-202-PLOT-LABELS: each plot names itself and has a value scale on its grid.
ACC-VIEW-204-PROC-ENDED: a 404 says Process Ended, a failed request keeps the chip, a 200 clears both.
ACC-VIEW-209-POPUP-STALE: a stale page's popup reads Stale in the same plain text, CLOSE stays, Process Ended wins and a 404 never reads as ended.
"""

import itertools
import re
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1]
GPU_PID, PLAIN_PID = "500", "501"

# The focused element's id, or its tag.
FOCUS = "() => document.activeElement.id || document.activeElement.tagName"
# DEF-VIEW-162-POPUP-FIT: the popup's fitted rectangle against main.page's
# content box, its body's scroll, the page's scroll, every fact and plot
# inside the body's client rectangle, and the command line fully visible.
FIT = """() => {
  const detail = document.getElementById('proc-detail');
  const body = document.getElementById('proc-detail-body');
  const page = document.querySelector('main.page');
  const style = getComputedStyle(page);
  const corner = page.getBoundingClientRect();
  const view = {
    left: corner.left + parseFloat(style.paddingLeft),
    top: corner.top + parseFloat(style.paddingTop),
    right: corner.right - parseFloat(style.paddingRight),
    bottom: corner.bottom - parseFloat(style.paddingBottom),
  };
  const box = detail.getBoundingClientRect();
  const bodyBox = body.getBoundingClientRect();
  const visible = (r) =>
    r.left >= bodyBox.left - 1 && r.right <= bodyBox.left + body.clientWidth + 1 &&
    r.top >= bodyBox.top - 1 && r.bottom <= bodyBox.top + body.clientHeight + 1;
  const escaped = [...document.querySelectorAll('.pd-fact, .pd-plot')]
    .filter((el) => !visible(el.getBoundingClientRect()))
    .map((el) => el.className);
  const plots = [...document.querySelectorAll('.pd-plot .net-plot')].map((el) => {
    const r = el.getBoundingClientRect();
    return [r.width, r.height];
  });
  const labels = [...document.querySelectorAll('.pd-plot .plot-scale > span')].flatMap((el) => {
    const style = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (style.display === 'none' || style.visibility === 'hidden' || r.width === 0 || r.height === 0) return [];
    return [{ name: el.closest('.pd-plot').querySelector('.pd-label').textContent, text: el.textContent, box: r }];
  });
  const overlaps = [];
  for (let i = 0; i < labels.length; i += 1) {
    for (let j = i + 1; j < labels.length; j += 1) {
      const a = labels[i].box, b = labels[j].box;
      if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) {
        overlaps.push(`${labels[i].name} ${labels[i].text} / ${labels[j].name} ${labels[j].text}`);
      }
    }
  }
  return {
    page: { left: view.left, top: view.top, width: view.right - view.left, height: view.bottom - view.top },
    popup: { left: box.left, top: box.top, width: box.width, height: box.height },
    bodyClient: body.clientHeight,
    bodyScroll: body.scrollHeight,
    bodyClientWidth: body.clientWidth,
    bodyScrollWidth: body.scrollWidth,
    pageScroll: document.documentElement.scrollHeight,
    viewport: innerHeight,
    escaped,
    cmd: visible(document.querySelector('.pd-cmd').getBoundingClientRect()),
    plots,
    overlaps,
  };
}"""
# Hold the slow pass's body fetch, so an injected command stays on screen.
HOLD_FETCH = """() => {
  const original = window.fetch.bind(window);
  window.fetch = (url, options) => String(url).startsWith('proc/') ? new Promise(() => {}) : original(url, options);
  window.releaseFetch = () => { window.fetch = original; };
}"""
RESUME_FETCH = "() => { window.releaseFetch && window.releaseFetch(); }"
SET_COMMAND = "(text) => { document.querySelector('.pd-cmd').textContent = text; }"
# The command's computed font size and the size of a hidden probe carrying
# the given design token.
CMD_SIZE = """(token) => {
  const cmd = document.querySelector('.pd-cmd');
  const probe = document.createElement('span');
  probe.style.cssText = `position:absolute;visibility:hidden;font-size:var(${token})`;
  document.body.appendChild(probe);
  const expected = parseFloat(getComputedStyle(probe).fontSize);
  probe.remove();
  return { cmd: parseFloat(getComputedStyle(cmd).fontSize), expected };
}"""
CLONE_PLOTS = """(count) => {
  const plots = document.querySelector('.pd-plots');
  while (plots.children.length < count) plots.appendChild(plots.lastElementChild.cloneNode(true));
}"""
TRIM_PLOTS = """(count) => {
  const plots = document.querySelector('.pd-plots');
  while (plots.children.length > count) plots.lastElementChild.remove();
}"""
# Per popup plot over the given ms: the frames, the largest move right between
# two frames and the travel left, all from the left end of the curve, and the
# most the curve's right end falls short of its plot's right edge.
LEFT_ENDS = """(ms) => new Promise((done) => {
  const plots = {};
  const end = performance.now() + ms;
  const step = () => {
    document.querySelectorAll('[data-chart^="proc-detail"]').forEach((plot, at) => {
      const line = plot.querySelector('.line');
      if (!line) return;
      const box = line.getBoundingClientRect();
      const left = box.left;
      const seen = plots[at] || (plots[at] = { name: plot.dataset.chart, frames: 0, right: 0, first: left, last: left, short: -Infinity });
      seen.frames += 1;
      seen.short = Math.max(seen.short, plot.getBoundingClientRect().right - box.right);
      seen.right = Math.max(seen.right, left - seen.last);
      seen.last = left;
    });
    if (performance.now() < end) requestAnimationFrame(step);
    else done(Object.values(plots));
  };
  requestAnimationFrame(step);
})"""
# Per popup plot over the given ms: the longest run of frames with no movement of
# the curve's left end, the largest move right and the travel left.
STOPS = """(ms) => new Promise((done) => {
  const plots = {};
  const end = performance.now() + ms;
  const step = () => {
    document.querySelectorAll('[data-chart^="proc-detail"] .line').forEach((line, at) => {
      const left = line.getBoundingClientRect().left;
      const seen = plots[at] || (plots[at] = { run: 0, still: 0, right: 0, first: left, last: left });
      seen.run = Math.abs(left - seen.last) < 0.005 ? seen.run + 1 : 0;
      seen.still = Math.max(seen.still, seen.run);
      seen.right = Math.max(seen.right, left - seen.last);
      seen.last = left;
    });
    if (performance.now() < end) requestAnimationFrame(step);
    else done(Object.values(plots));
  };
  requestAnimationFrame(step);
})"""
# Each plot's name, the name's size and colour, a panel heading's colour, its scale
# labels, and each label's distance in px from the place on the plot it stands for.
PLOTS = """() => [...document.querySelectorAll('.pd-plot')].map((plot) => {
  const name = plot.querySelector('.pd-label');
  const box = plot.querySelector('.net-plot').getBoundingClientRect();
  const span = (cls) => plot.querySelector('.plot-scale > .' + cls);
  const middle = span('scale-mid').getBoundingClientRect();
  return {
    name: name.textContent,
    size: parseFloat(getComputedStyle(name).fontSize),
    color: getComputedStyle(name).color,
    h2: getComputedStyle(document.querySelector('.panel .ph h2')).color,
    labels: ['scale-total', 'scale-mid', 'scale-zero'].map((cls) => span(cls).textContent),
    top: span('scale-total').getBoundingClientRect().top - box.top,
    middle: (middle.top + middle.bottom) / 2 - (box.top + box.bottom) / 2,
    zero: span('scale-zero').getBoundingClientRect().bottom - box.bottom,
  };
})"""
# The CPU curve's span in slots of one per second.
CURVE_SLOTS = """() => {
  const plot = document.querySelector('[data-chart="proc-detail-cpu"]');
  const box = plot.getBoundingClientRect();
  const window_s = Number(document.getElementById('update-interval').getAttribute('data-window-ms')) / 1000;
  return (box.right - plot.querySelector('.line').getBoundingClientRect().left) / (box.width / window_s);
}"""
# The popup's title bar words, the chip, the state fact and the words' style.
TITLE_BAR = """() => {
  const words = document.getElementById('proc-detail-ended');
  const fact = document.querySelector('[data-fact="state"]');
  return {
    words: words.hidden ? null : words.innerText,
    chip: !document.getElementById('proc-detail-state').hidden,
    state: fact && fact.textContent,
    transform: getComputedStyle(words).textTransform,
    wordsColor: getComputedStyle(words).color,
    titleColor: getComputedStyle(document.getElementById('proc-detail-title')).color,
    isChip: words.classList.contains('chip'),
  };
}"""
# The Stale word, and whether Process Ended or the chip shows beside it.
STALE_WORD = """() => {
  const word = document.getElementById('proc-detail-stale');
  const chip = document.getElementById('proc-detail-state');
  return {
    text: word.hidden ? null : word.innerText,
    ended: !document.getElementById('proc-detail-ended').hidden,
    chip: getComputedStyle(chip).display !== 'none',
    cls: word.className,
    transform: getComputedStyle(word).textTransform,
  };
}"""


def long_argument_command():
    """2897 characters of space-separated 63-character arguments."""
    tokens = ["/usr/bin/python3"] + ["--argument-" + "x" * 52] * 46
    text = " ".join(tokens)[:2897]
    assert len(text) == 2897
    return text


def multiline_command():
    """A 2897-byte, 28-newline host-shaped bash -c command: a 1366-character
    option-padded header line, nine long shell lines and 19 short control
    lines with newlines and repeated spaces."""
    options = " ".join(f"--option-{index:02d}=value{index:02d}" for index in range(1, 66))
    header = f"bash -c 'set -euo pipefail;  exec /usr/local/bin/render {options} --out=/tmp"
    long_lines = []
    for index, length in enumerate((150, 151, 152, 155, 158, 160, 163, 165, 168), 1):
        head = f"    printf \"%s  %s\\n\" \"cmd-{index:02d}\"  \""
        tail = "\"  >> /tmp/render.log"
        body = "/data/scenes/long-path-segment" * 8
        long_lines.append(head + body[: length - len(head) - len(tail)] + tail)
    short_lines = [
        ";;", "*)", "esac", "done", "fi", "then", "else", "do",
        "  )", "  ;;", "  fi", "  done", "  esac", "  else", "  then",
        "  do", "  :", "  true", "  exit 0'",
    ]
    text = header + "\n" + "\n".join(long_lines + short_lines)
    assert len(header) == 1366 and len(short_lines) == 19
    assert all(len(line) == length for line, length in zip(long_lines, (150, 151, 152, 155, 158, 160, 163, 165, 168)))
    assert len(text) == 2897 and len(text.encode()) == 2897
    assert text.count("\n") == 28 and "  " in text
    return text


def long_path_command():
    """A 2897-char, 28-newline long-path command in the fixture's --scene
    form: 12 lines of `  render --scene=<205-char path>` (222 chars) plus 17
    short shell lines."""
    path = "/data/scenes/" + "long-path-segment/" * 9 + "long-path-seg1/tail-marker.usd"
    assert len(path) == 205
    long_lines = ["  render --scene=" + path] * 12
    short_lines = [
        "  set -euo pipefail",
        "  for f in \"$@\"; do",
        "    test -f \"$f\"",
        "    || exit 1",
        "    render --scene=$f",
        "    printf done",
        "  done",
        "  if [ $? -ne 0 ];",
        "    exit 1",
        "  fi",
        "  exit 0",
        "  # scene ok",
        "  :",
        "  true",
        "  echo ready",
        "  set +e",
        "  echo finished",
    ]
    text = "\n".join(long_lines + short_lines)
    assert all(len(line) == 222 for line in long_lines) and len(short_lines) == 17
    assert len(text) == 2897 and len(text.encode()) == 2897
    assert text.count("\n") == 28
    return text


COMMAND_SHAPES = {
    "long-argument": long_argument_command(),
    "multiline": multiline_command(),
    "long-path": long_path_command(),
    "single-token": "x" * 5000,
}


def row(page, pid):
    return page.locator("#proc-body tr", has=page.locator(f'td:first-child:has(span:text-is("{pid}"))'))


def open_popup(page, pid):
    row(page, pid).locator("td").nth(1).click()
    page.wait_for_selector("#proc-detail:not([hidden]) .pd-live")


def assert_no_stop(plots):
    assert plots, "no curve to measure"
    for plot in plots:
        assert plot["right"] <= 0.1, f"a curve moved right: {plot}"
        assert plot["still"] <= 3, f"a curve stopped: {plot}"
        assert plot["first"] - plot["last"] >= 1, f"a curve did not scroll: {plot}"


# The browser moves the focus off a hidden control at its next frame.
def focus_on_body(page):
    page.wait_for_function("document.activeElement === document.body", timeout=2000)


def scrim_shown(page):
    return page.locator("#config-scrim").is_visible()


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.add_init_script("document.addEventListener('htmx:sseOpen', (event) => { window.stream = event.detail.source; })")
        page.goto(URL, wait_until="load")
        page.wait_for_selector(f'#proc-body td:first-child:has(span:text-is("{GPU_PID}"))', timeout=20000)

        # DEF-GRAPH-129-PROC-PLOT: the server has sampled since the page woke it,
        # and the first body draws that time at once.
        running = 12
        page.wait_for_timeout(running * 1000)
        open_popup(page, GPU_PID)
        slots = page.evaluate(CURVE_SLOTS)
        assert slots >= running - 3, f"the first body covers {slots} slots of the {running} s the server has run"
        page.keyboard.press("Escape")

        open_popup(page, GPU_PID)
        title = page.inner_text("#proc-detail-title")
        assert GPU_PID in title, f"title {title!r} lacks the pid"
        assert page.evaluate(FOCUS) == "proc-detail-close", "focus did not move into the popup"
        assert scrim_shown(page), "the popup did not dim the dashboard"
        assert page.evaluate("document.elementFromPoint(720, 12).id") == "config-scrim", "the top bar is not dimmed"
        # The first body draws each plot's curve.
        for chart in ("cpu", "mem", "gpu"):
            page.wait_for_selector(f'[data-chart="proc-detail-{chart}"] path.line', state="attached", timeout=10000)
        # DEF-VIEW-162-POPUP-FIT: the popup fills the page's content width and
        # the dashboard height below the top bar, and every fact, plot and the
        # command line fit inside its body without scrolling, with landscape plots.
        def assert_fit_and_landscape():
            fit = page.evaluate(FIT)
            assert abs(fit["popup"]["left"] - fit["page"]["left"]) <= 1 and abs(fit["popup"]["top"] - fit["page"]["top"]) <= 1, f"the popup does not start at the page's content box: {fit}"
            assert abs(fit["popup"]["width"] - fit["page"]["width"]) <= 1, f"the popup does not fill the page's width: {fit}"
            assert abs(fit["popup"]["height"] - fit["page"]["height"]) <= 1, f"the popup does not fill the dashboard height: {fit}"
            assert fit["bodyScroll"] <= fit["bodyClient"] + 1, f"the popup body scrolls: {fit}"
            assert fit["bodyScrollWidth"] <= fit["bodyClientWidth"] + 1, f"the popup body scrolls sideways: {fit}"
            assert fit["pageScroll"] <= fit["viewport"] + 1, f"the page scrolls: {fit}"
            assert not fit["escaped"], f"a fact or plot leaves the popup body: {fit['escaped']}"
            assert fit["cmd"], f"the command line is not fully visible: {fit}"
            boxes = fit["plots"]
            assert boxes and all(w > h for w, h in boxes), f"a popup plot is not landscape: {boxes}"
            assert all(h >= 24 for _, h in boxes), f"a popup plot is shorter than 24px: {boxes}"
            assert not fit["overlaps"], f"popup scale labels overlap: {fit['overlaps']}"

        assert_fit_and_landscape()
        page.set_viewport_size({"width": 857, "height": 713})
        page.evaluate("() => new Promise(requestAnimationFrame)")
        assert_fit_and_landscape()
        page.set_viewport_size({"width": 1440, "height": 900})
        command = page.inner_text(".pd-cmd")
        assert "tail-marker.usd" in command and len(command) > 1000, "the command line is clipped"
        assert "<b>night</b>" in command, "the command line is not escaped text"
        box = page.locator(".pd-cmd").bounding_box()
        assert box["width"] > 0 and box["height"] > 0
        if len(sys.argv) > 2:
            page.screenshot(path=sys.argv[2])
        # DEF-VIEW-122-POPUP-COPY: the copy icon returns to rest as the top bar's does.
        page.click(".pd-copy")
        page.wait_for_selector(".pd-copy.copied", timeout=2000)
        page.wait_for_selector(".pd-copy:not(.copied)", timeout=2000)

        # DEF-VIEW-162-POPUP-FIT: the command shapes fit and render verbatim at
        # the named no-scroll viewports 857x713 and 1440x900, the fixture fits
        # at 390x844, and the multiline command's copy keeps its newlines.
        fixture = page.evaluate("document.querySelector('.pd-cmd').textContent")
        cases = (
            (857, 713, ("long-argument", "multiline", "long-path", "single-token")),
            (1440, 900, ("long-argument", "multiline", "long-path", "single-token")),
            (1024, 900, ("long-argument", "multiline", "long-path", "single-token")),
            (1440, 760, ("long-argument", "multiline", "long-path", "single-token")),
            (390, 844, ("fixture",)),
        )
        command_sizes = {
            (857, 713): "--fs-9",
            (1024, 900): "--fs-9",
            (1440, 760): "--fs-9",
            (1440, 900): "--fs-11",
        }

        def set_command(text):
            page.evaluate(SET_COMMAND, text)
            page.evaluate("() => new Promise(requestAnimationFrame)")

        def assert_copy_matches(text):
            assert page.evaluate("document.querySelector('.pd-cmd').textContent") == text, "the command changed before copying"
            page.click(".pd-copy")
            page.wait_for_selector(".pd-copy.copied", timeout=2000)
            copied = page.evaluate("navigator.clipboard.readText()")
            assert copied == text, f"the copied command differs: {len(copied)} vs {len(text)} chars"
            page.wait_for_selector(".pd-copy:not(.copied)", timeout=2000)

        def check_command_cases(copy_multiline):
            for width, height, shapes in cases:
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("() => new Promise(requestAnimationFrame)")
                if (width, height) in command_sizes:
                    token = command_sizes[(width, height)]
                    sizes = page.evaluate(CMD_SIZE, token)
                    assert abs(sizes["cmd"] - sizes["expected"]) < 0.05, f"at {width}x{height} the command is {sizes['cmd']}px, not var({token}) {sizes['expected']}px"
                for shape in shapes:
                    text = fixture if shape == "fixture" else COMMAND_SHAPES[shape]
                    set_command(text)
                    assert page.evaluate("document.querySelector('.pd-cmd').innerText") == text, f"the rendered {shape} command differs"
                    assert_fit_and_landscape()
                    if copy_multiline and shape == "multiline" and width in (857, 1440):
                        assert_copy_matches(text)

        page.evaluate(HOLD_FETCH)
        check_command_cases(True)
        # Five plots use two columns: each chart stays at least 24px tall with
        # clear scale labels at 857x713, 1440x900 and 390x844.
        page.evaluate(CLONE_PLOTS, 5)
        check_command_cases(False)
        page.evaluate(TRIM_PLOTS, 3)
        page.set_viewport_size({"width": 1440, "height": 900})
        set_command(fixture)
        page.evaluate(RESUME_FETCH)

        page.keyboard.press("Escape")
        assert page.locator("#proc-detail").is_hidden(), "Escape did not close it"
        assert not scrim_shown(page), "Escape left the scrim"
        focus_on_body(page)
        # ACC-VIEW-201-ROW-FOCUS: a row refuses the focus and draws no outline.
        assert not row(page, GPU_PID).evaluate("(el) => { el.focus(); return document.activeElement === el; }"), "a row takes the focus"
        outline = row(page, GPU_PID).evaluate("(el) => getComputedStyle(el).outlineStyle")
        assert outline == "none", f"a row draws an outline: {outline}"
        # ACC-VIEW-211-ROW-KEYS: Tab passes the list body, and no key opens a row.
        page.locator("#proc-table-wrap th:not(.col-off) > button").last.focus()
        page.keyboard.press("Tab")
        assert page.evaluate("!document.activeElement.closest('#proc-body')"), "Tab stopped in the list body"
        page.evaluate("document.activeElement.blur()")
        for key in ("Enter", " ", "ArrowDown"):
            page.keyboard.press(key)
            assert page.locator("#proc-detail").is_hidden(), f"{key!r} opened a popup"
        # A clicked triangle takes no focus. This tree has no parent row, so the test adds a triangle.
        row(page, PLAIN_PID).locator("td").nth(1).evaluate("(td) => { const b = document.createElement('button'); b.className = 'twisty'; b.tabIndex = -1; td.appendChild(b); }")
        row(page, PLAIN_PID).locator(".twisty").click()
        assert not page.evaluate("document.activeElement.classList.contains('twisty')"), "a clicked triangle took the focus"
        row(page, PLAIN_PID).locator(".twisty").evaluate("(b) => b.remove()")

        open_popup(page, GPU_PID)
        page.click("#proc-detail-close")
        assert page.locator("#proc-detail").is_hidden(), "the close control did not close it"
        assert not scrim_shown(page), "the close control left the scrim"
        focus_on_body(page)

        open_popup(page, GPU_PID)
        page.mouse.click(720, 12)
        assert page.locator("#proc-detail").is_hidden(), "a click outside did not close it"
        assert not scrim_shown(page), "a click outside left the scrim"
        focus_on_body(page)

        # The popup covers the table, so a click inside it, where another row
        # would be, keeps it open.
        open_popup(page, GPU_PID)
        cell = row(page, PLAIN_PID).locator("td").last.bounding_box()
        page.mouse.click(cell["x"] + cell["width"] / 2, cell["y"] + cell["height"] / 2)
        assert page.locator("#proc-detail").is_visible(), "a click inside the popup closed it"
        page.keyboard.press("Escape")

        # CONFIG reached with the popup open closes the popup; the popover keeps the scrim.
        open_popup(page, GPU_PID)
        page.focus(".config-toggle")
        page.keyboard.press("Enter")
        assert page.locator("#proc-detail").is_hidden() and page.locator("#config").is_visible()
        assert scrim_shown(page), "closing the popup removed the popover's scrim"
        page.keyboard.press("Escape")
        assert not scrim_shown(page), "closing the popover left the scrim"

        # ACC-VIEW-202-PLOT-LABELS: the names, and the value labels on the grid.
        open_popup(page, GPU_PID)
        plots = page.evaluate(PLOTS)
        names = [plot["name"] for plot in plots]
        assert names == ["CPU", "Memory", "GPU 0"], names
        for plot in plots:
            assert plot["size"] >= 11, f"a small name: {plot}"
            assert plot["color"] == plot["h2"], f"a dim name: {plot}"
            assert all(plot["labels"]), f"a missing label: {plot}"
            assert abs(plot["middle"]) <= 1, f"the middle label is off its grid line: {plot}"
            assert abs(plot["top"]) <= 1 and abs(plot["zero"]) <= 1, f"a corner label is off the box: {plot}"
        assert plots[0]["labels"][1:] == ["0.5%", "0%"], plots[0]
        assert plots[1]["labels"][2] == "0 B", plots[1]
        assert plots[2]["labels"] == ["100%", "50%", "0%"], plots[2]
        page.keyboard.press("Escape")

        # A process with no GPU node has no GPU plot.
        open_popup(page, PLAIN_PID)
        assert PLAIN_PID in page.inner_text("#proc-detail-title")
        assert page.locator('[data-chart="proc-detail-gpu"]').count() == 0, "a GPU plot without a GPU"
        assert page.evaluate("document.documentElement.scrollHeight <= innerHeight"), "the page scrolls"
        page.keyboard.press("Escape")

        # A process whose command line is unavailable keeps its label and loses
        # the copy chip, so the popup cannot copy the word unavailable.
        def without_command(route):
            response = route.fetch()
            body = response.text()
            head = '<div class="pd-command-head">'
            start = body.index(head) + len(head)
            end = body.index("</div>", start)
            body = body[:start] + '<span class="pd-label">command</span>' + body[end:]
            code = '<code class="pd-cmd">'
            start = body.index(code) + len(code)
            end = body.index("</code>", start)
            body = body[:start] + "unavailable" + body[end:]
            route.fulfill(status=response.status, content_type="text/html", body=body)

        page.route(re.compile(r"/proc/501"), without_command)
        open_popup(page, PLAIN_PID)
        assert page.inner_text(".pd-cmd") == "unavailable", "the command is not unavailable"
        assert page.locator(".pd-command .pd-label").inner_text() == "command", "the command label is missing"
        assert page.locator(".pd-copy").count() == 0, "an unavailable command offers the copy chip"
        page.keyboard.press("Escape")
        page.unroute(re.compile(r"/proc/501"))

        delays = itertools.cycle((100, 500, 300))

        def delayed(route):
            page.wait_for_timeout(next(delays))
            route.continue_()

        page.route(re.compile(r"/proc/\d+"), delayed)
        open_popup(page, GPU_PID)
        for chart in ("cpu", "mem", "gpu"):
            page.wait_for_selector(f'[data-chart="proc-detail-{chart}"] path.line', state="attached", timeout=10000)
        plots = page.evaluate(LEFT_ENDS, 5500)
        assert {plot["name"] for plot in plots} == {"proc-detail-cpu", "proc-detail-mem", "proc-detail-gpu"}, plots
        for plot in plots:
            assert plot["frames"] >= 30, f"too few frames: {plot}"
            assert plot["right"] <= 0.1, f"a curve moved right: {plot}"
            assert plot["first"] - plot["last"] >= 1, f"a curve did not scroll: {plot}"
            assert plot["short"] <= 0, f"a curve stops short of its plot's edge: {plot}"
        page.keyboard.press("Escape")
        # The last delayed fetch ends before the page closes.
        page.wait_for_timeout(600)

        # DEF-GRAPH-130-PLOT-STEPS: no curve stops over a delayed body, nor over one held for 4 s.
        open_popup(page, GPU_PID)
        assert_no_stop(page.evaluate(STOPS, 5500))
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        page.unroute(re.compile(r"/proc/\d+"))
        open_popup(page, GPU_PID)
        held = []
        page.route(re.compile(r"/proc/\d+"), lambda route: held.append(route))
        assert_no_stop(page.evaluate(STOPS, 4000))
        assert held, "no body was held"
        for route in held:
            route.continue_()
        page.unroute(re.compile(r"/proc/\d+"))
        page.keyboard.press("Escape")

        # ACC-VIEW-204-PROC-ENDED: a 404 on the next slow pass, on an open popup.
        any_body = re.compile(r"/proc/\d+")
        open_popup(page, GPU_PID)
        for chart in ("cpu", "mem", "gpu"):
            page.wait_for_selector(f'[data-chart="proc-detail-{chart}"] path.line', state="attached", timeout=10000)
        running = page.evaluate(TITLE_BAR)
        assert running["words"] is None and not running["chip"], running
        page.route(any_body, lambda route: route.fulfill(status=404, body="not found"))
        page.wait_for_selector("#proc-detail-ended:not([hidden])", timeout=5000)
        ended = page.evaluate(TITLE_BAR)
        assert ended["words"] == "Process Ended" and not ended["chip"], ended
        assert ended["state"] == "ended", ended
        assert ended["transform"] == "none" and not ended["isChip"], ended
        assert ended["wordsColor"] == ended["titleColor"], ended
        for plot in page.evaluate(STOPS, 2500):
            assert plot["right"] == 0 and plot["first"] == plot["last"], f"an ended process's plot moved: {plot}"
        # A failed request keeps the unavailable chip, with no response and with a 502.
        page.unroute(any_body)
        page.route(any_body, lambda route: route.abort())
        page.wait_for_selector("#proc-detail-state:not([hidden])", timeout=5000)
        failed = page.evaluate(TITLE_BAR)
        assert failed["words"] is None and failed["chip"], failed
        page.unroute(any_body)
        page.route(any_body, lambda route: route.fulfill(status=404, body="not found"))
        page.wait_for_selector("#proc-detail-ended:not([hidden])", timeout=5000)
        page.unroute(any_body)
        page.route(any_body, lambda route: route.fulfill(status=502, body="bad gateway"))
        page.wait_for_selector("#proc-detail-state:not([hidden])", timeout=5000)
        assert page.evaluate(TITLE_BAR)["words"] is None
        # A later 200 clears the words and shows the body, as after a server restart.
        page.unroute(any_body)
        page.route(any_body, lambda route: route.fulfill(status=404, body="not found"))
        page.wait_for_selector("#proc-detail-ended:not([hidden])", timeout=5000)
        page.unroute(any_body)
        page.wait_for_selector("#proc-detail-ended", state="hidden", timeout=5000)
        back = page.evaluate(TITLE_BAR)
        assert back["words"] is None and not back["chip"] and back["state"] != "ended", back
        page.keyboard.press("Escape")
        # A popup whose first body is a 404 shows the words and its unavailable text.
        page.route(any_body, lambda route: route.fulfill(status=404, body="not found"))
        row(page, GPU_PID).locator("td").nth(1).click()
        page.wait_for_selector("#proc-detail-ended:not([hidden])", timeout=5000)
        assert page.inner_text("#proc-detail-body .unavailable") == "Process details unavailable"
        assert page.evaluate(TITLE_BAR)["words"] == "Process Ended"
        page.unroute(any_body)
        page.wait_for_selector("#proc-detail:not([hidden]) .pd-live", timeout=5000)
        assert page.evaluate(TITLE_BAR)["words"] is None

        # ACC-VIEW-209-POPUP-STALE: the stream goes away with an ended process's popup open, then with a running one's.
        close_at = page.locator("#proc-detail-close").bounding_box()
        page.route(any_body, lambda route: route.fulfill(status=404, body="not found"))
        page.wait_for_selector("#proc-detail-ended:not([hidden])", timeout=5000)
        page.evaluate("window.stream.close()")
        page.wait_for_function("document.querySelector('.live-word').textContent === 'stale'", timeout=5000)
        assert page.evaluate(TITLE_BAR)["words"] == "Process Ended", "Stale took Process Ended's place"
        assert page.locator("#proc-detail-stale").is_hidden()
        page.keyboard.press("Escape")
        # A row opened while stale, with a proxy's 404: Stale, and never Process Ended.
        row(page, GPU_PID).locator("td").nth(1).click()
        page.wait_for_selector("#proc-detail-body .unavailable", timeout=5000)
        stale = page.evaluate(STALE_WORD)
        assert stale["text"] == "Stale" and stale["ended"] is False and stale["chip"] is False, stale
        assert stale["cls"] == "pd-ended" and stale["transform"] == "none", stale
        assert page.locator("#proc-detail-close").bounding_box() == close_at, "CLOSE moved"
        page.keyboard.press("Escape")
        browser.close()
    print("ok")


main()
