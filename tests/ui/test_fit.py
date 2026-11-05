import pytest

from .conftest import VIEWPORTS
from .helpers import probe

DIAL = {"phone": (56, 90), "laptop": (56, 80), "fhd": (88, 108),
        "qhd": (117, 143), "uw": (117, 143), "suw": (117, 143)}


@pytest.mark.parametrize("name,w,h", VIEWPORTS)
def test_fit(page_at, name, w, h):
    page = page_at(w, h)
    page.click(".view-dot[data-view='0']") if page.is_visible("#view-nav") else None
    page.wait_for_timeout(450)
    m = probe(page)
    lo, hi = DIAL[name]
    assert lo <= m["dial"] <= hi, f"dial {m['dial']:.0f}px not in {lo}-{hi}"
    assert m["min_font"][0] >= 12, f"text below 12px: {m['min_font']}"
    assert not m["hscroll"], "page scrolls sideways"
    assert m["clipped"] == [], f"clipped text: {m['clipped'][:10]}"
    assert m["overlaps"] == [], f"overlapping text: {m['overlaps'][:10]}"
    assert m["offscreen"] == [], f"off-screen panels: {m['offscreen']}"


@pytest.mark.parametrize("view", [1, 2])
def test_fit_other_pages_fhd(page_at, view):
    page = page_at(1920, 1080)
    page.click(f".view-dot[data-view='{view}']"); page.wait_for_timeout(450)
    m = probe(page)
    assert m["min_font"][0] >= 12, m["min_font"]
    assert m["clipped"] == [] and m["overlaps"] == [] and not m["hscroll"], m


@pytest.mark.parametrize("name,w,h", [v for v in VIEWPORTS if v[0] != "phone"])
def test_docker_chip_and_gpu_values_do_not_collide(page_at, name, w, h):
    page = page_at(w, h)
    page.wait_for_selector(".docker-row .dr-machine-chip", timeout=15000)
    page.wait_for_function("document.getElementById('ram-node-a-label')?.textContent.includes('/')", timeout=15000)
    r = page.evaluate("""() => {
        const c = document.querySelector('.docker-row .dr-machine-chip');
        const chip = {right: c.getBoundingClientRect().left + Math.max(c.scrollWidth, c.offsetWidth)};
        const nm = document.querySelector('.docker-row .dr-name').getBoundingClientRect();
        const v = document.getElementById('gpu-vram-val');
        const lh = parseFloat(getComputedStyle(v).lineHeight) || parseFloat(getComputedStyle(v).fontSize) * 1.4;
        const ram = [...document.querySelectorAll('.fleet-ram-val')].filter(e => e.offsetWidth)
            .filter(e => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().height > lh * 1.2).map(e => e.textContent);
        return {gap: nm.left - chip.right, vramH: v.getBoundingClientRect().height, lh, ram};
    }""")
    assert r["gap"] >= 0, f"{name}: machine chip runs {-r['gap']:.0f}px into the container name"
    assert r["vramH"] <= r["lh"] * 1.2, f"{name}: VRAM value wraps onto two lines"
    assert r["ram"] == [], f"{name}: memory values cut off: {r['ram']}"


_CUT_ROWS = """() => {
  const t = document.getElementById('docker-table');
  const r = t.getBoundingClientRect();
  if (!r.height) return [];
  return [...t.children].map(k => k.getBoundingClientRect())
    .filter(k => k.top < r.bottom - 1 && k.bottom > r.bottom + 1)
    .map(k => Math.round(r.bottom - k.top));
}"""


@pytest.mark.parametrize("name,w,h", [v for v in VIEWPORTS if v[0] != "phone"])
def test_docker_list_shows_whole_rows(page_at, name, w, h):
    page = page_at(w, h)
    page.wait_for_function("document.querySelectorAll('#docker-table > *').length > 10", timeout=15000)
    page.wait_for_timeout(600)
    assert page.evaluate(_CUT_ROWS) == [], f"{name}: docker row cut in half at the list's bottom edge"


_FEED_CUT = """() => {
  const t = document.getElementById('pressroom-feed');
  const r = t.getBoundingClientRect();
  return [...t.children].map(k => k.getBoundingClientRect())
    .filter(k => k.top < r.bottom - 1 && k.bottom > r.bottom + 1).length;
}"""


@pytest.mark.parametrize("name,w,h", [v for v in VIEWPORTS if v[0] != "phone"])
def test_press_room_shows_whole_rows(page_at, name, w, h):
    page = page_at(w, h)
    if page.is_visible("#view-nav"):
        page.click(".view-dot[data-view='2']")
    page.wait_for_function("document.querySelectorAll('#pressroom-feed > *').length > 10", timeout=15000)
    page.wait_for_timeout(2500)
    assert page.evaluate(_FEED_CUT) == 0, f"{name}: press room row cut in half at the bottom"


def test_phone_network_row_not_squashed(page_at):
    page = page_at(390, 844)
    page.wait_for_timeout(1500)
    sh, ch = page.evaluate("(() => { const e = document.getElementById('net-section'); return [e.scrollHeight, e.clientHeight]; })()")
    assert sh <= ch + 1, f"network row squashed: content {sh}px in {ch}px"


@pytest.mark.parametrize("name,w,h", VIEWPORTS)
def test_no_empty_quick_actions_strip(page_at, name, w, h):
    page = page_at(w, h)
    page.wait_for_timeout(1500)
    if page.locator("#quick-actions > *").count() == 0:
        assert not page.is_visible("#quick-actions"), f"{name}: empty quick-actions strip on show"


