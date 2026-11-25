"""车媒视频源(汽车之家 / 懂车帝 / 易车)的解析,以及找源时排在官方之后、关键词搜索之前。"""
from __future__ import annotations

import json

import pytest

from app import config
from app.pipeline import library as lib_mod
from app.pipeline.library import Library
from app.pipeline.library.model import MAX_CARMEDIA_SOURCES, ROUNDUP_MAX_SOURCES
from app.providers import carmedia_video as cm
from app.providers import official, platform_video

AUTOHOME_LIST = """
<ul>
<li>
  <div class="videocont-img">
    <a href="https://v.autohome.com.cn/v-2261107.html#pvareaid=2042227" target="_blank">
      <img src="x.png"/></a>
    <i class="img-time">08:16</i>
  </div>
  <div class="videocont-text">
    <a href="https://v.autohome.com.cn/v-2261107.html#pvareaid=2042227">腾势N8 到店实拍</a>
  </div>
</li>
<li>
  <div class="videocont-img">
    <a href="https://chejiahao.autohome.com.cn/info/26942349#pvareaid=6834132"><img/></a>
    <i class="img-time">1:02:03</i>
  </div>
  <div class="videocont-text">
    <a href="https://chejiahao.autohome.com.cn/info/26942349">腾势N8 交付探访 &amp; 实拍</a>
  </div>
</li>
<li>
  <div class="videocont-img"><a href="https://www.autohome.com.cn/7179/">车系页</a></div>
</li>
</ul>
"""


def test_parse_autohome_list_keeps_video_pages_only():
    hits = cm.parse_autohome_list(AUTOHOME_LIST, "到店实拍")
    assert [h.url for h in hits] == ["https://v.autohome.com.cn/v-2261107.html",
                                     "https://chejiahao.autohome.com.cn/info/26942349"]
    assert hits[0].duration == 496 and hits[1].duration == 3723
    assert hits[1].title == "腾势N8 交付探访 & 实拍"
    assert hits[0].platform == "autohome" and hits[0].uploader == "汽车之家·到店实拍"
    assert not any(h.official for h in hits)


def test_autohome_mid_prefers_page_video_over_recommendations():
    props = {"videoContent": {"videoId": "F586677EDD434E906F15C4841F4F2CE2"}}
    body = ('"videoId":"1BF72F85BE178EFA6F15C4841F4F2CE2"'
            f'<script id="__NEXT_DATA__" type="application/json">'
            f'{json.dumps({"props": {"pageProps": props}})}</script>')
    assert cm.autohome_mid(body) == "F586677EDD434E906F15C4841F4F2CE2"
    # 车家号页没有 videoContent:正文那条在最前
    cjh = '"newKeyWords":"x","videoId":"1D26D37338A392656F15C4841F4F2CE2" ... "videoId":"F0"'
    assert cm.autohome_mid(cjh) == "1D26D37338A392656F15C4841F4F2CE2"


def test_parse_autohome_play_picks_highest_quality():
    got = cm.parse_autohome_play({"duration": 66, "copies": [
        {"playurl": "http://a/x-100.mp4?key=1", "quality": 100},
        {"playurl": "https://a/x-300.mp4?key=3", "quality": 300},
        {"playurl": "", "quality": 900},
    ]})
    assert got is not None and got.url == "https://a/x-300.mp4?key=3" and got.duration == 66
    assert cm.parse_autohome_play({"copies": []}) is None


def test_parse_yiche_list_and_play():
    body = ('<a href="//vc.yiche.com/vplay/14394781.html"><img/></a>'
            '<a href="//vc.yiche.com/vplay/14394781.html" title="小米YU7 静态实拍">x</a>'
            '<a href="https://vc.yiche.com/vplay/14394788.html">小米YU7 <b>试驾</b></a>')
    hits = cm.parse_yiche_list(body)
    assert [h.url for h in hits] == ["https://vc.yiche.com/vplay/14394781.html",
                                     "https://vc.yiche.com/vplay/14394788.html"]
    assert hits[0].title == "小米YU7 静态实拍" and hits[1].title == "小米YU7 试驾"
    page = ('<script type="application/ld+json">{"@type": "VideoObject", "name": "A&amp;B",'
            '"duration": "PT5M10S", "contentUrl": "https://qvod.yiche.com/v.mp4?a=1&amp;b=2"}'
            '</script>')
    got = cm.parse_yiche_play(page)
    assert got is not None
    assert got.url == "https://qvod.yiche.com/v.mp4?a=1&b=2"
    assert got.title == "A&B" and got.duration == 310


def test_site_of():
    assert cm.site_of("https://v.autohome.com.cn/v-1.html") == "autohome"
    assert cm.site_of("https://chejiahao.autohome.com.cn/info/2") == "autohome"
    assert cm.site_of("https://vc.yiche.com/vplay/3.html") == "yiche"
    assert cm.site_of("https://www.bilibili.com/video/BV1") == ""


