"""ACC-GRAPH-241-UNKNOWN-START and ACC-VIEW-242-CMD-LINE in a real browser.

Every history plot holds its first level left of its first sample, a flat line
and area that fade from full strength to transparent over a fifth of the plot
width; the measured span carries no mask, the held level draws nothing over it,
and no line climbs from the floor. The script checks a fresh start, closes the
page so the sampler sleeps, raises the tree's memory use, and checks again after
the wake: the memory line steps to its new level with no ramp between
(DEF-GRAPH-160-SLEEP-RAMP). The process popup's command row is one line: the
label, the copy icon and the command; a long command wraps under its own first
character, the label and the icon do not move, and the icon copies the whole
command and shows its check.

python3 -I plot_start.py URL PROC_ROOT

`make test-client` runs it through the ignored e2e test, against a copy of the
recorded tree tests/fixtures/proc-gpu with the recorded network interfaces,
which the script edits. Needs Playwright with its bundled chromium.
"""

import base64
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1]
PROC_ROOT = Path(sys.argv[2])
PLOTS = '[data-chart]:not([data-chart="proc"])'
# Each history plot's measured line, its held level and what could dim the line.
HELD = """(selector) => [...document.querySelectorAll(selector)].map((box) => {
  const svg = box.querySelector('svg.chart');
  const series = svg && svg.querySelector('g.series, g.gpu-series');
  const line = series && series.querySelector(':scope > path.line');
  if (!line) return null;
  const points = (d) => d.split(/[ML]/).filter(Boolean).map((p) => p.trim().split(' ').map(Number));
  const held = series.querySelector(':scope > g.held');
  const masked = [];
  for (let el = line; el && el !== document.body; el = el.parentElement) {
    if (el.hasAttribute('mask') || getComputedStyle(el).maskImage !== 'none') masked.push(el.tagName);
  }
  const area = held && held.querySelector('path.area');
  const span = area && area.getBoundingClientRect();
  const edge = box.getBoundingClientRect();
  return {
    chart: box.dataset.chart,
    width: svg.viewBox.baseVal.width,
    height: svg.viewBox.baseVal.height,
    line: points(line.getAttribute('d')),
    held: held ? points(held.querySelector('path.line').getAttribute('d')) : [],
    heldArea: area ? area.getAttribute('d') : '',
    mask: held ? held.getAttribute('mask') : null,
    masked,
    opacity: getComputedStyle(line).opacity + ' ' + getComputedStyle(line).strokeOpacity,
    from: span ? span.left - edge.left : 0,
    to: span ? span.right - edge.left : 0,
    plot: svg.getBoundingClientRect().width,
  };
})"""
# Per pixel column of two PNG screenshots of one box, the largest channel
# difference; the browser decodes the PNGs.
COLUMNS = """async ([one, two]) => {
  const load = async (b64) => {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const context = canvas.getContext('2d');
    context.drawImage(bitmap, 0, 0);
    return context.getImageData(0, 0, bitmap.width, bitmap.height);
  };
  const [a, b] = [await load(one), await load(two)];
  const columns = [];
  for (let x = 0; x < a.width; x += 1) {
    let most = 0;
    for (let y = 0; y < a.height; y += 1) {
      const at = (y * a.width + x) * 4;
      for (let c = 0; c < 3; c += 1) most = Math.max(most, Math.abs(a.data[at + c] - b.data[at + c]));
    }
    columns.push(most);
  }
  return columns;
}"""
# The command row: where the label, the icon, the command and its first
# character sit, every line box of the command, and the icon's names.
COMMAND = """() => {
  const rect = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const code = document.querySelector('.pd-cmd');
  const button = document.querySelector('.pd-copy');
  const range = document.createRange();
  range.setStart(code.firstChild, 0);
  range.setEnd(code.firstChild, 1);
  const first = rect(range);
  range.setEnd(code.firstChild, code.firstChild.length);
  return {
    label: rect(document.querySelector('.pd-command .pd-label')),
    copy: rect(button),
    code: rect(code),
    first,
    lines: [...range.getClientRects()].map((r) => r.left),
    row: document.querySelector('.pd-command').getBoundingClientRect().height,
    lineHeight: parseFloat(getComputedStyle(code).lineHeight),
    aria: button.getAttribute('aria-label'),
    tip: button.getAttribute('data-tip'),
    word: button.textContent.trim(),
    icon: !!button.querySelector('svg.copy-icon'),
    check: getComputedStyle(button.querySelector('.copy-check')).display,
    sheet: getComputedStyle(button.querySelector('.copy-sheet')).display,
    command: code.textContent,
  };
}"""


