"""车媒视频源:汽车之家 / 易车按车系列视频,下载前把视频页换成播放直链。

素材池的视频源优先级是 官网 → 品牌官方号 → 发布会回放 → **车媒** → 关键词搜索兜底。
车媒的视频按车系归档,不会配错车;但画面上一般有站点角标、常有主持人出镜,
所以不算官方(`official=False`),排在官方源后面,照常过第三方的水印复核和口播过滤。

- **汽车之家**:车系视频页 `car.autohome.com.cn/video/series-<id>-<分类>.html` 直连可抓。
  分类按「广告(厂家投放的宣传片)→ 到店实拍 → 原创」取。视频页(编辑原创
  `v.autohome.com.cn/v-*.html`、车家号 `chejiahao.autohome.com.cn/info/*`)里有
  videoId,播放器接口 `p-vp.autohome.com.cn/api/gmi` 给 mp4。直链带时效签名,
  所以源里存视频页,每次下载前现换(`playable`)。
- **易车**:车系视频页 `car.yiche.com/<slug>/shipin/` 对脚本回腾讯验证码,只走浏览器
  兜底(和易车图库同一个登录态,人工 `browser_unblock` 过一次);播放页
  `vc.yiche.com/vplay/<id>.html` 直连可抓,schema.org VideoObject 里有 mp4 直链。
- **懂车帝**:全站要登录(和懂车帝图库同一份登录态)。车系视频页
  `www.dongchedi.com/auto/series/<id>/video[-<分类>]` 带登录 cookie 直连可抓。换代车型
  (腾势N8)新老款共用一个车系,「新车」分类里还是老款上市那批,所以全部 + 评测 + 新车 +
  导购几页合起来、**按发布时间取最新的**,新款上市后自然排到前面。播放地址要页面里的签名接口现换,这里**不调那个接口**:用浏览器
  带登录态打开视频页,让页面自己取流,听它请求的媒体地址(`browser_fetch.capture_media`)。
  开一次浏览器十几秒,换到的直链在进程里缓存一会儿,同一条切多段不用反复开。

解析不出来一律当没结果,站点改版只是少一路。
"""
from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
from dataclasses import dataclass

from . import browser_fetch, cooldown, official, platform_video, webassets

log = logging.getLogger(__name__)

#: 每个站最多收几条(按分类顺序取满即止)
PER_SITE = 6

AUTOHOME_REFERER = "https://www.autohome.com.cn/"
AUTOHOME_LIST = "https://car.autohome.com.cn/video/series-{series}-{cat}.html"
#: 车系视频分类:代号 → 标签。广告是厂家投放的宣传片,主体多人少,排最前
AUTOHOME_CATEGORIES: tuple[tuple[str, str], ...] = (("14", "广告"), ("2", "到店实拍"),
                                                    ("1", "原创"))
AUTOHOME_PLAY_API = "https://p-vp.autohome.com.cn/api/gmi?mid={mid}&useragent=Android&ft=mp4"
_AUTOHOME_VIDEO_RE = re.compile(
    r"^https?://(?:v\.autohome\.com\.cn/v-\d+\.html|chejiahao\.autohome\.com\.cn/info/\d+)")
_AUTOHOME_ITEM_RE = re.compile(
    r'<li>\s*<div class="videocont-img">(.*?)</li>', re.S)
_HREF_RE = re.compile(r'href="([^"#]+)')
_DURATION_RE = re.compile(r'img-time">([\d:]+)<')
_TITLE_RE = re.compile(r'videocont-text">\s*<a[^>]*>([^<]+)</a>')
_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_AUTOHOME_MID_RE = re.compile(r'"videoId"\s*:\s*"([0-9A-F]{32})"')

YICHE_REFERER = "https://car.yiche.com/"
YICHE_LIST = "https://car.yiche.com/{slug}/shipin/"
_YICHE_VPLAY_RE = re.compile(r"^https?://vc\.yiche\.com/vplay/\d+\.html")
_YICHE_LINK_RE = re.compile(
    r'<a[^>]+href="((?:https?:)?//vc\.yiche\.com/vplay/(\d+)\.html)[^"]*"([^>]*)>(.*?)</a>', re.S)
_LD_JSON_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)