def test_download_resolves_carmedia_page_to_direct_url(monkeypatch):
    monkeypatch.setattr(cm, "playable", lambda url: cm.Playable(
        url="https://cdn.autohome.com.cn/x.mp4", referer="https://v.autohome.com.cn/",
        title="页面标题", duration=66.0))
    seen = {}

    def fake_extract(url, *, flat=False, referer=""):
        seen.update(url=url, referer=referer)
        return {"title": "x-300", "duration": None}

    monkeypatch.setattr(platform_video, "_ytdlp_extract", fake_extract)
    info = platform_video.probe("https://v.autohome.com.cn/v-1.html")
    assert seen == {"url": "https://cdn.autohome.com.cn/x.mp4",
                    "referer": "https://v.autohome.com.cn/"}
    assert info["title"] == "页面标题" and info["duration"] == 66.0
    # 别的平台原样走
    platform_video.probe("https://www.bilibili.com/video/BV1xx411c7mD")
    assert seen["url"] == "https://www.bilibili.com/video/BV1xx411c7mD" and not seen["referer"]


# --------------------------------------------------------------------------
# 找源顺序
# --------------------------------------------------------------------------
H = platform_video.PlatformHit


def _patch_official(monkeypatch, n_official: int):
    off = [H("bilibili", f"https://www.bilibili.com/video/BVoff{n}", f"小米YU7 宣传片{n}",
             uploader="小米汽车", duration=60, official=True) for n in range(n_official)]
    monkeypatch.setattr(official, "bilibili_official", lambda *a, **k: list(off))
    monkeypatch.setattr(official, "platform_official", lambda *a, **k: [])
    monkeypatch.setattr(official, "launch_replays", lambda *a, **k: [])
    monkeypatch.setattr(official, "launch_pages", lambda *a, **k: [])
    monkeypatch.setattr(platform_video, "is_official", lambda h, *a, **k: h.official)
    monkeypatch.setattr(config, "MEDIA_PLATFORMS", ["bilibili"])


def _media(n: int) -> list[platform_video.PlatformHit]:
    return [H("autohome", f"https://v.autohome.com.cn/v-{n0}.html", f"小米YU7 到店实拍{n0}",
              uploader="汽车之家·到店实拍", duration=300) for n0 in range(n)]


def test_carmedia_has_own_quota_even_when_official_is_full(monkeypatch):
    _patch_official(monkeypatch, 12)
    monkeypatch.setattr(cm, "videos", lambda *a, **k: _media(8))
    monkeypatch.setattr(platform_video, "search", lambda q, **k: [])
    lib = Library(subject="小米YU7")
    lib_mod.discover(lib, ["小米汽车"], [])
    media = [s for s in lib.sources if s.platform == "autohome"]
    assert len(media) == MAX_CARMEDIA_SOURCES
    # 官方的排在车媒前面
    assert all(s.official for s in lib.sources[:lib_mod.MAX_OFFICIAL_SOURCES])


def test_roundup_pool_still_gets_carmedia_when_official_fills_it(monkeypatch):
    _patch_official(monkeypatch, 12)
    monkeypatch.setattr(cm, "videos", lambda *a, **k: _media(5))
    monkeypatch.setattr(platform_video, "search", lambda q, **k: [])
    lib = Library(subject="小米YU7")
    lib_mod.discover(lib, ["小米汽车"], [], max_sources=ROUNDUP_MAX_SOURCES)
    assert sum(1 for s in lib.sources if s.platform == "autohome") == ROUNDUP_MAX_SOURCES


def test_keyword_search_fills_third_party_slots_besides_carmedia(monkeypatch):
    _patch_official(monkeypatch, 12)
    monkeypatch.setattr(cm, "videos", lambda *a, **k: _media(1))
    other = [H("bilibili", f"https://www.bilibili.com/video/BVoth{n}", f"小米YU7 实拍{n}",
               uploader=f"up{n}", duration=60) for n in range(6)]
    monkeypatch.setattr(platform_video, "search", lambda q, **k: list(other))
    lib = Library(subject="小米YU7")
    lib_mod.discover(lib, ["小米汽车"], [])
    third = [s for s in lib.sources if not s.official]
    assert third[0].platform == "autohome"                  # 车媒在前
    assert sum(1 for s in third if s.platform == "bilibili") == lib_mod.THIRD_PARTY_WITH_OFFICIAL


def test_carmedia_off_for_categories_without_switch(monkeypatch):
    _patch_official(monkeypatch, 0)
    monkeypatch.setattr(cm, "videos", lambda *a, **k: pytest.fail("这个品类没开车媒视频"))
    monkeypatch.setattr(platform_video, "search", lambda q, **k: [])
    lib_mod.discover(Library(subject="某婴儿车", category="baby_long"), ["某品牌"], [])


# --------------------------------------------------------------------------
# 懂车帝
# --------------------------------------------------------------------------
def _dcd_page(series: str, news: list[dict]) -> str:
    props = {"seriesId": series, "pgcData": {"news": news, "total": len(news)}}
    return (f'<script id="__NEXT_DATA__" type="application/json">'
            f'{json.dumps({"props": {"pageProps": props}})}</script>')


