"""诊断第三轮：PDF 内层(screen/file iframe)滚动结构 + 测验全部可点元素(找提交按钮)。

第二轮实测（1222249956）：
  - num=2: 3 个 /ananas/modules/pdf/index.html iframe；各自内嵌 iframe
           https://mooc1.chaoxing.com/mooc-ans/screen/file?objectid=<oid>&ext=...
           F2 有 choosePageBx 'Select page Page 11 Page 12'（页选择）；
           F4/F6 的 HTML/BODY 可滚动 (scrollHeight 634 > clientHeight 600)
  - num=3: doHomeWorkNew frame → 10 题(.TiMu.singleQuesId)，每题 4 个 radio
           name=answer405966114.. value=A/B/C/D，共 40；
           submitEls=[]（"提交|交卷|确定..."文本正则未命中提交按钮）
           clicked_ok=''（此处无 OK 弹窗）

本轮（只读，不勾选不提交）：
  1) num=2 → 进每个 screen/file frame，dump：innerText 头部、滚动容器、页码/页数、
     按钮、img/canvas 数；也 dump pdf/index 层的 choosePageBx 内部（选项/操作）
  2) num=3 → doHomeWorkNew → dump 全部可点元素（含 onclick/href/可见性），
     不筛文本；并打印 body 文本尾部（找提交按钮与提交后的反馈）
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

SCREEN_JS = r"""() => {
  const all = s => Array.from(document.querySelectorAll(s));
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const cl = n => String((n && n.className) || '').slice(0, 80);
  const scrollers = [];
  document.querySelectorAll('*').forEach(el => {
    try {
      if (el.scrollHeight > el.clientHeight + 15 && el.clientHeight > 40) {
        scrollers.push({tag: el.tagName, cls: cl(el), id: String(el.id || '').slice(0, 30),
                        sh: el.scrollHeight, ch: el.clientHeight, st: el.scrollTop});
      }
    } catch (e) {}
  });
  scrollers.sort((a, b) => b.sh - a.sh);
  return {
    href: location.href.slice(0, 180),
    bodyLen: document.body ? document.body.innerHTML.length : 0,
    text: txt(document.body),
    scrollers: scrollers.slice(0, 8),
    pageNums: all('[class*="page"], [id*="page"], [class*="Page"], [class*="total"]').slice(0, 10)
                .map(n => ({tag: n.tagName, cls: cl(n), id: String(n.id || '').slice(0, 30), t: txt(n)})),
    imgs: all('img').length, canvases: all('canvas').length,
    btns: all('button, a, [role=button]').slice(0, 15)
           .map(n => ({tag: n.tagName, cls: cl(n), t: txt(n),
                       onclick: String(n.getAttribute('onclick') || '').slice(0, 50)})),
  };
}"""

CLICKABLE_JS = r"""() => {
  const all = s => Array.from(document.querySelectorAll(s));
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ').slice(0, 30);
  const cl = n => String((n && n.className) || '').slice(0, 70);
  const els = all('button, a, input[type=submit], input[type=button], [onclick], [class*="submit"], [class*="btn"], [class*="Btn"]');
  return {
    total: els.length,
    items: els.slice(0, 40).map(n => ({
      tag: n.tagName, cls: cl(n), id: String(n.id || '').slice(0, 40),
      t: txt(n), type: String(n.getAttribute('type') || '').slice(0, 20),
      onclick: String(n.getAttribute('onclick') || '').slice(0, 50),
      href: String(n.getAttribute('href') || '').slice(0, 70),
      visible: n.offsetParent !== null,
    })),
    bodyTail: ((document.body && document.body.innerText) || '').replace(/\s+/g, ' ').slice(-400),
    forms: all('form').map(f => ({id: String(f.id || '').slice(0, 30),
                                  action: String(f.getAttribute('action') || '').slice(0, 60)})).slice(0, 4),
  };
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

    print(f"章节 {args.chapter}  diag3", flush=True)
    out = {"chapter": args.chapter, "screen_frames": [], "quiz": []}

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

        # ── num=2: 等加载，进入 screen/file iframe ───────────────
        print("===== num=2 screen/file =====", flush=True)
        page.goto(cards_url(2), wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(14000)
        for fi, fr in enumerate(list(page.frames)):
            if 'screen/file' not in fr.url:
                continue
            try:
                d = fr.evaluate(SCREEN_JS)
            except Exception as e:
                print(f"  [S{fi}] eval err: {type(e).__name__}")
                continue
            d["_i"] = fi
            out["screen_frames"].append(d)
            print(f"  [S{fi}] href={fr.url[:150]}")
            print(f"       bodyLen={d['bodyLen']} imgs={d['imgs']} canvases={d['canvases']}")
            print(f"       text={d['text']!r}")
            print(f"       scrollers={d['scrollers'][:4]}")
            print(f"       pageNums={d['pageNums'][:6]}")
            print(f"       btns={d['btns'][:6]}")

        # ── num=3: doHomeWorkNew 全部可点元素 ──────────────────
        print("\n===== num=3 clickable =====", flush=True)
        page.goto(cards_url(3), wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(7000)
        for fi, fr in enumerate(list(page.frames)):
            if 'doHomeWorkNew' not in fr.url:
                continue
            try:
                d = fr.evaluate(CLICKABLE_JS)
            except Exception as e:
                print(f"  [Q{fi}] eval err: {type(e).__name__}")
                continue
            d["_i"] = fi
            out["quiz"].append(d)
            print(f"  [Q{fi}] total_clickable={d['total']} forms={d['forms']}")
            for it in d["items"][:25]:
                print(f"       {it['tag']:<6} cls={it['cls']:<40} id={it['id']:<12} "
                      f"t={it['t']!r:<18} vis={it['visible']} oc={it['onclick']}")
            print(f"       bodyTail={d['bodyTail']!r}")

        print("\n" + "=" * 70)
        print("DIAG3_DONE")
        print("=" * 70)
        browser.close()

    os.makedirs("evidence", exist_ok=True)
    with open("evidence/diag_pdf_quiz3.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved evidence/diag_pdf_quiz3.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
