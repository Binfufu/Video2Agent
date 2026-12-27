"""Read public Bilibili uploads from the creator's own paginated listing."""
from __future__ import annotations

import json
import re
import time
import unicodedata
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from .config import Config
from .discover import _clean_title, _cover_url, _parse_duration, parse_date_bound
from .util import Video2AgentError, now_iso, sha256_text

_SPACE = "https://space.bilibili.com"
_CST = timezone(timedelta(hours=8))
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
                # Opening the page already fetches page one. Verify its IDs
                # before appending new pages to a partially collected list.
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
    date = datetime.fromtimestamp(ts, tz=_CST)
    return {
        "platform": "bilibili", "video_id": bvid, "url": f"https://www.bilibili.com/video/{bvid}",
        "title": _clean_title(item["title"]), "uploader": _clean_title(item.get("author") or ""),
        "uploader_id": uid, "published_at": date.date().isoformat(), "published_ts": ts,
        "duration_ms": _parse_duration(str(item.get("length") or "")),
        "stats": {"play": item.get("play")}, "cover_url": _cover_url(item.get("pic") or ""),
    }


def _collect(cfg: Config, state: dict[str, Any], *, first_limit: int | None = None,
             filters: dict | None = None) -> None:
    uid = state["uid"]
    items = state["items"]
    seen = {x["video_id"] for x in items}
    deadline = time.monotonic() + 45
    first = state["page"]
    matched = 0
    pages = None
    state.pop("issue", None)
    try:
        pages = _pages(cfg, uid, first)
        for data in pages:
            page = data["page"]
            pn, size, total = (int(page[k]) for k in ("pn", "ps", "count"))
            verify_first = pn == 1 and first > 1
            if ((pn != state["page"] and not verify_first) or size < 1 or total < 0
                    or state["total"] not in (None, total) or state["size"] not in (None, size)):
                state["issue"] = "投稿列表已变化，请不带 cursor 重新获取。"
                break
            rows = data["list"]["vlist"]
            if not isinstance(rows, list):
                raise ValueError("Invalid list")
            new = [_candidate(row, uid) for row in rows]
            ids = [row["video_id"] for row in new]
            if verify_first:
                if ids != [row["video_id"] for row in items[:size]]:
                    state["issue"] = "投稿顺序已变化，请不带 cursor 重新获取。"
                    break
                first = 1
                continue
            # A partial or shifted page must never advance the checkpoint.
            if len(new) != min(size, total - len(items)) or len(set(ids) - seen) != len(new):
                state["issue"] = "公开投稿数量与列表不一致，请稍后重新获取。"
                break
            items.extend(new)
            seen.update(ids)
            state.update(total=total, size=size, collected_at=now_iso())
            if len(seen) == total:
                state["done"] = True
                break
            state["page"] += 1
            # A recent-uploads request need not scan an entire channel. Keep
            # the last page if it is one click away, avoiding a browser restart.
            # A continuation or an unlimited request still batches the full list.
            if first_limit:
                matched += len(_matching(new, filters or {}))
                if matched >= first_limit and (pn + 1) * size < total:
                    break
            if time.monotonic() >= deadline:
                break
        else:
            state["issue"] = "未能读取下一页，请稍后继续。"
    except Video2AgentError as exc:
        state["issue"] = ("请确认浏览器可用后再获取投稿清单。" if exc.code == "E_BROWSER" else
                          "B 站暂未提供投稿列表，请在主页确认访问权限或完成验证后再试。")
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        state["issue"] = "投稿页格式或视频归属有变化，已保留此前成功获取的投稿。"
    except Exception:
        # Browser errors can contain request details. Never return those to a model.
        state["issue"] = "暂时无法读取投稿页，请检查网络和主页访问权限后再试。"
    finally:
        with suppress(Exception):
            pages.close()


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _filters(titles: list[str] | None, after: str | None, before: str | None,
             sort: str, day: str) -> dict[str, Any]:
    if titles is not None and (not isinstance(titles, list) or not 1 <= len(titles) <= 8
                               or any(not isinstance(t, str) or not _fold(t) for t in titles)):
        raise Video2AgentError("E_ARGS", "请提供 1 到 8 个非空的标题关键词。")
    if sort not in ("default", "views", "recent"):
        raise Video2AgentError("E_ARGS", "请按默认顺序、播放量或发布时间排序。")
    if not titles and after is None and before is None and sort == "default":
        return {}

    def date(value: str | None) -> str | None:
        if value is None:
            return None
        # Compare calendar days, not UTC midnight to a Bilibili timestamp.
        # Freeze the reference day so relative ranges do not slip while paging.
        try:
            base = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
            stamp = parse_date_bound(value, now=base)
            if not isinstance(value, str) or stamp is None:
                raise ValueError
            return datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
        except (ValueError, OverflowError, OSError, Video2AgentError) as exc:
            raise Video2AgentError("E_DATE", "请用 2026-10-01 或 7d、2w、3m 这样的日期。") from exc

    start, end = date(after), date(before)
    if start and end and start > end:
        raise Video2AgentError("E_DATE", "开始日期不能晚于结束日期。")
    return dict(titles=sorted({_fold(t) for t in titles or []}), after=start, before=end, sort=sort)


