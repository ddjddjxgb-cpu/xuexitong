"""诊断：dump PDF 查看 / 选择题(测验) 任务点的页结构。

背景：视频点（ans-job-video）已由 scheduler 自动完成；学习通课程任务点还包含
  1) PDF/文档查看（ans-job-pdf / ans-job-read / ans-job-doc，iframes 多为
     /ananas/modules/pdf/index.html）—— 规则：从头翻到尾、滚动到底部
  2) 选择题/测验（ans-job-test 等，num=4 测验习题页）—— 规则：随机选或全选 A/C 提交，
     不要求正确率

本脚本只读（不点击、不提交），目的是把真实 DOM 结构 dump 出来（frame 列表、
任务点 class、完成标记、滚动容器尺寸、radio/提交按钮），为改执行器提供依据。

用法（GHA 或本地，需 CX_USER/CX_PASS 已设）：
    python tools/diag_pdf_quiz.py --course-url "<完整 studentstudy URL>" \
        --chapter 1222249956 --max-num 8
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

FRAME_JS = r"""() => {
  const all = s => Array.from(document.querySelectorAll(s));
  const cnt = s => document.querySelectorAll(s).length;
  const se = document.scrollingElement || document.documentElement;
  const cn = n => String(n && n.className || '').replace(/"/g, '').slice(0, 100);
  return {
    href: location.href.slice(0, 220),
    title: (document.title || '').slice(0, 60),
    bodyLen: document.body ? document.body.innerHTML.length : 0,
    jobClasses: all('[class*="ans-job"]').map(cn).slice(0, 16),
    finished: cnt('.ans-job-finished'),
    iframes: all('iframe').map(f => (f.getAttribute('src') || '').slice(0, 200)).slice(0, 10),
    radios: cnt('input[type=radio], input[type=checkbox]'),
    optionEls: all('[class*="option"], .answerItem, [class*="answer-item"], [class*="choice"]').map(cn).slice(0, 6),
    pdfEls: cnt('[class*="pdf"], [class*="pdfViewer"], [class*="pdf-container"], [class*="reader"]'),
    submit: all('button, a, span, div').filter(n => /^(提交|确定|交卷|完成|保存|提交答案)$/.test((n.innerText || '').trim())).slice(0, 8)
              .map(n => n.tagName + '.' + cn(n) + ':' + (n.innerText || '').trim()),
    scroll: {docH: se ? se.scrollHeight : 0, clientH: se ? se.clientHeight : 0, scrollTop: se ? se.scrollTop : 0},
    textSample: all('div,span,p,h1,h2,h3').map(n => (n.innerText || '').trim()).filter(t => t && t.length < 40).slice(0, 8),
  };
}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--course-url", required=True)
    ap.add_argument("--chapter", required=True)
    ap.add_argument("--max-num", type=int, default=8)
    args = ap.parse_args()

    url = args.course_url
    cp = CourseParams.from_url(url)
    cp.chapter_id = args.chapter

    def cards_url(n: int) -> str:
        return ("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"
                f"?clazzid={cp.clazz_id}&courseid={cp.course_id}"
                f"&knowledgeid={args.chapter}&num={n}&ut=s&cpi={cp.cpi}")

    print(f"课程 {cp.course_id}_{cp.clazz_id}   cpi={cp.cpi}   章节 {args.chapter}")
    print(f"遍历 num=0..{args.max_num}\n", flush=True)

    from playwright.sync_api import sync_playwright

    out = {"chapter": args.chapter, "max_num": args.max_num, "pages": []}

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
        page.wait_for_timeout(5000)

        for n in range(0, args.max_num + 1):
            u = cards_url(n)
            print(f"===== num={n} =====", flush=True)
            entry = {"num": n, "frames": []}
            try:
                page.goto(u, wait_until="domcontentloaded", timeout=20000)
            except Exception as e:
                print(f"  导航失败: {type(e).__name__}")
                out["pages"].append(entry)
                continue
            page.wait_for_timeout(3500)

            frames = list(page.frames)
            print(f"  frames={len(frames)}")
            for fi, fr in enumerate(frames):
                try:
                    d = fr.evaluate(FRAME_JS)
                except Exception as e:
                    print(f"  [frame {fi}] evaluate 失败: {type(e).__name__}")
                    entry["frames"].append({"i": fi, "error": str(e)[:120]})
                    continue
                d["_i"] = fi
                entry["frames"].append(d)
                tag = "MAIN" if fi == 0 else f"F{fi}"
                print(f"  [{tag}] href={d['href'][:110]}")
                print(f"       jobClasses={d['jobClasses'][:8]}")
                print(f"       finished={d['finished']} radios={d['radios']} "
                      f"pdfEls={d['pdfEls']} iframes={len(d['iframes'])} "
                      f"scroll={d['scroll']}")
                if d["iframes"]:
                    print(f"       iframes={d['iframes'][:4]}")
                if d["submit"]:
                    print(f"       submit={d['submit'][:5]}")
                if d["optionEls"]:
                    print(f"       optionEls={d['optionEls'][:5]}")
                print(f"       texts={d['textSample'][:5]}")
            out["pages"].append(entry)

        print("\n" + "=" * 70)
        print("DIAG_DONE")
        print("=" * 70)
        browser.close()

    os.makedirs("evidence", exist_ok=True)
    with open("evidence/diag_pdf_quiz.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved evidence/diag_pdf_quiz.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
