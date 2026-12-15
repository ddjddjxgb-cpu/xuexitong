"""诊断：项目导入章（项目课件）与普通章（测验在 num=4）的 frame 结构。

背景（2026-12-15 截图）：
  - 项目导入章（如 1222249878 项目2 导入）标签页「1 项目导读 / 2 项目课件 / 3 项目素养目标」
    「项目课件」下有任务点（PPT 课件，滚动条可见）→ 未完成
  - 任务2.1（1222249900）标签页「1..3 教学资源 / 4 测验习题 / 5 巩固提升」
    「4 测验习题」→ 章节测验「测验习题2.1 题量 13」待完成
  - do_other --all 已扫这 32 章，但这两类没成功
可能：项目课件 iframe 不是 panView（diag4 见过 wpsView/about:blank）；
      测验 num=4 的 doHomeWorkNew 加载慢（do_other 只等 5s）或 URL 不匹配。

本脚本只读：遍历 --chapters 的 num=0..8，打印每帧 url/name 与 iframe src、
ans-job class、文本头。用法：
  python tools/diag_other.py --course-url "..." --chapters 1222249878,1222249900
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

PAGE_JS = r"""() => {
  const all = s => Array.from(document.querySelectorAll(s));
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ').slice(0, 70);
  const cl = n => String((n && n.className) || '').replace(/"/g, '').slice(0, 90);
  return {
    iframes: all('iframe').map(f => ({
      src: (f.getAttribute('src') || '').slice(0, 200),
      name: (f.getAttribute('name') || '').slice(0, 30),
      w: Math.round(f.getBoundingClientRect().width),
      h: Math.round(f.getBoundingClientRect().height),
    })).slice(0, 16),
    job: all('[class*="ans-job"]').map(cl).slice(0, 10),
    finished: all('.ans-job-finished').length,
    text: txt(document.body).slice(0, 120),
  };
}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--course-url", required=True)
    ap.add_argument("--chapters", required=True)
    ap.add_argument("--max-num", type=int, default=8)
    ap.add_argument("--wait-ms", type=int, default=4000)
    args = ap.parse_args()

    chapters = [c.strip() for c in args.chapters.split(",") if c.strip()]
    cp = CourseParams.from_url(args.course_url)
    cp.chapter_id = chapters[0]

    def cards_url(n: int, ch: str) -> str:
        return ("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"
                f"?clazzid={cp.clazz_id}&courseid={cp.course_id}"
                f"&knowledgeid={ch}&num={n}&ut=s&cpi={cp.cpi}")

    print(f"chapters={chapters} max_num={args.max_num}", flush=True)
    out = []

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

        for ch in chapters:
            print(f"\n######## chapter {ch} ########", flush=True)
            ch_out = {"chapter": ch, "pages": []}
            for n in range(0, args.max_num + 1):
                try:
                    page.goto(cards_url(n, ch), wait_until="domcontentloaded", timeout=20000)
                except Exception as e:
                    print(f"  num={n} goto err {type(e).__name__}")
                    continue
                page.wait_for_timeout(args.wait_ms)
                try:
                    d = page.evaluate(PAGE_JS)
                except Exception as e:
                    print(f"  num={n} eval err {type(e).__name__}")
                    continue
                frames = [{"i": i, "name": (fr.name or "")[:30], "url": (fr.url or "")[:160]}
                          for i, fr in enumerate(page.frames)]
                ch_out["pages"].append({"num": n, "page": d, "frames": frames})
                print(f"  num={n}: frames={len(frames)} iframes={len(d['iframes'])} "
                      f"job={d['job'][:3]} finished={d['finished']} text={d['text'][:50]!r}",
                      flush=True)
                for a in d["iframes"]:
                    if a["src"] or a["name"]:
                        print(f"      iframe {a['name']!r} {a['src'][:150]} ({a['w']}x{a['h']})")
                for fr in frames:
                    if fr["i"] == 0:
                        continue
                    print(f"      frame[{fr['i']}] name={fr['name']!r} url={fr['url'][:140]}")
            out.append(ch_out)

        print("\n" + "=" * 70)
        print("DIAG_OTHER_DONE")
        print("=" * 70)
        browser.close()

    os.makedirs("evidence", exist_ok=True)
    with open("evidence/diag_other.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved evidence/diag_other.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
