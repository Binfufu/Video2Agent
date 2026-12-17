"""Read public Bilibili uploads from the creator's own paginated listing."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from .config import Config
from .discover import _clean_title, _cover_url, _parse_duration
from .util import Video2AgentError

_SPACE = "https://space.bilibili.com"
_LIST = "https://api.bilibili.com/x/space/wbi/arc/search"
_UID = re.compile(r"https?://space\.bilibili\.com/([1-9][0-9]{0,18})(?:/(?:upload/video|video)?/?)?", re.I)


def creator_uid(value: str) -> str:
    raw = value.strip()
    if re.fullmatch(r"[1-9][0-9]{0,18}", raw):
        return raw
    if raw.lower().startswith(("https://", "http://")):
        raw = re.split(r"[?#]", raw, 1)[0]
    match = _UID.fullmatch(raw)
    if not match:
        raise Video2AgentError("E_ARGS", "请提供 B 站个人主页链接或数字 UID。")
    return match[1]


def _pages(cfg: Config, uid: str, first: int):
    # Only the fixed Bilibili origin receives the existing Bilibili login.
    from .browser import _playwright
    from .captions import cookie_path, load_netscape_cookies

    try:
        playwright = _playwright()
    except Video2AgentError as exc:
        raise Video2AgentError("E_BROWSER", "请先为 Video2Agent 启用浏览器支持，再获取投稿清单。") from exc
    with playwright() as pw:
        for channel in ("msedge", "chrome", None):
            try:
                browser = pw.chromium.launch(channel=channel, headless=True)
                break
            except Exception:
                continue
        else:
            raise Video2AgentError("E_BROWSER", "找不到可用的浏览器。请安装 Edge 或 Chrome。")
        try:
            ctx = browser.new_context()
            jar = load_netscape_cookies(cookie_path(cfg))
            ctx.add_cookies([{"domain": ".bilibili.com", "path": "/", "name": k, "value": v, "secure": True}
                             for k, v in jar.items() if k in {"SESSDATA", "bili_jct", "DedeUserID", "buvid3", "buvid4"}])
            page = ctx.new_page()
            page.set_default_timeout(12000)

            def listing(response):
                return response.url.partition("?")[0] == _LIST

            with page.expect_response(listing) as pending:
                page.goto(f"{_SPACE}/{uid}/upload/video", wait_until="domcontentloaded")
            number = 1
            while True:
                response = pending.value
                if response.status != 200:
                    raise Video2AgentError("E_CREATOR_ACCESS", "B 站暂未提供投稿列表，请确认登录和访问权限后再试。")
                payload = response.json()
                if payload.get("code") != 0:
                    raise Video2AgentError("E_CREATOR_ACCESS", "B 站暂未提供投稿列表，请在主页确认访问权限或完成验证后再试。")
                if number >= first:
                    yield payload["data"]
                with page.expect_response(listing) as pending:
                    if number == 1 and first > 2:
                        jump = page.locator('input[aria-label="输入要跳转的页码"]')
                        jump.fill(str(first))
                        jump.press("Enter")
                        number = first
                    else:
                        page.locator('button[aria-label="下一页"]').click()
                        number += 1
        finally:
            browser.close()


def _candidate(item: dict[str, Any], uid: str) -> dict[str, Any]:
    bvid = str(item["bvid"])
    if not re.fullmatch(r"BV[A-Za-z0-9]{10}", bvid) or str(item["mid"]) != uid:
        raise ValueError("Unexpected upload")
    ts = int(item["created"])
    date = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
    return {
        "platform": "bilibili", "video_id": bvid, "url": f"https://www.bilibili.com/video/{bvid}",
        "title": _clean_title(item["title"]), "uploader": _clean_title(item.get("author") or ""),
        "uploader_id": uid, "published_at": date.date().isoformat(), "published_ts": ts,
        "duration_ms": _parse_duration(str(item.get("length") or "")),
        "stats": {"play": item.get("play")}, "cover_url": _cover_url(item.get("pic") or ""),
    }


def _collect(cfg: Config, state: dict[str, Any]) -> None:
    uid = state["uid"]
    items = state["items"]
    seen = {x["video_id"] for x in items}
    deadline = time.monotonic() + 45
    pages = _pages(cfg, uid, state["page"])
    state.pop("issue", None)
    try:
        for data in pages:
            page = data["page"]
            pn, size, total = (int(page[k]) for k in ("pn", "ps", "count"))
            if (pn != state["page"] or size < 1 or total < 0
                    or state["total"] not in (None, total) or state["size"] not in (None, size)):
                state["issue"] = "投稿列表已变化，请不带 cursor 重新获取。"
                break
            state.update(total=total, size=size)
            rows = data["list"]["vlist"]
            if not isinstance(rows, list):
                raise ValueError("Invalid list")
            new = [_candidate(row, uid) for row in rows]
            before = len(seen)
            for row in new:
                if row["video_id"] not in seen:
                    items.append(row)
                    seen.add(row["video_id"])
            if len(seen) == total:
                state["done"] = True
                break
            if len(seen) == before or pn * size >= total or len(seen) > total:
                state["issue"] = "公开投稿数量与列表不一致，请稍后重新获取。"
                break
            state["page"] += 1
            if time.monotonic() >= deadline:
                break
    except Video2AgentError as exc:
        state["issue"] = str(exc)
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        state["issue"] = "投稿页格式或视频归属有变化，已保留此前成功获取的投稿。"
    except Exception:
        # Browser errors can contain request details. Never return those to a model.
        state["issue"] = "暂时无法读取投稿页，请检查网络和主页访问权限后再试。"
    finally:
        pages.close()


def discover_creator(cfg: Config, creator: str, *, cursor: str | None = None,
                     limit: int | None = None) -> dict[str, Any]:
    """One metadata snapshot per UID. Paging a snapshot never starts an ingest."""
    uid = creator_uid(creator)
    path = cfg.home / "creator-lists" / f"{uid}.json"
    offset = 0
    if limit is not None and limit < 1:
        raise Video2AgentError("E_ARGS", "条数应为正数。")
    if cursor is not None:
        match = re.fullmatch(r"([a-f0-9]{32}):([0-9]{1,10})", cursor)
        try:
            state = json.loads(path.read_bytes())
            if not match or state["id"] != match[1] or state["uid"] != uid:
                raise ValueError
            offset = int(match[2])
            if offset > len(state["items"]):
                raise ValueError
        except (KeyError, ValueError, OSError, TypeError) as exc:
            raise Video2AgentError("E_ARGS", "清单已更新或续查位置无效，请不带 cursor 重新获取。") from exc
    else:
        state = dict(uid=uid, id=uuid4().hex, items=[], total=None, size=None, page=1, done=False)
    items = state["items"]
    if offset == len(items) and not state["done"]:
        _collect(cfg, state)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f".{uuid4().hex}.tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
    selected = items[offset:offset + limit] if limit else items[offset:]
    end = offset + len(selected)
    complete = state["done"] and end == len(items)
    result = dict(ok=True, platform="bilibili", creator=uid, query=f"UID {uid}", total=state["total"],
                  collected=len(items), offset=offset, candidates=selected, complete=complete,
                  next_cursor=None if complete else f"{state['id']}:{end}")
    if state.get("issue") and end == len(items):
        result.update(blocked=True, message=state["issue"])
    return result
