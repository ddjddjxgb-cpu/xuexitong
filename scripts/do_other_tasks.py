"""处理非视频任务点：PDF 查看（panView 阅读器） + 选择题（doHomeWorkNew 测验）。

实测结构（信道 1222249956，见 tools/diag_pdf_quiz*.py 输出）：
  num=2 教学资源：3 个 PDF = /ananas/modules/pdf/index.html → screen/file →
      pan-yz.chaoxing.com/screen/v2/file_<objectid>（name=panView）
      文本头 "1..N" 是页码列表 + 100% - + 缩放；页数实测 15/30/23
  num=3 教学资源2 → work iframe → mooc-ans/work/doHomeWorkNew：
      10 题 .TiMu.singleQuesId；input[type=radio] name=answer405966114.. value=A/B/C/D
      选项 a.fl.after（vis 可见）；提交按钮文本 = "Submit"（英文）；旁边 "Save temporarily"=暂存
      弹窗 #audioLimitTimesWinNew 是隐藏的，不用点
  num=4/7/8 空

规则（用户明确）：
  PDF：从头翻到尾、滚动到底部（不要求勾选/做记录）
  选择题：随机选或全选 A/C，正确率无要求 → 这里全选 A
  只读统计/滚动/答题提交，不点"Save temporarily"

用法：
  python scripts/do_other_tasks.py --course-url "..." --chapter 1222249956 [--dry-run]
  python scripts/do_other_tasks.py --course-url "..." --chapters 1222249956,1222249958
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, ".")

from utils.stdio_utf8 import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from utils.env_file import load_env_file        # noqa: E402
from utils.paths import repo_root               # noqa: E402

load_env_file(repo_root(), override=True)

from models import CourseParams                                  # noqa: E402
from utils.browser_factory import display_args, launch_kwargs    # noqa: E402
from utils.cookie_store import ensure_login                      # noqa: E402

PAN_HINT = "pan-yz.chaoxing.com/screen/v2/file_"
QUIZ_HINT = "doHomeWorkNew"

PDF_INFO_JS = r"""() => {
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ');
  const cl = n => String((n && n.className) || '').slice(0, 60);
  const se = document.scrollingElement || document.documentElement;
  const numeric = Array.from(document.querySelectorAll('a, li, div, span'))
    .filter(n => /^\d{1,3}$/.test((n.innerText || '').trim()) && n.children.length === 0)
    .slice(0, 16).map(n => ({tag: n.tagName, cls: cl(n), t: (n.innerText || '').trim()}));
  return {
    href: location.href.slice(0, 150),
    sh: se ? se.scrollHeight : 0, ch: se ? se.clientHeight : 0, st: se ? se.scrollTop : 0,
    innerH: window.innerHeight,
    text: txt(document.body).slice(0, 100),
    numeric: numeric,
    canvases: document.querySelectorAll('canvas').length,
    imgs: document.querySelectorAll('img').length,
  };
}"""

QUIZ_INFO_JS = r"""() => {
  const txt = n => ((n && n.innerText) || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const qs = Array.from(document.querySelectorAll('.TiMu'));
  const names = [];
  qs.forEach(q => {
    const r = q.querySelector('input[type=radio]');
    if (r && r.name) names.push(r.name);
  });
  const submit = Array.from(document.querySelectorAll('a, button, input[type=submit], input[type=button]'))
    .filter(e => /^Submit$/i.test(((e.innerText || e.value || '').trim())))
    .map(e => ({tag: e.tagName, cls: String(e.className || '').slice(0, 50), val: String(e.value || '').slice(0, 20)}));
  return {
    href: location.href.slice(0, 150),
    title: (document.title || '').slice(0, 60),
    questions: qs.length,
    names: names,
    submit: submit,
    text: txt(document.body).slice(0, 120),
  };
}"""

PICK_A_JS = r"""(names) => {
  const out = {picked: [], failed: []};
  for (const name of names) {
    const r = document.querySelector('input[name="' + name + '"][value="A"]');
    if (r) {
      r.click();
      if (r.checked) { out.picked.push(name); continue; }
    }
    // 找该 name 的 label 或任一 radio 的最近可点父元素
    const any = document.querySelector('input[name="' + name + '"]');
    let el = any ? any.closest('label') || any.parentElement : null;
    if (el) {
      try { el.click(); } catch (e) {}
    }
    const r2 = document.querySelector('input[name="' + name + '"][value="A"]');
    if (r2 && r2.checked) out.picked.push(name); else out.failed.push(name);
  }
  return out;
}"""

CLICK_SUBMIT_JS = r"""() => {
  const els = Array.from(document.querySelectorAll('a, button, input[type=submit], input[type=button]'));
  const el = els.find(e => /^Submit$/i.test(((e.innerText || e.value || '').trim())));
  if (!el) return 'submit_not_found';
  el.click();
  return 'clicked:' + el.tagName + '.' + String(el.className || '').slice(0, 40);
}"""


def do_pdf(fr, dry_run: bool) -> dict:
    """panView 阅读器：滚动到底（多次）或逐页点选。"""
    info = fr.evaluate(PDF_INFO_JS)
    if dry_run:
        return {"mode": "dry", "info": info}
    sh, ch = info["sh"], info["ch"]
    steps = 0
    if sh > ch + 20:
        y = 0
        while y < sh:
            fr.evaluate("(y) => window.scrollTo(0, y)", y)
            time.sleep(0.25)
            y += max(300, ch // 2)
            steps += 1
        fr.evaluate("(y) => window.scrollTo(0, y)", sh)
        time.sleep(0.5)
        after = fr.evaluate("() => (document.scrollingElement || document.documentElement).scrollTop")
    else:
        # 可能是"点击页码翻页"型：点页码元素 1..N
        nums = [n["t"] for n in info["numeric"] if n["t"].isdigit()]
        for t in nums[:60]:
            try:
                fr.locator('a, li, div, span').filter(has_text=t).first.click(timeout=800)
                time.sleep(0.15)
                steps += 1
            except Exception:
                continue
        after = -1
    return {"mode": "scroll" if sh > ch + 20 else "paging", "info": info,
            "steps": steps, "after_st": after}


def do_quiz(fr, dry_run: bool) -> dict:
    info = fr.evaluate(QUIZ_INFO_JS)
    if dry_run:
        return {"mode": "dry", "info": info}
    picked = fr.evaluate(PICK_A_JS, info["names"])
    clicked = fr.evaluate(CLICK_SUBMIT_JS)
    time.sleep(2.5)
    # 提交后可能是 HTML 弹窗（WAY.box / #audioLimitTimesWinNew 等），先 dump 可见候选
    pop = "[]"
    try:
        pop = fr.evaluate(r"""() => {
          const vis = n => { try { return n.offsetParent !== null && n.getBoundingClientRect().height > 0; } catch(e){ return false; } };
          return JSON.stringify(Array.from(document.querySelectorAll('div, a, button, span, input[type=button]'))
            .filter(n => vis(n) && /确定|确认|提交|成功|继续|完成|OK|取消|是否|注意|已提交|已评/.test((n.innerText || n.value || '')))
            .slice(0, 12).map(n => ({tag: n.tagName, cls: String(n.className||'').slice(0,50), t: (n.innerText || n.value || '').trim().slice(0, 40)})));
        }""")
    except Exception as e:
        pop = f'err:{type(e).__name__}'
    print(f"       post_submit_popups={pop[:380]}", flush=True)
    # 提交后弹 HTML 确认框：DIV.AlertCon02 / DIV.con03 文本 "Submit OK Cancel"
    # + A.bluebtn 文本 "OK"。上一版 Playwright locator('a.bluebtn').first.click 仍
    # confirm=''（timeout/遮挡被 except 跳过）→ 改 JS 直接点可见的 a.bluebtn。
    confirm = ""
    try:
        confirm = fr.evaluate(r"""() => {
          const els = Array.from(document.querySelectorAll('a.bluebtn'));
          const vis = els.filter(n => { try { return n.offsetParent !== null; } catch(e){ return false; } });
          const ok = vis.filter(n => ((n.innerText || '').trim() === 'OK'));
          const el = ok[0] || vis[0] || null;
          if (!el) return 'no_visible_bluebtn(total=' + els.length + ')';
          el.click();
          return 'js_clicked:' + ((el.innerText || '').trim());
        }""")
    except Exception as e:
        confirm = f'err:{type(e).__name__}'
    time.sleep(2.5)
    tail = fr.evaluate("() => (document.body && document.body.innerText || '').replace(/\\s+/g, ' ').slice(-200)")
    return {"mode": "submit", "info": info, "picked": picked, "clicked": clicked,
            "confirm": confirm, "tail": tail}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--course-url", required=True)
    ap.add_argument("--chapter", default="")
    ap.add_argument("--chapters", default="")
    ap.add_argument("--all", action="store_true",
                    help="从当前账号账本读所有 task_type=other 且 status!=COMPLETED 的章")
    ap.add_argument("--max-num", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    chapters = []
    if args.chapter:
        chapters.append(args.chapter.strip())
    if args.chapters:
        chapters += [c.strip() for c in args.chapters.split(",") if c.strip()]
    if args.all:
        try:
            from app.registry.task_registry import _registry_dir
            from state.course_state import load_active_course
            active = load_active_course()
            if not active:
                print("--all: 无活跃课程（先跑 initialize）")
                return 2
            ck = active.key()
            p = _registry_dir() / ck / "tasks.json"
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"--all: 读账本失败: {type(e).__name__}: {e}")
            return 2
        got = sorted({k.split(":")[0] for k, v in data.items()
                      if v.get("task_type") == "other" and v.get("status") != "COMPLETED"})
        print(f"--all: other 非COMPLETED 章 = {len(got)} 个", flush=True)
        chapters += [c for c in got if c not in chapters]
    if not chapters:
        print("需要 --chapter / --chapters / --all")
        return 2

    cp = CourseParams.from_url(args.course_url)
    cp.chapter_id = chapters[0]

    def cards_url(n: int, ch: str) -> str:
        return ("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"
                f"?clazzid={cp.clazz_id}&courseid={cp.course_id}"
                f"&knowledgeid={ch}&num={n}&ut=s&cpi={cp.cpi}")

    print(f"课程 {cp.course_id}_{cp.clazz_id} 章节 {chapters} dry={args.dry_run}", flush=True)
    out = {"chapters": chapters, "dry_run": args.dry_run, "results": []}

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

        # 提交/确认常触发原生 dialog（confirm('确定提交？')/alert）——Playwright 对
        # 未注册的 dialog 默认 dismiss，等于点了"取消"。必须统一 accept 并打印。
        def _on_dialog(d):
            try:
                print(f"[dialog] type={d.type} msg={(d.message or '')[:100]!r} -> accept", flush=True)
            except Exception:
                pass
            try:
                d.accept()
            except Exception:
                pass

        page.on("dialog", _on_dialog)

        target = cp.build_base_url()
        if not ensure_login(page, ctx, target, os.environ["CX_USER"],
                            os.environ["CX_PASS"], login_timeout_s=30):
            print("登录失败")
            browser.close()
            return 1
        page.goto(target, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)

        for ch in chapters:
            ch_res = {"chapter": ch, "pdf": [], "quiz": []}
            print(f"\n######## chapter {ch} ########", flush=True)
            for n in range(0, args.max_num + 1):
                try:
                    page.goto(cards_url(n, ch), wait_until="domcontentloaded", timeout=20000)
                except Exception as e:
                    print(f"  num={n} goto err: {type(e).__name__}")
                    continue
                page.wait_for_timeout(5000)

                # PDF 外层 modules/pdf 出现时，panView frame 先出现但内容还要 ~10s 渲染
                # （diag4 实测 14s 后才有 '1..N' 文本）；等 frame 且 text 非空再处理。
                if any("modules/pdf" in (fr.url or "") for fr in page.frames):
                    for _ in range(10):
                        pfs = [fr for fr in page.frames if PAN_HINT in (fr.url or "")]
                        ready = False
                        for fr in pfs:
                            try:
                                n = fr.evaluate(
                                    "() => ((document.body && document.body.innerText) || '').trim().length")
                                if n > 10:
                                    ready = True
                                    break
                            except Exception:
                                continue
                        if ready:
                            break
                        page.wait_for_timeout(1500)

                # PDF：panView frames
                pan_frames = [fr for fr in page.frames if PAN_HINT in (fr.url or "")]
                if pan_frames:
                    print(f"  [num={n}] panView frames={len(pan_frames)}", flush=True)
                    for i, fr in enumerate(pan_frames):
                        try:
                            r = do_pdf(fr, args.dry_run)
                        except Exception as e:
                            print(f"    [pdf{i}] err: {type(e).__name__}: {e}")
                            ch_res["pdf"].append({"i": i, "error": str(e)[:120]})
                            continue
                        ch_res["pdf"].append(r)
                        inf = r.get("info", {})
                        print(f"    [pdf{i}] mode={r['mode']} sh={inf.get('sh')} ch={inf.get('ch')} "
                              f"imgs={inf.get('imgs')} canvases={inf.get('canvases')} "
                              f"steps={r.get('steps')} after_st={r.get('after_st')} "
                              f"text={inf.get('text', '')[:40]!r}")

                # 测验：work 页的 doHomeWorkNew 可能加载慢；frame 出现后题目(.TiMu)
                # 还要再渲染 → 有 modules/work frame 时轮询等 .TiMu>0，最多 ~15s
                if any("modules/work" in (fr.url or "") for fr in page.frames):
                    for _ in range(10):
                        qfs = [fr for fr in page.frames if QUIZ_HINT in (fr.url or "")]
                        ready = False
                        for qf in qfs:
                            try:
                                if qf.evaluate("() => document.querySelectorAll('.TiMu').length") > 0:
                                    ready = True
                                    break
                            except Exception:
                                continue
                        if ready:
                            break
                        page.wait_for_timeout(1500)

                # 测验：doHomeWorkNew frames
                quiz_frames = [fr for fr in page.frames if QUIZ_HINT in (fr.url or "")]
                if quiz_frames:
                    print(f"  [num={n}] quiz frames={len(quiz_frames)}", flush=True)
                    for i, fr in enumerate(quiz_frames):
                        try:
                            r = do_quiz(fr, args.dry_run)
                        except Exception as e:
                            print(f"    [quiz{i}] err: {type(e).__name__}: {e}")
                            ch_res["quiz"].append({"i": i, "error": str(e)[:120]})
                            continue
                        ch_res["quiz"].append(r)
                        inf = r.get("info", {})
                        print(f"    [quiz{i}] mode={r['mode']} questions={inf.get('questions')} "
                              f"submit={inf.get('submit')}")
                        if "picked" in r:
                            pk = r["picked"] if isinstance(r["picked"], dict) else {"picked": r["picked"], "failed": []}
                            print(f"       picked={len(pk.get('picked', []))} failed={len(pk.get('failed', []))}")
                            print(f"       clicked={r.get('clicked')} confirm={r.get('confirm')!r}")
                            print(f"       tail={r.get('tail', '')[:160]!r}")
            out["results"].append(ch_res)

        print("\n" + "=" * 70)
        print("DO_OTHER_DONE")
        print("=" * 70)
        browser.close()

    os.makedirs("evidence", exist_ok=True)
    with open("evidence/do_other_tasks.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved evidence/do_other_tasks.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
