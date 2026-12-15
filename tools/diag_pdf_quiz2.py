"""诊断第二轮：PDF 加载后内部结构 + 测验(doHomeWorkNew)题目/选项/提交按钮。

第一轮 diag_pdf_quiz.py 实测（章节 1222249956）：
  - num=2: 3 视频(finished=2) + 3 PDF iframe(/ananas/modules/pdf/index.html)，可滚动
           (docH 762 > clientH 542)，但 3.5s 时仍停在 "Loading file for you..."
  - num=3: work iframe → /mooc-ans/api/work?...workId=d4987f7b... → doHomeWorkNew
            radios=40，标题「测验习题6.3 To do」，页面有 Notice/OK 弹窗遮挡
  - num=4 / 7 / 8 空页

本轮（只读，不选答案、不点提交）：
  1) num=2 等 12s 后 dump 每个 pdf frame：滚动容器/页数/按钮/canvas/文本
  2) num=3 找到 doHomeWorkNew frame，先 dump 弹窗文本，点 OK 关弹窗后再 dump：
     radios 样本(name/value/附近的文字)、题目容器、提交按钮候选、文本样本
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

PDF_JS = r"""() => {
  const all = s => Array.from(document.querySelectorAll(s));
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ');
  const cl = n => String((n && n.className) || '').replace(/"/g, '').slice(0, 90);
  const scrollers = [];
  document.querySelectorAll('*').forEach(el => {
    try {
      if (el.scrollHeight > el.clientHeight + 30 && el.clientHeight > 80) {
        scrollers.push({tag: el.tagName, cls: cl(el), id: String(el.id || '').slice(0, 40),
                        sh: el.scrollHeight, ch: el.clientHeight});
      }
    } catch (e) {}
  });
  scrollers.sort((a, b) => b.sh - a.sh);
  return {
    href: location.href.slice(0, 200),
    title: (document.title || '').slice(0, 60),
    bodyLen: document.body ? document.body.innerHTML.length : 0,
    textHead: txt(document.body).slice(0, 200),
    canvases: all('canvas').length,
    scrollers: scrollers.slice(0, 8),
    pageEls: all('[class*="page"], [id*="page"], [class*="Page"]').slice(0, 12)
              .map(n => ({tag: n.tagName, cls: cl(n), id: String(n.id || '').slice(0, 40),
                          t: txt(n).slice(0, 60)})),
    btns: all('button, a, [role=button], input[type=button]').slice(0, 25)
           .map(n => ({tag: n.tagName, cls: cl(n), id: String(n.id || '').slice(0, 40),
                       t: txt(n).slice(0, 40)})),
    iframes: all('iframe').map(f => (f.getAttribute('src') || '').slice(0, 200)).slice(0, 8),
    finished: all('[class*="ans-job-finished"]').length,
  };
}"""

TEXT_JS = r"""() => {
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ');
  return {
    href: location.href.slice(0, 200),
    title: (document.title || '').slice(0, 80),
    text: txt(document.body).slice(0, 400),
    radios: document.querySelectorAll('input[type=radio]').length,
  };
}"""

QUIZ_JS = r"""() => {
  const all = s => Array.from(document.querySelectorAll(s));
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ');
  const cl = n => String((n && n.className) || '').replace(/"/g, '').slice(0, 90);
  const radios = all('input[type=radio]');
  const sub = all('a, button, input[type=submit], input[type=button], span, div')
    .filter(n => /^(提交|交卷|确定|保存|提交答案|提交作业|确认提交)$/.test(txt(n)))
    .slice(0, 12)
    .map(n => ({tag: n.tagName, cls: cl(n), id: String(n.id || '').slice(0, 40),
                t: txt(n), onclick: String(n.getAttribute('onclick') || '').slice(0, 60)}));
  return {
    href: location.href.slice(0, 200),
    title: (document.title || '').slice(0, 80),
    radios: radios.length,
    radioSample: radios.slice(0, 8).map(r => ({
      name: String(r.name || '').slice(0, 50), value: String(r.value || '').slice(0, 30),
      id: String(r.id || '').slice(0, 40), cls: cl(r), checked: !!r.checked,
    })),
    labels: all('label').slice(0, 8).map(n => ({t: txt(n).slice(0, 50),
                                                for: String(n.getAttribute('for') || '').slice(0, 40)})),
    qEls: all('.TiMu, .questionLi, [class*="TiMu"], [class*="questionLi"], [class*="question"]')
            .slice(0, 8).map(n => ({tag: n.tagName, cls: cl(n), t: txt(n).slice(0, 90)})),
    submitEls: sub,
    text: txt(document.body).slice(0, 500),
  };
}"""


def _try_click_ok(fr) -> str:
    for sel in ('text=OK', 'button:has-text("OK")', 'a:has-text("OK")'):
        try:
            loc = fr.locator(sel)
            if loc.count() > 0:
                loc.first.click(timeout=2500)
                return sel
        except Exception:
            continue
    return ""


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

    print(f"课程 {cp.course_id}_{cp.clazz_id}  章节 {args.chapter}", flush=True)
    out = {"chapter": args.chapter, "num2_pdf": [], "num3_quiz": []}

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

        # ── num=2: 等 PDF 加载后 dump ──────────────────────────────
        print("===== num=2 (等 12s 让 PDF 加载) =====", flush=True)
        page.goto(cards_url(2), wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(12000)
        for fi, fr in enumerate(list(page.frames)):
            if 'modules/pdf' not in fr.url:
                continue
            try:
                d = fr.evaluate(PDF_JS)
            except Exception as e:
                print(f"  [F{fi}] eval err: {type(e).__name__}")
                continue
            d["_i"] = fi
            out["num2_pdf"].append(d)
            print(f"  [F{fi}] url={fr.url[:120]}")
            print(f"       bodyLen={d['bodyLen']} canvases={d['canvases']} "
                  f"finished={d['finished']}")
            print(f"       textHead={d['textHead'][:120]}")
            print(f"       scrollers={d['scrollers'][:4]}")
            print(f"       pageEls={d['pageEls'][:5]}")
            print(f"       btns={d['btns'][:8]}")
            print(f"       iframes={d['iframes'][:4]}")

        # ── num=3: 测验页，先 dump 弹窗，点 OK 后再 dump ───────────
        print("\n===== num=3 (work/doHomeWorkNew) =====", flush=True)
        page.goto(cards_url(3), wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(7000)

        quiz_frames = [fr for fr in page.frames if 'doHomeWorkNew' in fr.url]
        print(f"  doHomeWorkNew frames: {len(quiz_frames)}", flush=True)
        for fi, fr in enumerate(quiz_frames):
            try:
                before = fr.evaluate(TEXT_JS)
            except Exception as e:
                print(f"  [Q{fi}] pre-eval err: {type(e).__name__}")
                before = {}
            print(f"  [Q{fi}] url={fr.url[:160]}")
            print(f"       before: title={before.get('title','')[:60]!r} radios={before.get('radios')}")
            print(f"       before text={before.get('text','')[:200]!r}")
            clicked = _try_click_ok(fr)
            print(f"       clicked_ok={clicked!r}")
            if clicked:
                page.wait_for_timeout(2500)
            try:
                d = fr.evaluate(QUIZ_JS)
            except Exception as e:
                print(f"  [Q{fi}] post-eval err: {type(e).__name__}")
                continue
            d["_i"] = fi
            d["_clicked_ok"] = clicked
            out["num3_quiz"].append(d)
            print(f"       radios={d['radios']}")
            print(f"       radioSample={d['radioSample'][:6]}")
            print(f"       labels={d['labels'][:6]}")
            print(f"       qEls={d['qEls'][:5]}")
            print(f"       submitEls={d['submitEls'][:8]}")
            print(f"       text={d['text'][:260]!r}")

        print("\n" + "=" * 70)
        print("DIAG2_DONE")
        print("=" * 70)
        browser.close()

    os.makedirs("evidence", exist_ok=True)
    with open("evidence/diag_pdf_quiz2.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved evidence/diag_pdf_quiz2.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