DCD_REFERER = "https://www.dongchedi.com/"
DCD_LIST = "https://www.dongchedi.com/auto/series/{series}/video{cat}"
#: 车系视频页:后缀 → 标签。空后缀是全部视频(按时间倒序);几页合起来按发布时间排
DCD_CATEGORIES: tuple[tuple[str, str], ...] = (("", "全部"), ("-evaluating", "评测"),
                                               ("-newcar", "新车"), ("-guide", "导购"))
#: 太短的多是带话题标签的随手拍,不要
DCD_MIN_SECONDS = 40.0
DCD_VIDEO = "https://www.dongchedi.com/video/{gid}"
_DCD_VIDEO_RE = re.compile(r"^https?://www\.dongchedi\.com/video/(\d+)")
#: 页面自己请求的媒体流(字节的视频 CDN)
DCD_MEDIA_PATTERN = r"dcarvod\.com/|/video/tos/"
#: 换到的直链在进程里留多久(秒);签名一般几小时才过期
DCD_PLAY_TTL = 20 * 60

#: 播放接口被风控的冷却键(`cooldown`)
COOLDOWN_KEY = "carmedia.{site}"
COOLDOWN_SECONDS = 3600


@dataclass
class Playable:
    """下载用的直链,以及从页面里顺手拿到的元数据。"""
    url: str
    referer: str
    title: str = ""
    duration: float = 0.0


_dcd_play_cache: dict[str, tuple[float, Playable]] = {}
_dcd_play_lock = threading.Lock()


def site_of(url: str) -> str:
    """车媒视频页属于哪个站;不是车媒视频页返回空。"""
    if _AUTOHOME_VIDEO_RE.match(url or ""):
        return "autohome"
    if _YICHE_VPLAY_RE.match(url or ""):
        return "yiche"
    if _DCD_VIDEO_RE.match(url or ""):
        return "dongchedi"
    return ""


def _seconds(clock: str) -> float:
    """'08:16' / '1:02:03' → 秒。"""
    total = 0.0
    for part in clock.split(":"):
        if not part.isdigit():
            return 0.0
        total = total * 60 + int(part)
    return total


def _iso_seconds(text: str) -> float:
    """ISO 8601 时长 'PT5M10S' → 秒。"""
    m = re.fullmatch(r"P(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", (text or "").strip())
    if not m:
        return 0.0
    h, mi, s = (int(x or 0) for x in m.groups())
    return float(h * 3600 + mi * 60 + s)


def _https(url: str) -> str:
    url = html.unescape(url.strip())
    if url.startswith("//"):
        return "https:" + url
    return "https://" + url.split("://", 1)[1] if url.startswith("http://") else url


# --------------------------------------------------------------------------
# 汽车之家
# --------------------------------------------------------------------------
def parse_autohome_list(body: str, label: str = "") -> list[platform_video.PlatformHit]:
    """车系视频列表页 → 视频(视频页地址、标题、时长)。只认编辑原创和车家号的视频页。"""
    out: list[platform_video.PlatformHit] = []
    for block in _AUTOHOME_ITEM_RE.findall(body):
        href = _HREF_RE.search(block)
        if not href:
            continue
        url = _https(href.group(1))
        if not _AUTOHOME_VIDEO_RE.match(url):
            continue
        title = _TITLE_RE.search(block)
        dur = _DURATION_RE.search(block)
        out.append(platform_video.PlatformHit(
            platform="autohome", url=url,
            title=html.unescape(title.group(1)).strip() if title else "",
            uploader=f"汽车之家·{label}" if label else "汽车之家",
            duration=_seconds(dur.group(1)) if dur else 0.0,
            extra={"category": label}))
    return out


def autohome_videos(subject: str, *, limit: int = PER_SITE,
                    errors: list[str] | None = None) -> list[platform_video.PlatformHit]:
    """汽车之家这台车的车系视频,按分类顺序(广告 → 到店实拍 → 原创)取满 `limit` 条。"""
    try:
        cooldown.check(COOLDOWN_KEY.format(site="autohome"))
        series = official.find_autohome_series(subject, errors)
    except cooldown.Cooling as exc:
        if errors is not None:
            errors.append(f"汽车之家视频冷却中:{exc}")
        return []
    if not series:
        if errors is not None:
            errors.append(f"汽车之家没找到「{subject}」的车系,汽车之家视频这次跳过")
        return []
    out: list[platform_video.PlatformHit] = []
    seen: set[str] = set()
    for cat, label in AUTOHOME_CATEGORIES:
        if len(out) >= limit:
            break
        page = AUTOHOME_LIST.format(series=series, cat=cat)
        try:
            body = webassets._http_text(page, referer=AUTOHOME_REFERER)
        except Exception as exc:  # noqa: BLE001 - 一个分类打不开只是少几条
            if errors is not None:
                errors.append(f"汽车之家视频列表({label})打不开:{str(exc)[:80]}")
            continue
        for hit in parse_autohome_list(body, label):
            if hit.url in seen:
                continue
            seen.add(hit.url)
            out.append(hit)
            if len(out) >= limit:
                break
    return out


