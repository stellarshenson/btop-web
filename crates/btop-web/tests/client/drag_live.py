"""ACC-LAYOUT-222-DRAG-LIVE in a real browser: a held drag of the CPU header
past Memory and Processes shows the insert order before the release; the
release and a reload keep it; a second drag cancelled with Escape restores it.
ACC-LAYOUT-232-PROC-WIDE: dragging Processes to the first place leaves it in a
band of its own at the page width, the other nine panels fill the three bands
below it, and the drop and a reload keep both the order and the width.

python3 -I drag_live.py URL

`make test-client` runs it through the ignored e2e test, against the recorded
tree tests/fixtures/proc-gpu. Needs Playwright with its bundled chromium.
"""

import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1]
SHOWN = "[...document.querySelectorAll('.band .panel[data-panel]')].map(p => p.dataset.panel)"
STORED = "JSON.parse(localStorage.getItem('btop-web-layout')).order"
BANDS = "[...document.querySelectorAll('.band')].map(b => [...b.querySelectorAll('.panel[data-panel]')].map(p => p.dataset.panel))"
LABELS = "[...document.querySelectorAll('.band')].map(b => b.dataset.band)"
WIDTHS = """() => {
  const proc = document.getElementById('p-proc');
  const band = proc.parentElement;
  const cpu = document.querySelector('[data-panel="cpu-stat"]').parentElement;
  return [proc.getBoundingClientRect().width, band.getBoundingClientRect().width,
          cpu.getBoundingClientRect().width];
}"""