def from_config(page, selector):
    page.click(".config-toggle")
    page.click(selector)
    page.keyboard.press("Escape")


def row(page, pid):
    return page.locator("#proc-body tr", has=page.locator(f'td:first-child:has(span:text-is("{pid}"))'))


def mean(values):
    return sum(values) / len(values)


def check_held(plot, name):
    """The held level is the first level, flat, a fifth of the width long and
    under the fade mask; nothing dims the measured line."""
    line, held, floor = plot["line"], plot["held"], plot["height"] - 1
    assert len(held) == 2, f"{name}: no held level {plot}"
    assert held[0][1] == held[1][1] == line[0][1], f"{name}: the held level is not the first level {plot}"
    assert abs(held[1][0] - line[0][0]) < 0.011, f"{name}: the held level stops short {plot}"
    assert abs(held[1][0] - held[0][0] - 0.2 * plot["width"]) < 0.021, f"{name}: not a fifth {plot}"
    assert plot["heldArea"].startswith(f"M{held[0][0]:.2f} ") and plot["heldArea"].endswith("Z"), name
    assert plot["mask"] == "url(#held-fade)", f"{name}: {plot['mask']}"
    assert not plot["masked"] and plot["opacity"] == "1 1", f"{name}: the measured line is dimmed {plot}"
    # No rise from 0: a line that starts on the floor stays there on the
    # recorded tree, whose readings do not move.
    if abs(line[0][1] - floor) < 0.011:
        assert all(abs(y - floor) < 0.011 for _, y in line), f"{name}: climbs from the floor {line[:6]}"


def check_plots(page, when):
    """Every dashboard plot holds its first level, and in pixels the held level
    fades over its span and draws nothing outside it."""
    plots = page.evaluate(HELD, PLOTS)
    names = {plot["chart"] for plot in plots if plot}
    assert {"cpu", "mem", "proc-count", "net-down", "net-up", "gpu"} <= names, f"{when}: {names}"
    boxes = page.locator(PLOTS)
    for index, plot in enumerate(plots):
        if not plot:
            continue
        name = f"{when} {plot['chart']}"
        check_held(plot, name)
        assert abs(plot["to"] - plot["from"] - 0.2 * plot["plot"]) < 1, f"{name}: the fade spans {plot}"
        box = boxes.nth(index)
        shown = base64.b64encode(box.screenshot()).decode()
        box.evaluate("(el) => { el.querySelector('g.held').style.display = 'none'; }")
        hidden = base64.b64encode(box.screenshot()).decode()
        box.evaluate("(el) => { el.querySelector('g.held').style.display = ''; }")
        columns = page.evaluate(COLUMNS, [shown, hidden])
        start, end = max(0, round(plot["from"])), min(len(columns), round(plot["to"]))
        outside = [x for x, most in enumerate(columns) if most and not start - 2 <= x <= end + 2]
        assert not outside, f"{name}: the held level draws outside its span at {outside[:8]}"
        fifth = (end - start) // 5
        assert fifth >= 2, f"{name}: a held span of {end - start} px"
        first, middle, last = (
            columns[start:start + fifth],
            columns[start + 2 * fifth:start + 3 * fifth],
            columns[end - fifth:end],
        )
        assert mean(first) < mean(middle) < mean(last) and max(last) >= 24, f"{name}: no fade {first} {middle} {last}"
        assert mean(first) < 0.4 * mean(last), f"{name}: the left end is not faded {first} {last}"
    return [plot for plot in plots if plot]