def _matching(items: list[dict], filters: dict) -> list[dict]:
    if not filters:
        return items
    start, end = filters["after"], filters["before"]
    terms = filters["titles"]
    result = []
    for row in items:
        if (start and row["published_at"] < start) or (end and row["published_at"] > end):
            continue
        if terms:
            title = _fold(row["title"])
            if not any(t in title for t in terms):
                continue
        result.append(row)
    return result


def _plays(row: dict) -> int:
    value = str(row.get("stats", {}).get("play"))
    return int(value) if re.fullmatch(r"[0-9]{1,20}", value) else -1


def discover_creator(cfg: Config, creator: str, *, cursor: str | None = None,
                     limit: int | None = None, titles: list[str] | None = None,
                     after: str | None = None, before: str | None = None,
                     sort: str = "default", saved: bool = False) -> dict[str, Any]:
    """One snapshot per UID. Only filter metadata, never start an ingest."""
    uid = creator_uid(creator)
    path = cfg.home / "creator-lists" / f"{uid}.json"
    if limit is not None and (type(limit) is not int or limit < 1):
        raise Video2AgentError("E_ARGS", "条数应为正数。")
    if not isinstance(saved, bool):
        raise Video2AgentError("E_ARGS", "请明确是否只读取已保存的清单。")
    match = re.fullmatch(r"[a-f0-9]{32}:([0-9]{1,10})(?::(\d{4}-\d{2}-\d{2}))?", str(cursor or ""))
    day = (match and match[2]) or datetime.now(tz=_CST).date().isoformat()
    offset = int(match[1]) if match else 0
    filters = _filters(titles, after, before, sort, day)

    def token(position: int, offline: bool) -> str:
        if not offline and not filters:
            return f"{state['id']}:{position}"  # Existing unfiltered cursors.
        scope = [uid, state["id"], len(state["items"]), filters, offline, day, position]
        return f"{sha256_text(json.dumps(scope))[:32]}:{position}:{day}"

    if cursor is not None or saved:
        try:
            state = json.loads(path.read_bytes())
            items = state["items"]
            if (state["uid"] != uid or not isinstance(items, list)
                    or not re.fullmatch(r"[a-f0-9]{32}", state["id"])
                    or state["done"] is not (state["total"] == len(items))
                    or (state["total"] is not None and state["total"] < len(items))
                    or state["page"] < 1 or (items and state["size"] < 1)
                    or len({r["video_id"] for r in items}) != len(items)
                    or any(r["uploader_id"] != uid or not isinstance(r["title"], str)
                           or not isinstance(r["published_ts"], int) or not isinstance(r["published_at"], str)
                           or not isinstance(r.get("stats", {}), dict) for r in items)
                    or (cursor is not None and (not match or token(offset, saved) != cursor))):
                raise ValueError
            matches = _matching(items, filters)
            if offset > len(matches):
                raise ValueError
        except (KeyError, ValueError, OSError, TypeError) as exc:
            if cursor is None:
                raise Video2AgentError("E_NOT_FOUND", "没有可用的已保存清单，请先从主页获取。") from exc
            raise Video2AgentError("E_ARGS", "清单或筛选条件已变化，请不带 cursor 重新查询。") from exc
    else:
        state = dict(uid=uid, id=uuid4().hex, items=[], total=None, size=None, page=1, done=False)
        items = state["items"]
        matches = []
    need_more = limit is None or offset + limit > len(matches)
    ranked = sort != "default"
    retained = False
    if not saved and not state["done"] and (
            ranked or offset == len(matches) or (need_more and not state.get("issue"))):
        _collect(cfg, state, first_limit=limit if cursor is None and not ranked else None, filters=filters)
        # If a fresh lookup failed on page one, keep the last usable snapshot.
        retained = cursor is None and not items and not state["done"] and path.is_file()
        if not retained:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(f".{uuid4().hex}.tmp")
            temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            temp.replace(path)
        matches = _matching(items, filters)
    count = len(matches)
    if ranked:
        # Later pages can displace earlier winners. Do not emit unstable ranks.
        if not state["done"]:
            matches = []
        else:
            matches.sort(key=lambda r: (-_plays(r) if sort == "views" else 0, -r["published_ts"], r["video_id"]))
    selected = matches[offset:offset + limit] if limit else matches[offset:]
    end = offset + len(selected)
    exhausted = end == len(matches)
    complete = state["done"] and exhausted
    result = dict(ok=True, platform="bilibili", creator=uid, query=f"UID {uid}", total=state["total"],
                  collected=len(items), offset=offset, candidates=selected, complete=complete,
                  next_cursor=None if complete else token(end, saved))
    if filters or saved:
        captured = state.get("collected_at")
        source = "collection"
        if not captured and (items or state["done"]):
            captured = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
            source = "file_modified"
        result.update(matched=count, filters=filters, saved=saved, listing_complete=state["done"],
                      collected_at=captured, collected_at_source=source if captured else None)
    if state.get("issue") and exhausted:
        result.update(blocked=True, message=state["issue"])
    if retained:
        result.update(next_cursor=None, message=state["issue"] + " 已保留原清单，请稍后从头重试。")
    if ranked and not state["done"]:
        result["ranking_pending"] = True
    if not complete and saved and exhausted:
        result.update(next_cursor=None, resume_cursor=token(end, False),
                      message="只读取了已保存的部分清单。继续获取须联网，并沿用原筛选条件。")
    return result
