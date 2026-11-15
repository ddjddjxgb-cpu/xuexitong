"""重复观看已完成的视频任务点，用于补足「累计观看时长」。

背景（2026-11-15 实测）：
  - 章节页是标签页组，默认 num=0 只有文字/PDF，视频点在 num=1（教学资源页）。
  - `.ans-insertvideo-online[objectid]` 标记为 ans-job-finished 后仍可播放，
    currentTime 正常推进（实测 20s 内 +20.0s）。
  - 播放期间观察站点上报请求，用于判断后台是否累计观看时长。

本脚本只做「打开 → 切卡片页 → 播放 → 保活」，
不改动任务点完成状态、不写 registry、不提交任何表单。

用法：
  python scripts/watch_time.py --chapter 1222249920 --card-num 1 --minutes 30
  python scripts/watch_time.py --minutes 5            # 用 .env 的 COURSE_URL 章节
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.env_file import load_env_file  # noqa: E402
from utils.paths import repo_root  # noqa: E402

load_env_file(repo_root(), override=True)

from playwright.sync_api import sync_playwright  # noqa: E402
from models import CourseParams  # noqa: E402
from app.e2_headed_gha import (  # noqa: E402
    build_base_url,
    switch_card_num,
    enumerate_video_objectids,
    activate_target_point,
    get_video_state,
    resume_paused_video,
)
from utils.browser_factory import launch_kwargs, display_args  # noqa: E402
from utils.cookie_store import ensure_login  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chapter", default="", help="章节 id，缺省用 COURSE_URL 里的 chapterId")
    ap.add_argument("--card-num", type=int, default=1, help="视频所在卡片页 num，默认 1")
    ap.add_argument("--minutes", type=float, default=30, help="计划播放分钟数")
    ap.add_argument("--poll", type=float, default=120, help="单段最长监控秒数")
    ap.add_argument("--xvfb-display", default=None,
                    help="X11 display（GHA 传 :99；Windows 忽略）")
    args = ap.parse_args()

    url = os.environ.get("COURSE_URL") or os.environ.get("COURSE_URL_SECRET") or ""
    if not url:
        print("[watch] COURSE_URL 缺失", file=sys.stderr)
        return 2
    cp = CourseParams.from_url(url)
    if args.chapter:
        cp.chapter_id = args.chapter
    base = build_base_url(cp.chapter_id, cp)

    reqs: list[str] = []
    deadline = time.time() + args.minutes * 60
    played = 0.0
    rounds = 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False, **launch_kwargs(),
            args=[*display_args(args.xvfb_display or ":99"), "--no-sandbox",
                  "--disable-dev-shm-usage", "--disable-gpu",
                  "--disable-web-security", "--disable-site-isolation-trials"],
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                  ignore_https_errors=True)
        page = ctx.new_page()
        page.on("request", lambda r: reqs.append(r.url.split("?")[0]))

        def _rebind(pg):
            pg.on("request", lambda r: reqs.append(r.url.split("?")[0]))
            return pg

        user = os.environ.get("CX_USER", "")
        pwd = os.environ.get("CX_PASS", "")
        # 诊断用：只报是否存在，绝不打印值（GHA 上 Secret 缺失时这里会是 MISSING）
        print(f"[watch] creds: CX_USER={'SET' if user else 'MISSING'}, "
              f"CX_PASS={'SET' if pwd else 'MISSING'}, "
              f"COURSE_URL={'SET' if url else 'MISSING'}", flush=True)
        # GHA runner 网络较慢 + 可能有滑块，30s 容易误判为失败。
        if not ensure_login(page, ctx, base, user, pwd, login_timeout_s=60):
            try:
                cur = page.url.split("?")[0] if not page.is_closed() else "<closed>"
            except Exception:
                cur = "<unknown>"
            print(f"[watch] 登录失败 url={cur}", flush=True)
            if not page.is_closed():
                try:
                    print(f"[watch] 失败现场 title={page.title()!r}", flush=True)
                except Exception:
                    pass
                for sel in ("#phone", "#pwd", "#nc_1_n1z", ".nc_container",
                            ".verify-code", "#numVerCode", "iframe[src*='captcha']"):
                    try:
                        print(f"[watch] 选择器 {sel} 数量={page.locator(sel).count()}",
                              flush=True)
                    except Exception:
                        pass
                try:
                    txt = page.locator("body").inner_text(timeout=3000)
                    print(f"[watch] 页面文本(前300字): {txt[:300]!r}", flush=True)
                except Exception:
                    pass
            browser.close()
            return 1

        if page.is_closed():
            print("[watch] 登录后页面已被关闭，重建 page 继续", flush=True)
            page = _rebind(ctx.new_page())
            page.goto(base, wait_until="domcontentloaded", timeout=45000)
            time.sleep(6)

        page.goto(base, wait_until="domcontentloaded", timeout=45000)
        time.sleep(6)
        print(f"[watch] chapter={cp.chapter_id} 切 cards num={args.card_num}", flush=True)
        switch_card_num(page, args.card_num)
        time.sleep(4)

        oids = enumerate_video_objectids(page)
        print(f"[watch] 视频点 {len(oids)} 个", flush=True)
        if not oids:
            browser.close()
            return 3

        idx = 0
        while time.time() < deadline:
            oid = oids[idx % len(oids)]
            idx += 1
            rounds += 1
            print(f"[watch] 第{rounds}段 目标 {oid[:8]}…", flush=True)
            if not activate_target_point(page, oid):
                print("[watch] 激活失败，切下一个", flush=True)
                continue
            time.sleep(4)

            prev = get_video_state(page, oid)
            if not prev or not prev.get("found"):
                print("[watch] 未绑定到 video 帧，切下一个", flush=True)
                continue
            if prev.get("paused"):
                resume_paused_video(page, oid)

            seg_end = min(time.time() + args.poll, deadline)
            while time.time() < seg_end:
                time.sleep(5)
                cur = get_video_state(page, oid)
                if not cur or not cur.get("found"):
                    break
                delta = (cur.get("currentTime") or 0) - (prev.get("currentTime") or 0)
                if delta > 0:
                    played += delta
                prev = cur
                if cur.get("paused"):
                    resume_paused_video(page, oid)
                dur = cur.get("duration") or 0
                ctv = cur.get("currentTime") or 0
                if cur.get("ended") or (dur and ctv >= dur - 2):
                    print(f"[watch]   本段播完 ct={ctv:.0f}/{dur:.0f}s，切下一段", flush=True)
                    break
                print(f"[watch]   ct={cur.get('currentTime', 0):.1f}"
                      f"/{(cur.get('duration') or 0):.0f}s"
                      f" paused={cur.get('paused')} 累计={played / 60:.2f}min",
                      flush=True)

        keys = ("playingtime", "setlog", "log", "study", "progress")
        hits: dict[str, int] = {}
        for u in reqs:
            low = u.lower()
            for k in keys:
                if k in low:
                    hits[u] = hits.get(u, 0) + 1
                    break
        print("\n[watch] ==== 汇总 ====", flush=True)
        print(f"[watch] 计划 {args.minutes} 分钟，实际累计推进 {played / 60:.2f} 分钟", flush=True)
        print(f"[watch] 上报类请求（路径: 次数）:", flush=True)
        for u, n in sorted(hits.items(), key=lambda x: -x[1])[:12]:
            print(f"    {u[:110]} : {n}", flush=True)
        print(f"[watch] 总请求数 {len(reqs)}", flush=True)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