def autohome_mid(body: str) -> str:
    """视频页里的 videoId。编辑原创页取 `videoContent.videoId`;车家号页的推荐列表里
    也带 videoId,正文那条排在最前。"""
    m = _NEXT_DATA_RE.search(body)
    if m:
        try:
            props = json.loads(m.group(1))["props"]["pageProps"]
            mid = (props.get("videoContent") or {}).get("videoId") or ""
            if mid:
                return str(mid)
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
    first = _AUTOHOME_MID_RE.search(body)
    return first.group(1) if first else ""


def parse_autohome_play(payload: dict) -> Playable | None:
    """播放接口 → 清晰度最高的 mp4。"""
    copies = [c for c in payload.get("copies") or []
              if isinstance(c, dict) and c.get("playurl")]
    if not copies:
        return None
    best = max(copies, key=lambda c: int(c.get("quality") or 0))
    return Playable(url=_https(str(best["playurl"])), referer="https://v.autohome.com.cn/",
                    duration=float(payload.get("duration") or 0.0))


def _autohome_playable(page_url: str) -> Playable:
    body = webassets._http_text(page_url, referer=AUTOHOME_REFERER)
    mid = autohome_mid(body)
    if not mid:
        raise platform_video.PlatformError(f"汽车之家视频页里没找到 videoId({page_url[:60]})")
    raw = webassets._http_text(AUTOHOME_PLAY_API.format(mid=mid), referer="https://v.autohome.com.cn/")
    try:
        got = parse_autohome_play(json.loads(raw))
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise platform_video.PlatformError(f"汽车之家播放接口返回的不是 JSON:{raw[:80]}") from exc
    if got is None:
        raise platform_video.PlatformError(f"汽车之家播放接口没给播放地址(mid={mid})")
    return got


# --------------------------------------------------------------------------
# 易车
# --------------------------------------------------------------------------
def parse_yiche_list(body: str) -> list[platform_video.PlatformHit]:
    """车系视频页 → 播放页地址和标题(标题取 title 属性,没有就取链接文字)。"""
    out: list[platform_video.PlatformHit] = []
    seen: set[str] = set()
    for _href, vid, attrs, inner in _YICHE_LINK_RE.findall(body):
        url = f"https://vc.yiche.com/vplay/{vid}.html"
        attr_title = re.search(r'title="([^"]+)"', attrs)
        title = attr_title.group(1) if attr_title else re.sub(r"<[^>]+>", " ", inner)
        title = re.sub(r"\s+", " ", html.unescape(title)).strip()
        if url in seen:
            # 同一条常有图片链接 + 文字链接两个 <a>,后一个才有标题
            for h in out:
                if h.url == url and not h.title and title:
                    h.title = title
            continue
        seen.add(url)
        out.append(platform_video.PlatformHit(platform="yiche", url=url, title=title,
                                              uploader="易车"))
    return out


def yiche_videos(subject: str, *, limit: int = PER_SITE,
                 errors: list[str] | None = None) -> list[platform_video.PlatformHit]:
    """易车车系视频页里的视频。车系页要过验证码,走浏览器兜底;没过就报一句、返回空。"""
    slug = official.find_yiche_series(subject)
    if not slug:
        if errors is not None:
            errors.append(f"易车没找到「{subject}」的车系页,易车视频这次跳过")
        return []
    page = YICHE_LIST.format(slug=slug)
    try:
        body = browser_fetch.fetch(page, referer=YICHE_REFERER, as_text=True)
    except browser_fetch.BrowserBlocked as exc:
        if errors is not None:
            errors.append(f"易车视频要过验证码:python -m scripts.browser_unblock "
                          f"{YICHE_REFERER}({exc})")
        return []
    except browser_fetch.BrowserFetchError as exc:
        if errors is not None:
            errors.append(f"易车视频页打不开({page}):{str(exc)[:100]}")
        return []
    # 页面里没出现这台车的名字(跳到了别的车系)就不要,免得把别的车的视频收进来
    if official._norm(subject) not in official._norm(str(body)):
        return []
    return parse_yiche_list(str(body))[:limit]