DCD_NEWS = [
    {"unique_id_str": "7264943699283411517", "title": "腾势N8正式上市 &amp; 实拍", "has_video": True,
     "user_info": {"name": "趣车坊"}, "video_info": {"video_duration": 186, "width": 1920}},
    {"unique_id_str": "7264943699283411518", "title": "图文", "has_video": False},
    {"unique_id_str": "bad", "title": "坏数据", "has_video": True, "video_info": {}},
]


def test_parse_dongchedi_list():
    hits = cm.parse_dongchedi_list(_dcd_page("8898", DCD_NEWS), "8898", "新车")
    assert [h.url for h in hits] == ["https://www.dongchedi.com/video/7264943699283411517"]
    h = hits[0]
    assert h.platform == "dongchedi" and h.duration == 186 and h.uploader == "懂车帝·趣车坊"
    assert h.title == "腾势N8正式上市 & 实拍" and not h.official
    # 页面不是这个车系的(没登录被跳走)就不要
    assert cm.parse_dongchedi_list(_dcd_page("1455", DCD_NEWS), "8898") == []
    assert cm.parse_dongchedi_list("<html>登录</html>", "8898") == []
    assert cm.site_of("https://www.dongchedi.com/video/7264943699283411517") == "dongchedi"


def test_dongchedi_videos_skip_without_login(monkeypatch):
    monkeypatch.setattr(official, "dongchedi_cookies", lambda: {})
    monkeypatch.setattr(official, "find_dongchedi_series", lambda s: pytest.fail("没登录不该去搜"))
    errors: list[str] = []
    assert cm.dongchedi_videos("腾势N8", errors=errors) == []
    assert errors and "登录" in errors[0]


def test_dongchedi_playable_lets_page_fetch_stream_and_caches(monkeypatch):
    monkeypatch.setattr(official, "dongchedi_cookies", lambda: {"sessionid": "s", "x": "1"})
    monkeypatch.setattr(cm, "_dcd_play_cache", {})
    calls = []

    def fake_capture(page_url, pattern, *, cookies=None, **k):
        calls.append(cookies)
        return "https://v26-microapp-dcar.dcarvod.com/abc/video/tos/cn/x/?lr=unwatermarked"

    monkeypatch.setattr(cm.browser_fetch, "capture_media", fake_capture)
    url = "https://www.dongchedi.com/video/7264943699283411517"
    got = cm.playable(url)
    assert "dcarvod.com" in got.url and got.referer == cm.DCD_REFERER
    # 只带懂车帝域下的 cookie
    assert {c["name"] for c in calls[0]} == {"sessionid", "x"}
    assert all(c["domain"] == ".dongchedi.com" for c in calls[0])
    # 同一条切多段:不再开浏览器
    cm.playable(url)
    assert len(calls) == 1


def test_dongchedi_playable_no_stream_is_platform_error(monkeypatch):
    monkeypatch.setattr(official, "dongchedi_cookies", lambda: {"sessionid": "s"})
    monkeypatch.setattr(cm, "_dcd_play_cache", {})
    monkeypatch.setattr(cm.browser_fetch, "capture_media", lambda *a, **k: "")
    with pytest.raises(platform_video.PlatformError, match="取流"):
        cm.playable("https://www.dongchedi.com/video/1")


def test_dongchedi_newest_first_prefers_new_model_over_old_category(monkeypatch):
    """换代车型新老款共用一个车系:「新车」分类里是老款上市那批,要按发布时间取最新的。"""
    def item(gid, title, ts, dur=120):
        return {"unique_id_str": gid, "title": title, "has_video": True, "publish_time": ts,
                "video_info": {"video_duration": dur}}

    pages = {
        "": [item("11", "全新腾势N8 交付", 1795000000), item("12", "腾势N8 内饰#腾势N8#", 1794990000, 27),
             item("13", "全球性价比之车", 1794980000), item("14", "全球性价比之车", 1794970000)],
        "-evaluating": [item("21", "全新腾势N8 深度评测", 1793000000, 450)],
        "-newcar": [item("31", "腾势N8正式上市(2023)", 1691000000)],
        "-guide": [item("11", "全新腾势N8 交付", 1795000000)],
    }
    monkeypatch.setattr(official, "dongchedi_cookies", lambda: {"sessionid": "s"})
    monkeypatch.setattr(official, "find_dongchedi_series", lambda s: "8898")

    class FakeClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url):
            suffix = url.rsplit("/video", 1)[1]
            return type("R", (), {"text": _dcd_page("8898", pages[suffix])})()

    import httpx
    monkeypatch.setattr(httpx, "Client", FakeClient)
    got = cm.dongchedi_videos("腾势N8", limit=3)
    assert [h.url.rsplit("/", 1)[1] for h in got] == ["11", "13", "21"]
    assert got[0].extra["category"] == "全部" and got[2].extra["category"] == "评测"
