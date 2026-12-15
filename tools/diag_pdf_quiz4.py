"""诊断第四轮（小）：num=2 时所有 page.frames 的 URL 与 pdf/index 里 iframe 的真实状态。

第三轮实测：page.frames 中 0 个 URL 含 'screen/file'；但第二轮 DOM 里
pdf/index 的 iframe[src] 含 /mooc-ans/screen/file?objectid=...（4 个之一）。
需要知道：这个 iframe 到底加载没加载、URL 是什么、是不是隐藏/0 尺寸。

本轮只读：打印每个 frame 的 url/name + 每个 pdf/index frame 内 iframe 元素的
src/style/display/size + 该 frame 可见文本头部。
"""

from __future__ import annotations

import json
import os
import sys
import argparse

sys.path.insert(0, ".")

from utils.stdio_utf8 import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from utils.env_file import load_env_file        # noqa: E402
from utils.paths import repo_root               # noqa: E402

load_env_file(repo_root(), override=True)

from models import CourseParams                                  # noqa: E402
from utils.browser_factory import display_args, launch_kwargs    # noqa: E402
from utils.cookie_store import ensure_login                      # noqa: E402

IFRAME_ATTRS_JS = r"""() => {
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  return Array.from(document.querySelectorAll('iframe')).map(f => {
    const r = f.getBoundingClientRect();
    let cs = {};
    try { const c = getComputedStyle(f); cs = {display: c.display, visibility: c.visibility, w: c.width, h: c.height}; } catch (e) {}
    return {
      src: String(f.getAttribute('src') || '').slice(0, 240),
      id: String(f.id || '').slice(0, 40), name: String(f.name || '').slice(0, 40),
      cls: String(f.className || '').slice(0, 80),
      rect: {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)},
      cs, loading: String(f.getAttribute('loading') || ''),
    };
  });
}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--course-url", required=True)
    ap.add_argument("--chapter", required=True)
    args = ap.parse_args()

    cp = CourseParams.from_url(args.course_url)
    cp.chapter_id = args.chapter

    def cards_url(n: int) -> str:
        return ("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"
                f"?clazzid={cp.clazz_id}&courseid={cp.course_id}"
                f"&knowledgeid={args.chapter}&num={n}&ut=s&cpi={cp.cpi}")

    print(f"章节 {args.chapter}  diag4(小)", flush=True)
    out = {"chapter": args.chapter, "frames": [], "pdf_iframe_attrs": []}

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False, **launch_kwargs(),
            args=[*display_args(None), "--no-sandbox", "--disable-dev-shm-usage",
                  "--disable-gpu", "--disable-web-security",
                  "--disable-site-isolation-trials"],
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                  ignore_https_errors=True)
        page = ctx.new_page()
        target = cp.build_base_url()
        if not ensure_login(page, ctx, target, os.environ["CX_USER"],
                            os.environ["CX_PASS"], login_timeout_s=30):
            print("登录失败")
            browser.close()
            return 1
        page.goto(target, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)

        print("===== num=2: 所有 frames =====", flush=True)
        page.goto(cards_url(2), wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(14000)

        frames = list(page.frames)
        print(f"  page.frames 总数 = {len(frames)}", flush=True)
        for fi, fr in enumerate(frames):
            u = fr.url or ''
            try:
                nm = fr.name or ''
            except Exception:
                nm = ''
            print(f"  frame[{fi}] name={nm[:20]!r} url={u[:180]}")
            out["frames"].append({"i": fi, "url": u[:300], "name": nm})
            if 'modules/pdf' in u:
                try:
                    attrs = fr.evaluate(IFRAME_ATTRS_JS)
                except Exception as e:
                    print(f"      attrs err: {type(e).__name__}")
                    attrs = []
                out["pdf_iframe_attrs"].append({"frame": fi, "attrs": attrs})
                for a in attrs:
                    print(f"      iframe src={a['src'][:150]}")
                    print(f"             rect={a['rect']} cs={a['cs']} loading={a['loading']!r}")

        print("===== 各 frame 是否含 screen/file 文本 =====", flush=True)
        for fi, fr in enumerate(frames):
            try:
                has = fr.evaluate("() => (document.body ? document.body.innerText : '').slice(0,100)")
            except Exception:
                continue
            print(f"  frame[{fi}] head={has!r}")

        print("\n" + "=" * 70)
        print("DIAG4_DONE")
        print("=" * 70)
        browser.close()

    os.makedirs("evidence", exist_ok=True)
    with open("evidence/diag_pdf_quiz4.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved evidence/diag_pdf_quiz4.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