def check_command(page):
    """The label, the icon and the command share one line, a long command
    wraps under its own first character, and the label and icon stay put."""
    places = {}
    for pid in ("501", "500"):
        row(page, pid).locator("td").nth(1).click()
        page.wait_for_selector("#proc-detail:not([hidden]) .pd-cmd")
        got = page.evaluate(COMMAND)
        if pid == "500":
            plots = [plot for plot in page.evaluate(HELD, '[data-chart^="proc-detail"]') if plot]
            assert len(plots) == 3, f"popup plots: {plots}"
            for plot in plots:
                check_held(plot, f"popup {plot['chart']}")
        assert got["aria"] == got["tip"] == "Copy command" and got["icon"] and not got["word"], got
        assert got["check"] == "none" and got["sheet"] != "none", f"the icon is not at rest: {got}"
        label_middle = (got["label"][1] + got["label"][3]) / 2
        copy_middle = (got["copy"][1] + got["copy"][3]) / 2
        first = got["first"]
        assert got["label"][2] <= got["copy"][0] and got["copy"][2] <= got["code"][0], f"{pid}: not label, icon, command {got}"
        assert first[1] - 1 <= label_middle <= first[3] + 1, f"{pid}: the label is not on the first line {got}"
        assert first[1] - 4 <= copy_middle <= first[3] + 4, f"{pid}: the icon is not on the first line {got}"
        assert min(got["lines"]) >= first[0] - 0.5, f"{pid}: a line starts left of the first character {got['lines']}"
        if pid == "501":
            # One line: the row is no taller than the icon or one text line.
            assert got["row"] <= max(got["copy"][3] - got["copy"][1], got["lineHeight"] + 2) + 0.5, got
        else:
            assert len(got["lines"]) > 1 and len(set(round(x) for x in got["lines"])) == 1, f"no hanging wrap: {got['lines']}"
        places[pid] = (got["label"][0], got["copy"][0], got["code"][0])
        width = got["copy"][2] - got["copy"][0]
        page.click(".pd-copy")
        page.wait_for_selector(".pd-copy.copied", timeout=2000)
        copied = page.evaluate(COMMAND)
        assert copied["check"] != "none" and copied["sheet"] == "none", f"no check: {copied}"
        assert copied["copy"][2] - copied["copy"][0] == width, "the copied icon changed width"
        clip = page.evaluate("navigator.clipboard.readText()")
        assert clip == got["command"] and len(clip) > 10, f"{pid}: copied {clip[:60]!r}"
        page.wait_for_selector(".pd-copy:not(.copied)", timeout=2500)
        page.keyboard.press("Escape")
    assert places["500"] == places["501"], f"the label or the icon moved: {places}"


def open_page(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL, wait_until="load")
    page.wait_for_selector('[data-chart="net-up"] g.held', state="attached", timeout=10000)
    page.wait_for_selector('[data-chart="gpu"] g.held', state="attached", timeout=10000)
    # Enough slow passes for the post-wake samples, then hold the plots still.
    page.wait_for_timeout(2500)
    from_config(page, "#pause-btn")
    page.wait_for_selector("#live-chip.paused", state="attached")
    return context, page


def mem_levels(plots):
    line = next(plot for plot in plots if plot["chart"] == "mem")["line"][:-1]
    return sorted({y for _, y in line})


errors = []
with sync_playwright() as play:
    browser = play.chromium.launch(headless=True)
    context, page = open_page(browser)
    before = mem_levels(check_plots(page, "fresh"))
    assert len(before) == 1, f"memory is not flat on the recorded tree: {before}"
    check_command(page)
    context.close()

    # The sampler sleeps within a tick or two of the stream's end; past 10 s a
    # push starts the average again. Memory use rises from about 7 to 50
    # percent while it sleeps.
    time.sleep(2)
    meminfo = PROC_ROOT / "meminfo"
    meminfo.chmod(0o644)  # the recorded file is read-only, and so is its copy
    lines = meminfo.read_text().splitlines()
    total = int(next(line for line in lines if line.startswith("MemTotal:")).split()[1])
    meminfo.write_text("\n".join(
        f"MemAvailable:   {total // 2} kB" if line.startswith("MemAvailable:") else line for line in lines
    ) + "\n")
    time.sleep(12)

    context, page = open_page(browser)
    after = mem_levels(check_plots(page, "after the wake"))
    context.close()
    browser.close()

# The pre-sleep level and the post-wake level, nothing between them: a ramp
# from the pre-sleep average would add a level for each sample it took.
assert len(after) == 2 and before[0] in after, f"memory after the wake: {after}, before: {before}"
if errors:
    sys.exit(f"page errors: {errors}")
print("plot start and command row: ok")