def centre(page, selector):
    box = page.locator(selector).bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def hold_drag(page, panel, onto):
    """Press the panel's header and move over `onto`, still holding."""
    target = centre(page, f'[data-panel="{onto}"] .ph')
    page.mouse.move(*centre(page, f'[data-panel="{panel}"] .ph h2'))
    page.mouse.down()
    page.mouse.move(*target, steps=20)


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(URL)
        start = page.evaluate(SHOWN)
        assert start[:3] == ["cpu-stat", "mem-stat", "proc-stat"], start
        moved = ["mem-stat", "proc-stat", "cpu-stat"] + start[3:]

        hold_drag(page, "cpu-stat", "proc-stat")
        assert page.evaluate(SHOWN) == moved, f"held: {page.evaluate(SHOWN)}"
        page.mouse.up()
        assert page.evaluate(SHOWN) == moved, f"released: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == moved, f"stored: {page.evaluate(STORED)}"
        page.reload()
        assert page.evaluate(SHOWN) == moved, f"reloaded: {page.evaluate(SHOWN)}"

        hold_drag(page, "mem-stat", "cpu-stat")
        assert page.evaluate(SHOWN) != moved, "the second drag moved nothing"
        page.keyboard.press("Escape")
        assert page.evaluate(SHOWN) == moved, f"escaped: {page.evaluate(SHOWN)}"
        page.mouse.up()
        assert page.evaluate(SHOWN) == moved, f"after escape: {page.evaluate(SHOWN)}"

        # ACC-LAYOUT-232-PROC-WIDE: a fresh default, then Processes dragged to
        # the first place. It keeps a band of its own at the page width and the
        # other nine fill the three bands below it; the drop and a reload keep
        # the order and the width.
        page.evaluate("localStorage.removeItem('btop-web-layout')")
        page.reload()
        default = page.evaluate(SHOWN)
        assert default[-1] == "proc", default
        topped = ["proc"] + default[:-1]
        hold_drag(page, "proc", "cpu-stat")
        assert page.evaluate(SHOWN) == topped, f"held proc: {page.evaluate(SHOWN)}"
        page.mouse.up()
        assert page.evaluate(STORED) == topped, f"stored: {page.evaluate(STORED)}"

        def assert_full_width(tag):
            proc_width, band_width, cpu_width = page.evaluate(WIDTHS)
            assert abs(proc_width - band_width) <= 1, f"{tag}: proc {proc_width} vs band {band_width}"
            assert abs(proc_width - cpu_width) <= 1, f"{tag}: proc {proc_width} vs cpu band {cpu_width}"

        assert_full_width("dropped")
        bands = page.evaluate(BANDS)
        assert [len(band) for band in bands] == [1, 3, 3, 3], bands
        assert bands[1][0] == "cpu-stat", bands
        page.reload()
        assert page.evaluate(SHOWN) == topped, f"reloaded: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == topped, f"reloaded store: {page.evaluate(STORED)}"
        assert_full_width("reloaded")

        # Regression: from the process-first page, a held process drag lands in
        # the band under the pointer, not one band above it; the drop and a
        # reload keep the page, its band labels and its band groups.
        page.evaluate("localStorage.removeItem('btop-web-layout')")
        page.reload()
        default = page.evaluate(SHOWN)
        proc_first = ["proc"] + default[:-1]
        hold_drag(page, "proc", "cpu-stat")
        page.mouse.up()
        assert page.evaluate(STORED) == proc_first, f"proc first: {page.evaluate(STORED)}"

        dropped = ["cpu-stat", "mem-stat", "proc-stat", "cores", "cpu-gauge",
                   "mem-gauge", "proc", "gpu", "net", "storage"]
        hold_drag(page, "proc", "cores")
        assert page.evaluate(SHOWN) == dropped, f"held proc: {page.evaluate(SHOWN)}"
        page.mouse.up()
        assert page.evaluate(STORED) == dropped, f"stored: {page.evaluate(STORED)}"
        assert page.evaluate(LABELS) == ["1", "2", "4", "3"], page.evaluate(LABELS)
        assert page.evaluate(BANDS) == [dropped[:3], dropped[3:6], ["proc"], dropped[7:]], page.evaluate(BANDS)
        page.reload()
        assert page.evaluate(SHOWN) == dropped, f"reloaded: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == dropped, f"reloaded store: {page.evaluate(STORED)}"

        # Regression: from the process-first page, a drop on the process header
        # is computed against the page order, so it is honoured; a drop that
        # cannot move anything commits nothing.
        page.evaluate("localStorage.removeItem('btop-web-layout')")
        page.reload()
        default = page.evaluate(SHOWN)
        proc_first = ["proc"] + default[:-1]
        hold_drag(page, "proc", "cpu-stat")
        page.mouse.up()
        assert page.evaluate(STORED) == proc_first, f"proc first: {page.evaluate(STORED)}"

        hold_drag(page, "cpu-stat", "proc")
        assert page.evaluate(SHOWN) == proc_first, f"held cpu-stat: {page.evaluate(SHOWN)}"
        page.mouse.up()
        assert page.evaluate(STORED) == proc_first, f"stored cpu-stat: {page.evaluate(STORED)}"

        second = ["proc", "mem-stat", "cpu-stat", "proc-stat", "cores",
                  "cpu-gauge", "mem-gauge", "gpu", "net", "storage"]
        hold_drag(page, "mem-stat", "proc")
        assert page.evaluate(SHOWN) == second, f"held mem-stat: {page.evaluate(SHOWN)}"
        page.mouse.up()
        assert page.evaluate(STORED) == second, f"stored mem-stat: {page.evaluate(STORED)}"
        page.reload()
        assert page.evaluate(SHOWN) == second, f"reloaded: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == second, f"reloaded store: {page.evaluate(STORED)}"

        # Regression: a drop from above the process band onto the process
        # header keeps the band at its home and puts the panel after it; the
        # drop and a reload keep the page and the band labels.
        page.evaluate("localStorage.removeItem('btop-web-layout')")
        page.reload()
        held = ["mem-stat", "proc-stat", "cores", "cpu-gauge", "mem-gauge",
                "gpu", "net", "storage", "cpu-stat", "proc"]
        hold_drag(page, "cpu-stat", "proc")
        assert page.evaluate(SHOWN) == held, f"held: {page.evaluate(SHOWN)}"
        assert page.evaluate(LABELS) == ["1", "2", "3", "4"], page.evaluate(LABELS)
        page.mouse.up()
        assert page.evaluate(SHOWN) == held, f"released: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == held, f"stored: {page.evaluate(STORED)}"
        page.reload()
        assert page.evaluate(SHOWN) == held, f"reloaded: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == held, f"reloaded store: {page.evaluate(STORED)}"

        # Regression: from an order with the process band in the middle, a
        # crossing drop from above it onto a panel below it reorders the nine
        # around the band and keeps the band at floor(i / 3); the drop and a
        # reload keep the page and the band labels.
        page.evaluate("""localStorage.setItem('btop-web-layout', JSON.stringify(
          {v: 1, off: [], size: {}, order: ['cpu-stat', 'mem-stat', 'proc-stat',
           'proc', 'cores', 'cpu-gauge', 'mem-gauge', 'gpu', 'net', 'storage']}))""")
        page.reload()
        crossed = ["mem-stat", "proc-stat", "cores", "proc", "cpu-gauge",
                   "mem-gauge", "gpu", "cpu-stat", "net", "storage"]
        hold_drag(page, "cpu-stat", "gpu")
        assert page.evaluate(SHOWN) == crossed, f"held: {page.evaluate(SHOWN)}"
        assert page.evaluate(LABELS) == ["1", "4", "2", "3"], page.evaluate(LABELS)
        page.mouse.up()
        assert page.evaluate(SHOWN) == crossed, f"released: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == crossed, f"stored: {page.evaluate(STORED)}"
        page.reload()
        assert page.evaluate(SHOWN) == crossed, f"reloaded: {page.evaluate(SHOWN)}"
        assert page.evaluate(STORED) == crossed, f"reloaded store: {page.evaluate(STORED)}"
        browser.close()
    print("ok")


main()