def parse_yiche_play(body: str) -> Playable | None:
    """播放页里 schema.org VideoObject 的 mp4 直链、标题和时长。"""
    for raw in _LD_JSON_RE.findall(body):
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        for node in data if isinstance(data, list) else [data]:
            if not isinstance(node, dict) or node.get("@type") != "VideoObject":
                continue
            url = str(node.get("contentUrl") or "")
            if url:
                return Playable(url=_https(url), referer="https://vc.yiche.com/",
                                title=html.unescape(str(node.get("name") or "")).strip(),
                                duration=_iso_seconds(str(node.get("duration") or "")))
    return None


def _yiche_playable(page_url: str) -> Playable:
    body = webassets._http_text(page_url, referer="https://vc.yiche.com/")
    got = parse_yiche_play(body)
    if got is None:
        raise platform_video.PlatformError(f"易车播放页里没找到视频地址({page_url[:60]})")
    return got


# --------------------------------------------------------------------------
# 懂车帝
# --------------------------------------------------------------------------
def parse_dongchedi_list(body: str, series: str,
                         label: str = "") -> list[platform_video.PlatformHit]:
    """车系视频页 → 视频(视频页地址、标题、作者、时长)。页面不是这个车系的
    (没登录被跳走、车系改了号)返回空,免得收进别的车的视频。"""
    m = _NEXT_DATA_RE.search(body)
    if not m:
        return []
    try:
        props = json.loads(m.group(1))["props"]["pageProps"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return []
    if str(props.get("seriesId") or "") != str(series):
        return []
    out: list[platform_video.PlatformHit] = []
    for item in (props.get("pgcData") or {}).get("news") or []:
        if not isinstance(item, dict) or not item.get("has_video"):
            continue
        gid = str(item.get("unique_id_str") or "")
        info = item.get("video_info") or {}
        if not gid.isdigit() or not isinstance(info, dict):
            continue
        author = str((item.get("user_info") or {}).get("name") or "").strip()
        out.append(platform_video.PlatformHit(
            platform="dongchedi", url=DCD_VIDEO.format(gid=gid),
            title=html.unescape(str(item.get("title") or "")).strip(),
            uploader=f"懂车帝·{author}" if author else "懂车帝",
            duration=float(info.get("video_duration") or 0.0),
            extra={"category": label, "published": int(item.get("publish_time") or 0)}))
    return out


def dongchedi_videos(subject: str, *, limit: int = PER_SITE,
                     errors: list[str] | None = None) -> list[platform_video.PlatformHit]:
    """懂车帝这台车的车系视频:几页合起来,去重、去掉太短的,按发布时间取最新的 `limit` 条。
    没登录跳过。"""
    import httpx

    cookies = official.dongchedi_cookies()
    if not cookies.get(official.DCD_LOGIN_COOKIE):
        if errors is not None:
            errors.append("懂车帝视频要登录(素材库页「登录懂车帝」),这次跳过")
        return []
    try:
        cooldown.check(COOLDOWN_KEY.format(site="dongchedi"))
    except cooldown.Cooling as exc:
        if errors is not None:
            errors.append(f"懂车帝视频冷却中:{exc}")
        return []
    series = official.find_dongchedi_series(subject)
    if not series:
        if errors is not None:
            errors.append(f"懂车帝没找到「{subject}」的车系,懂车帝视频这次跳过")
        return []
    pool: list[platform_video.PlatformHit] = []
    headers = {"User-Agent": webassets.BROWSER_UA, "Referer": DCD_REFERER}
    with httpx.Client(headers=headers, cookies=cookies, timeout=20,
                      follow_redirects=True) as client:
        for cat, label in DCD_CATEGORIES:
            page = DCD_LIST.format(series=series, cat=cat)
            try:
                body = client.get(page).text
            except Exception as exc:  # noqa: BLE001 - 一个分类打不开只是少几条
                if errors is not None:
                    errors.append(f"懂车帝视频列表({label})打不开:{str(exc)[:80]}")
                continue
            pool += parse_dongchedi_list(body, series, label)
    return newest_first(pool, limit)


def newest_first(hits: list[platform_video.PlatformHit],
                 limit: int) -> list[platform_video.PlatformHit]:
    """去重(同一条、同标题的重复投稿)、去掉太短的,按发布时间倒序取 `limit` 条。
    同一条在几页里都有时,标签留它第一次出现的那页(全部页排最前,所以分类页的标签
    只在全部页没收到它时才留下)。"""
    seen_url: set[str] = set()
    seen_title: set[str] = set()
    kept: list[platform_video.PlatformHit] = []
    for hit in hits:
        title = official._norm(hit.title)
        if hit.url in seen_url or (title and title in seen_title):
            continue
        seen_url.add(hit.url)
        if title:
            seen_title.add(title)
        if hit.duration and hit.duration < DCD_MIN_SECONDS:
            continue
        kept.append(hit)
    kept.sort(key=lambda h: int(h.extra.get("published") or 0), reverse=True)
    return kept[:limit]


def _dongchedi_playable(page_url: str) -> Playable:
    """浏览器带登录态打开视频页,听页面自己请求的媒体地址。换到的直链缓存一会儿。"""
    with _dcd_play_lock:
        cached = _dcd_play_cache.get(page_url)
        if cached and time.time() - cached[0] < DCD_PLAY_TTL:
            return cached[1]
    cookies = official.dongchedi_cookies()
    if not cookies.get(official.DCD_LOGIN_COOKIE):
        raise platform_video.PlatformError("懂车帝视频要登录:素材库页点「登录懂车帝」")
    jar = [{"name": k, "value": v, "domain": ".dongchedi.com", "path": "/"}
           for k, v in cookies.items()]
    try:
        url = browser_fetch.capture_media(page_url, DCD_MEDIA_PATTERN, cookies=jar)
    except browser_fetch.BrowserFetchError as exc:
        raise platform_video.PlatformError(f"懂车帝视频页打不开({page_url[:60]}):"
                                           f"{str(exc)[:120]}") from exc
    if not url:
        raise platform_video.PlatformError(f"懂车帝视频页没开始取流({page_url[:60]})")
    got = Playable(url=url, referer=DCD_REFERER)
    with _dcd_play_lock:
        _dcd_play_cache[page_url] = (time.time(), got)
    return got


# --------------------------------------------------------------------------
# 对外
# --------------------------------------------------------------------------
def videos(subject: str, *, errors: list[str] | None = None,
           limit: int = PER_SITE) -> list[platform_video.PlatformHit]:
    """三个站的车系视频:汽车之家、懂车帝、易车。"""
    out: list[platform_video.PlatformHit] = []
    for name, fn in (("汽车之家", autohome_videos), ("懂车帝", dongchedi_videos),
                     ("易车", yiche_videos)):
        try:
            out += fn(subject, limit=limit, errors=errors)
        except Exception as exc:  # noqa: BLE001 - 一个站坏了只是少一路
            if errors is not None:
                errors.append(f"{name}视频查找失败:{str(exc)[:120]}")
    return out


def playable(page_url: str) -> Playable:
    """车媒视频页 → 当下可下载的直链。不是车媒视频页、或解析失败抛 PlatformError。"""
    site = site_of(page_url)
    if not site:
        raise platform_video.PlatformError(f"不是车媒视频页:{page_url[:60]}")
    key = COOLDOWN_KEY.format(site=site)
    try:
        cooldown.check(key)
    except cooldown.Cooling as exc:
        raise platform_video.PlatformError(f"{site} 视频冷却中:{exc}") from exc
    try:
        resolve = {"autohome": _autohome_playable, "yiche": _yiche_playable,
                   "dongchedi": _dongchedi_playable}[site]
        return resolve(page_url)
    except platform_video.PlatformError:
        raise
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if any(sig in text for sig in ("HTTP 403", "HTTP 429", "HTTP 412")):
            cooldown.trip(key, COOLDOWN_SECONDS, f"{site} 视频页被拦:{text[:80]}")
        raise platform_video.PlatformError(f"{site} 视频解析失败({page_url[:60]}):"
                                           f"{text[:160]}") from exc


def is_carmedia(url: str) -> bool:
    return bool(site_of(url))
