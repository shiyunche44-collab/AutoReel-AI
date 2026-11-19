"""素材池:存取、切段、拼窗口、挑候选。全部离线。"""
from __future__ import annotations

from pathlib import Path

import pytest

from app import config
from app.pipeline import library as lib_mod
from app.pipeline.library import Item, Library, Source
from tests.library_patch import patch_library


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


def _seg(n: int, start: float, end: float, view: str = "exterior_45", *, path: str = "",
         target: str = "unknown", problem: str = "", tagged: bool = True,
         official: bool = False) -> Item:
    return Item(id=f"s{n}", kind="video", path=path, frame="f.jpg", source="src",
                url="https://www.bilibili.com/video/BV1xx411c7mD", start=start, end=end,
                view=view, target=target, problem=problem, tagged=tagged,
                official=official, origin="library:bilibili")


# --------------------------------------------------------------------------
def test_slug_ignores_spaces_and_case():
    assert lib_mod.slug("小米 YU7") == lib_mod.slug("小米yu7") == "小米yu7"


def test_normalise_url_strips_tracking():
    n = lib_mod.normalise_url
    assert n("https://m.bilibili.com/video/BV1xx411c7mD/?spm_id_from=333&vd_source=abc") \
        == "https://www.bilibili.com/video/BV1xx411c7mD"
    assert n("https://www.bilibili.com/video/BV1xx411c7mD?p=2&spm=1") \
        == "https://www.bilibili.com/video/BV1xx411c7mD?p=2"
    assert n("https://youtu.be/abcdefghijk?si=x") == "https://www.youtube.com/watch?v=abcdefghijk"
    assert n("https://www.youtube.com/watch?feature=share&v=abcdefghijk") \
        == "https://www.youtube.com/watch?v=abcdefghijk"
    assert n("https://www.douyin.com/video/7512345678901234567?previous_page=app") \
        == "https://www.douyin.com/video/7512345678901234567"


def test_english_name_prefers_alias_with_model_code():
    aliases = ["小米汽车", "小米SU7", "Xiaomi SU7", "Xiaomi YU7", "Xiaomi EV"]
    assert lib_mod.english_name("小米YU7", aliases) == "Xiaomi YU7"
    assert lib_mod.english_name("小米YU7", []) == "YU7"


def test_download_windows():
    assert lib_mod.download_windows(120) == [(0.0, 120)]
    long = lib_mod.download_windows(3600)
    assert len(long) == lib_mod.WINDOWS_PER_LONG_SOURCE
    assert long[0][0] >= 3600 * 0.08 - 0.01
    assert long[-1][0] + long[-1][1] <= 3600 * 0.92 + 0.01


def test_download_windows_launch_takes_more_windows_without_overlap():
    wins = lib_mod.download_windows(3483, lib_mod.LAUNCH_WINDOWS)
    assert len(wins) == lib_mod.LAUNCH_WINDOWS > lib_mod.WINDOWS_PER_LONG_SOURCE
    assert all(a[0] + a[1] <= b[0] for a, b in zip(wins, wins[1:]))   # 窗之间不重叠
    assert wins[-1][0] + wins[-1][1] <= 3483 * 0.92 + 0.01


def test_split_segments_trims_edges_and_drops_slivers():
    segs = lib_mod.split_segments([2.0, 2.3, 5.0, 99.0], 8.0)
    assert segs == [(0.1, 1.9), (2.4, 4.9), (5.1, 7.9)]


def test_apply_tag_normalises():
    from app.categories import load_profile

    views = load_profile("auto_long").vocab.all_views
    item = _seg(1, 0, 3, view="")
    lib_mod.apply_tag(item, {"target": "NO", "view": "Rear", "problem": "", "desc": "x"}, views)
    assert item.target == "no" and item.view == "rear"
    assert item.problem == "not_target_model" and not item.usable
    lib_mod.apply_tag(item, {"target": "maybe", "view": "spaceship", "problem": "none"}, views)
    assert item.target == "unknown" and item.view == "other" and item.problem == ""


def test_usable_rules():
    assert _seg(1, 0, 3).usable
    assert not _seg(1, 0, 3, tagged=False).usable
    assert not _seg(1, 0, 3, problem="poster").usable
    assert not _seg(1, 0, 3, view="people").usable
    # 台标只记不拦
    assert _seg(1, 0, 3, problem="text_overlay").usable


# --------------------------------------------------------------------------
# 拼窗口
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# 存取与挑选
# --------------------------------------------------------------------------
def test_save_load_roundtrip(data_dir):
    lib = Library(subject="小米YU7")
    assert lib.add_source(Source(url="https://youtu.be/abcdefghijk", official=True))
    assert not lib.add_source(Source(url="https://www.youtube.com/watch?v=abcdefghijk",
                                     title="t", added_by="manual"))
    lib.items.append(_seg(1, 0, 3))
    lib.save()
    back = Library.load("小米 yu7")
    assert len(back.sources) == 1
    src = back.sources[0]
    assert src.title == "t" and src.official and src.added_by == "manual" and src.id
    assert back.items[0].view == "exterior_45"


def test_save_keeps_sources_added_meanwhile(data_dir):
    stale = Library.load("小米YU7")
    lib_mod.add_links("小米YU7", ["https://www.bilibili.com/video/BV1xx411c7mD"])
    stale.items.append(_seg(1, 0, 3))
    stale.save()
    back = Library.load("小米YU7")
    assert [s.url for s in back.sources] == ["https://www.bilibili.com/video/BV1xx411c7mD"]
    assert back.sources[0].added_by == "manual"
    assert len(back.items) == 1


def test_add_links_retries_failed(data_dir):
    lib = Library(subject="小米YU7")
    lib.add_source(Source(url="https://www.bilibili.com/video/BV1xx411c7mD", status="failed",
                          error="403"))
    lib.save()
    assert lib_mod.add_links("小米YU7", ["https://www.bilibili.com/video/BV1xx411c7mD",
                                         "not a url"]) == []
    assert Library.load("小米YU7").sources[0].status == "pending"


def test_add_links_marks_official_site_videos(data_dir):
    # 2026-11 小鹏P7:手动贴的官网 CDN 视频被记成第三方 web 源,开头结尾用不上,只能手改库
    sites = {"xpeng": {"sites": ("xiaopeng.com",), "media": ()}}
    lib_mod.add_links("小鹏P7", [
        "https://xps02.xiaopeng.com/cms/material/video/2025/08-1/a.mp4",
        "https://example.com/xiaopeng.com.mp4",
        "https://www.bilibili.com/video/BV1xx411c7mD"], official_sites=sites)
    by_url = {s.url: s for s in Library.load("小鹏P7").sources}
    site = by_url["https://xps02.xiaopeng.com/cms/material/video/2025/08-1/a.mp4"]
    assert site.official and site.platform == "site" and site.uploader == "官网"
    assert site.added_by == "manual"
    assert not by_url["https://example.com/xiaopeng.com.mp4"].official
    assert by_url["https://www.bilibili.com/video/BV1xx411c7mD"].platform == "bilibili"
    assert not by_url["https://www.bilibili.com/video/BV1xx411c7mD"].official


def _write_lib(data_dir: Path, items: list[Item]) -> None:
    lib = Library(subject="小米YU7", items=items)
    lib.save()


def test_tag_queue_caps_per_source(data_dir, monkeypatch):
    patch_library(monkeypatch, "MAX_TAGGED_PER_SOURCE", 2)
    items = [_seg(n, n * 3, n * 3 + (1 + n * 0.1), tagged=False) for n in range(5)]
    items.append(Item(id="img", kind="still", path="p", frame="f", tagged=False))
    lib = Library(subject="x", items=items)
    queue = lib_mod._tag_queue(lib)
    assert [i.id for i in queue] == ["img", "s4", "s3"]   # 图全打,视频长段优先


def test_build_async_is_single_flight(job_runner, monkeypatch):
    import threading

    from tests.conftest import wait_until

    gate = threading.Event()
    calls: list[str] = []

    def _slow(subject, **k):
        calls.append(subject)
        gate.wait(5)
        return {}

    patch_library(monkeypatch, "build", _slow)
    assert lib_mod.build_async("小米YU7")
    assert not lib_mod.build_async("小米 yu7")
    assert lib_mod.is_building("小米YU7")
    assert wait_until(lambda: calls == ["小米YU7"])
    gate.set()
    assert wait_until(lambda: not lib_mod.is_building("小米YU7"))
    assert calls == ["小米YU7"]


def test_rank_sources_filters_junk_and_prefers_showcase():
    from app.providers.platform_video import PlatformHit

    def h(title, dur=90, official=False, uploader="up"):
        return PlatformHit(platform="bilibili", url=f"https://b/{title}", title=title,
                           duration=dur, official=official, uploader=uploader)

    hits = [
        h("小米YU7 车主吐槽"),
        h("BeamNG精致模组分享:小米 YU7 Series"),
        h("小米YU7被老鼠咬趴窝"),
        h("小米yu7宣传片"),
        h("Xiaomi YU7 | Debut", official=True),
        h("小米YU7 提车作业"),
        h("一起回顾小米YU7预发布全程", dur=3483, official=True),
        h("小米YU7 直播回放", dur=3483),
        h("理想L9 宣传片"),
    ]
    from app.categories import load_profile

    got = [x.title for x in lib_mod.rank_sources(hits, "小米YU7",
                                                 vocab=load_profile("auto_long").vocab)]
    assert got == ["Xiaomi YU7 | Debut", "一起回顾小米YU7预发布全程", "小米yu7宣传片",
                   "小米YU7 提车作业"]


def test_junk_words_do_not_hit_common_names():
    from app.providers.platform_video import PlatformHit

    hits = [PlatformHit(platform="youtube", url=f"https://y/{t}", title=t, duration=90)
            for t in ("Tesla Model Y official film", "Toyota bZ3X 宣传片")]
    assert len(lib_mod.rank_sources(hits, "Model Y")) == 1
    assert len(lib_mod.rank_sources(hits, "丰田bZ3X")) == 1


def test_dirt_counts_presenter_like_subtitle():
    assert lib_mod._dirt(_seg(1, 0, 3)) == 0
    assert lib_mod._dirt(_seg(1, 0, 3, problem="text_overlay")) == 1
    host = _seg(1, 0, 3)
    host.desc = "男士在YU7前45度处介绍大灯"
    assert lib_mod._dirt(host) == 2
    model = _seg(1, 0, 3)
    model.desc = "红裙女子站在红色SUV旁"
    assert lib_mod._dirt(model) == 0


# --------------------------------------------------------------------------
# 打标签省钱:按源止损、够用即停、重复画面去重
# --------------------------------------------------------------------------
def _frame(path: Path, seed: int) -> str:
    from PIL import Image

    im = Image.new("L", (90, 80))
    im.putdata([((x * (seed + 3) + y * (seed * 7 + 1)) * 37) % 256
                for y in range(80) for x in range(90)])
    im.save(path)
    return str(path)


def test_reject_sources_skips_rest_of_mostly_waste_source(monkeypatch):
    patch_library(monkeypatch, "EARLY_STOP_SAMPLE", 4)
    bad = [_seg(n, n, n + 2, problem="no_subject") for n in range(3)]
    bad.append(_seg(3, 3, 5, problem="subtitle"))     # 字幕段能裁,不算废
    rest = [_seg(n, n, n + 2, tagged=False) for n in range(10, 13)]
    lib = Library(subject="x", items=bad + rest)
    assert lib_mod.reject_sources(lib) == 3           # 3/4 废 ≥ 70%
    assert all(i.skipped == "source_rejected" for i in rest)
    assert lib_mod._tag_queue(lib) == []


def test_reject_sources_keeps_source_with_subtitles_only(monkeypatch):
    patch_library(monkeypatch, "EARLY_STOP_SAMPLE", 4)
    segs = [_seg(n, n, n + 2, problem="subtitle") for n in range(4)]
    segs.append(_seg(9, 9, 11, tagged=False))
    lib = Library(subject="x", items=segs)
    assert lib_mod.reject_sources(lib) == 0
    assert [i.id for i in lib_mod._tag_queue(lib)] == ["s9"]


def test_reject_sources_waits_for_full_sample(monkeypatch):
    patch_library(monkeypatch, "EARLY_STOP_SAMPLE", 4)
    segs = [_seg(n, n, n + 2, problem="no_subject") for n in range(3)]
    segs.append(_seg(9, 9, 11, tagged=False))
    assert lib_mod.reject_sources(Library(subject="x", items=segs)) == 0


def test_tag_queue_puts_samples_of_every_source_first(monkeypatch):
    patch_library(monkeypatch, "EARLY_STOP_SAMPLE", 2)
    a = [_seg(n, n, n + 2 + n * 0.1, tagged=False) for n in range(4)]
    b = [_seg(n, n, n + 2 + n * 0.1, tagged=False) for n in range(10, 14)]
    for i in b:
        i.source = "other"
    queue = lib_mod._tag_queue(Library(subject="x", items=a + b))
    assert [i.id for i in queue] == ["s3", "s2", "s13", "s12", "s1", "s0", "s11", "s10"]


def test_duplicate_frames_inherit_tags_without_vlm(tmp_path):
    lib_mod._dhash.cache_clear()
    f1 = _frame(tmp_path / "a.png", 1)
    f2 = _frame(tmp_path / "b.png", 1)    # 同一画面
    f3 = _frame(tmp_path / "c.png", 5)    # 不同画面
    tagged = _seg(1, 0, 3, view="rear", target="yes")
    tagged.frame, tagged.desc = f1, "车尾"
    twin = _seg(2, 5, 8, tagged=False)
    twin.frame = f2
    other = _seg(3, 9, 12, tagged=False)
    other.frame = f3
    lib = Library(subject="x", items=[tagged, twin, other])
    assert [i.id for i in lib_mod._tag_queue(lib)] == ["s3"]
    assert lib_mod.inherit_duplicates(lib) == 1
    assert twin.tagged and twin.view == "rear" and twin.desc == "车尾"
    assert not other.tagged


def test_tag_items_stops_videos_when_enough(monkeypatch):
    calls: list[int] = []

    def _judge(urls, *a, **k):
        calls.append(len(urls))
        return [{"target": "yes", "view": "exterior_45", "problem": ""} for _ in urls], [], {}

    monkeypatch.setattr(lib_mod.vision_verdict, "judge", _judge)
    monkeypatch.setattr(lib_mod.images.cli, "upload_temp_url", lambda p: "u")
    patch_library(monkeypatch, "TAG_BATCH", 2)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Library, "save", lambda self: None)
    items = [_seg(n, n * 10, n * 10 + 10, tagged=False) for n in range(6)]
    lib = Library(subject="x", items=items)
    done = lib_mod.tag_items(lib, list(items), None, [], enough_seconds=15)
    assert calls == [2]                     # 第一批 20 秒就够了
    assert done == 2 and lib.vlm_calls == 2
    assert lib.stats()["vlm_calls"] == 2


def test_tag_items_enough_does_not_stop_launch_replay_segments(monkeypatch):
    calls: list[int] = []

    def _judge(urls, *a, **k):
        calls.append(len(urls))
        return [{"target": "yes", "view": "exterior_45", "problem": ""} for _ in urls], [], {}

    monkeypatch.setattr(lib_mod.vision_verdict, "judge", _judge)
    monkeypatch.setattr(lib_mod.images.cli, "upload_temp_url", lambda p: "u")
    patch_library(monkeypatch, "TAG_BATCH", 2)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Library, "save", lambda self: None)
    items = [_seg(n, n * 10, n * 10 + 10, tagged=False) for n in range(4)]
    for i in items[2:]:
        i.launch = True
    lib = Library(subject="x", items=items)
    lib_mod.tag_items(lib, list(items), None, [], enough_seconds=15)
    assert [i.tagged for i in items] == [True, True, True, True]   # 够用后回放段仍继续打


# --------------------------------------------------------------------------
# 品类:静图来源按 profile 分派、手动加图、视角表跟着池子的品类走
# --------------------------------------------------------------------------
def _jpg(path: Path) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 480), (200, 180, 160)).save(path, "JPEG")
    return path


def test_add_images_local_file(data_dir, tmp_path):
    img = _jpg(tmp_path / "in" / "hero.jpg")
    errors: list[str] = []
    n = lib_mod.add_images("好孩子口袋车", [str(img), str(tmp_path / "nope.jpg")],
                           category="baby_long", errors=errors)
    assert n == 1 and len(errors) == 1
    lib = Library.load("好孩子口袋车")
    assert lib.category == "baby_long"
    still = lib.items[0]
    assert still.kind == "still" and not still.tagged and Path(still.path).is_file()
    # 再加一次不重复
    assert lib_mod.add_images("好孩子口袋车", [str(img)]) == 0


def test_ingest_gallery_dispatches_by_profile(data_dir, tmp_path, monkeypatch):
    from app.providers import images as images_mod
    from app.providers import official
    from app.providers.images import ImageRef

    src = _jpg(tmp_path / "remote.jpg")
    monkeypatch.setattr(images_mod, "download",
                        lambda url, dest, **k: Path(dest).parent.mkdir(parents=True, exist_ok=True)
                        or Path(dest).write_bytes(src.read_bytes()))
    called: list[str] = []
    monkeypatch.setitem(official.GALLERIES, "product_images", official.Gallery(
        lambda subject, spec, errors: called.append(subject)
        or [ImageRef(url="https://x/a.jpg"), ImageRef(url="https://x/b.jpg")]))
    lib = Library(subject="好孩子口袋车", category="baby_long")
    assert lib_mod.ingest_gallery(lib, []) == 2
    assert called == ["好孩子口袋车"] and lib.gallery_at > 0
    assert {i.platform for i in lib.items} == {"product_images"}


def test_fill_uses_pool_category_views(data_dir, tmp_path):
    """母婴池子里 in_use 的图能当背景;汽车的视角名在这里不认。"""
    img = _jpg(tmp_path / "a.jpg")
    lib = Library(subject="推车", category="baby_long")
    lib.items = [
        Item(id="i1", kind="still", path=str(img), frame=str(img), view="in_use",
             target="yes", tagged=True),
        Item(id="i2", kind="still", path=str(img), frame=str(img), view="exterior_45",
             target="yes", tagged=True),
    ]
    lib.save()
    pieces = lib_mod.fill("推车", 3.0, hint="in_use")
    assert pieces and {p.item_id for p in pieces} == {"i1"}


# --------------------------------------------------------------------------
# 官方素材优先:官方源单独配额、确认秒数、官方源先打标签
# --------------------------------------------------------------------------
def test_discover_official_quota_and_third_party_cap(monkeypatch):
    from app.providers import official, platform_video

    H = platform_video.PlatformHit
    off = [H("bilibili", f"https://www.bilibili.com/video/BVoff{n}", f"小米YU7 宣传片{n}",
             uploader="小米汽车", duration=60, official=True) for n in range(12)]
    other = [H("bilibili", f"https://www.bilibili.com/video/BVoth{n}", f"小米YU7 实拍{n}",
               uploader=f"up{n}", duration=60) for n in range(12)]
    monkeypatch.setattr(official, "bilibili_official", lambda *a, **k: list(off))
    monkeypatch.setattr(official, "platform_official", lambda *a, **k: [])
    monkeypatch.setattr(platform_video, "search", lambda q, **k: list(other))
    monkeypatch.setattr(platform_video, "is_official", lambda h, *a, **k: h.official)
    monkeypatch.setattr(config, "MEDIA_PLATFORMS", ["bilibili"])
    lib = Library(subject="小米YU7")
    lib_mod.discover(lib, ["小米汽车"], [])
    n_off = sum(1 for s in lib.sources if s.official)
    assert n_off == lib_mod.MAX_OFFICIAL_SOURCES
    assert len(lib.sources) - n_off == lib_mod.THIRD_PARTY_WITH_OFFICIAL
    assert all(s.official for s in lib.sources[:n_off])


def test_confirmed_seconds_counts_only_safe_footage():
    items = [_seg(1, 0, 10, official=True),                     # 官方:算
             _seg(2, 0, 5, target="yes"),                        # 认出是这台车:算
             _seg(3, 0, 20),                                     # 没认出的第三方:不算
             _seg(4, 0, 8, target="yes", problem="text_overlay")]  # 第三方台标:不算
    lib = Library(subject="x", items=items)
    assert lib_mod.confirmed_seconds(lib, video_only=True) == 15
    assert lib.stats()["confirmed_video_seconds"] == 15


def test_tag_queue_tags_official_sources_first(monkeypatch):
    patch_library(monkeypatch, "EARLY_STOP_SAMPLE", 1)
    third = [_seg(n, n, n + 2, tagged=False) for n in range(2)]
    offi = [_seg(n, n, n + 2, tagged=False, official=True) for n in range(10, 12)]
    for i in offi:
        i.source = "off"
    queue = lib_mod._tag_queue(Library(subject="x", items=third + offi))
    assert queue[0].official


def test_site_videos_go_first_and_count_as_official(monkeypatch):
    from app.providers import clips, official, platform_video

    vids = [clips.ClipCandidate(url=f"https://cdn.x.com/yu7/pc/v{n}.mp4", page_url="p",
                                origin="official:site", official=True) for n in range(6)]
    monkeypatch.setattr(official, "site_assets", lambda *a, **k: (vids, []))
    monkeypatch.setattr(official, "bilibili_official", lambda *a, **k: [])
    monkeypatch.setattr(official, "platform_official", lambda *a, **k: [])
    monkeypatch.setattr(platform_video, "search", lambda q, **k: [])
    lib = Library(subject="小米YU7")
    lib_mod.discover(lib, ["小米汽车"], [], spec={"sites": ("x.com",)})
    assert len(lib.sources) == lib_mod.MAX_SITE_SOURCES
    assert all(s.official and s.platform == "site" for s in lib.sources)


def test_new_gallery_backfills_old_pool(data_dir, monkeypatch):
    from app.providers import official

    calls: list[str] = []
    monkeypatch.setattr(official, "GALLERIES", {
        "autohome": official.Gallery(lambda *a: calls.append("autohome") or []),
        "official_site": official.Gallery(lambda *a: calls.append("official_site") or []),
    })
    patch_library(monkeypatch, "profile_of", lambda lib: type(
        "P", (), {"galleries": ["autohome", "official_site"]})())
    lib = Library(subject="x", gallery_at=1.0, galleries_done=["autohome"])
    lib_mod.ingest_gallery(lib, [])
    assert calls == ["official_site"]
    assert lib.galleries_done == ["autohome", "official_site"]
    lib.save()
    assert Library.load("x").galleries_done == ["autohome", "official_site"]


def test_gallery_that_needs_login_is_retried_later(data_dir, monkeypatch):
    """没登录的图源抛错:不记成抓过,登录后下次重建再抓。"""
    from app.providers import official

    def need_login(*a):
        raise official.DongchediLoginRequired("要登录")

    monkeypatch.setattr(official, "GALLERIES", {"dongchedi": official.Gallery(need_login)})
    patch_library(monkeypatch, "profile_of", lambda lib: type(
        "P", (), {"galleries": ["dongchedi"]})())
    lib = Library(subject="x")
    errors: list[str] = []
    assert lib_mod.ingest_gallery(lib, errors) == 0
    assert lib.galleries_done == [] and "要登录" in errors[0]


def test_third_party_copy_of_official_footage_is_marked(tmp_path):
    """第三方源里和官方段同一画面的段:标成重复、不可用、不进打标签队列。"""
    f_off = _frame(tmp_path / "off.png", 1)
    f_copy = _frame(tmp_path / "copy.png", 1)
    f_own = _frame(tmp_path / "own.png", 5)
    lib = Library(subject="x")
    lib.items = [
        Item(id="o1", kind="video", path="o.mp4", frame=f_off, source="so", official=True,
             start=0, end=3),
        Item(id="t1", kind="video", path="t.mp4", frame=f_copy, source="st", start=0, end=3,
             tagged=True, view="exterior_45", target="yes"),
        Item(id="t2", kind="video", path="t.mp4", frame=f_own, source="st", start=3, end=6),
    ]
    assert lib_mod.mark_official_duplicates(lib) == 1
    o1, t1, t2 = lib.items
    assert t1.dup_of == "o1" and t1.skipped == "dup_official" and not t1.usable
    assert not t2.dup_of and not o1.dup_of
    assert t2 in lib_mod._tag_queue(lib) and t1 not in lib_mod._tag_queue(lib)
    assert lib_mod.mark_official_duplicates(lib) == 0   # 幂等


def test_discover_adds_launch_replay_separately(monkeypatch):
    from app.providers import official, platform_video

    H = platform_video.PlatformHit
    off = [H("bilibili", f"https://www.bilibili.com/video/BVoff{n}", f"小米YU7 宣传片{n}",
             uploader="小米汽车", duration=60, official=True) for n in range(12)]
    launch = [H("bilibili", "https://www.bilibili.com/video/BVlaunch", "小米YU7 发布会 回放",
                uploader="小米汽车", duration=40 * 60, official=True)]
    monkeypatch.setattr(official, "bilibili_official", lambda *a, **k: list(off))
    monkeypatch.setattr(official, "platform_official", lambda *a, **k: [])
    monkeypatch.setattr(official, "launch_replays", lambda *a, **k: list(launch))
    monkeypatch.setattr(platform_video, "search", lambda q, **k: [])
    monkeypatch.setattr(platform_video, "is_official", lambda h, *a, **k: h.official)
    lib = Library(subject="小米YU7")
    lib_mod.discover(lib, ["小米汽车"], [])
    kinds = {s.url.rsplit("/", 1)[-1]: s.kind for s in lib.sources}
    assert kinds["BVlaunch"] == "launch"                       # 官方号已收满,发布会回放照样有位置
    assert sum(1 for k in kinds.values() if k == "launch") == 1
    # 品类没开这个开关就不找
    monkeypatch.setattr(official, "launch_replays", lambda *a, **k: pytest.fail("不该调用"))
    lib2 = Library(subject="小米YU7", category="baby_long")
    lib_mod.discover(lib2, ["小米汽车"], [])


def test_launch_source_gets_lenient_early_stop():
    from app.pipeline.library import tagging
    from app.pipeline.library.model import Source

    def seg(n, src):
        return Item(id=f"{src}{n}", kind="video", path="x", source=src, tagged=True,
                    view="people", target="yes")  # people 视角 = 废段

    lib = Library(subject="x")
    lib.sources = [Source(url="u1", id="L", kind="launch"), Source(url="u2", id="N")]
    lib.items = [seg(n, "L") for n in range(10)] + [seg(n, "N") for n in range(10)]
    lib.items += [Item(id="L_t", kind="video", path="x", source="L"),
                  Item(id="N_t", kind="video", path="x", source="N")]
    tagging.reject_sources(lib)
    skipped = {i.id: i.skipped for i in lib.items if i.id.endswith("_t")}
    assert skipped == {"L_t": "", "N_t": "source_rejected"}     # 同样 10 个废样本:普通源拒,发布会不拒


def test_launch_replay_allows_people_view_and_presenter_description():
    people = _seg(1, 0, 3, view="people")
    people.desc = "台上主讲人演讲"
    assert not people.usable
    people.launch = True
    assert people.usable and not lib_mod._has_host(people)
    assert not lib_mod._hard_bad(people)
    other = _seg(2, 0, 3, view="other")
    other.launch = True
    assert not other.usable


def test_select_launch_text_slide_excluded_from_pool():
    from app.pipeline.library import select

    slide = _seg(3, 0, 3, view="car")
    slide.launch = True
    slide.desc = "发布会大屏含大字776万累计销量"
    assert select._text_slide(slide)
    slide.desc = "海鸥正面特写"
    assert not select._text_slide(slide)
    slide.launch = False
    slide.desc = "含大字"
    assert not select._text_slide(slide)


def test_launch_replay_blocks_burned_subtitle_inserts():
    seg = _seg(4, 0, 3, view="detail")
    seg.launch = True
    assert seg.usable
    seg.problem = "subtitle"
    assert not seg.usable
    seg.launch = False
    assert seg.usable


def test_select_span_dark_detects_black_chunk(monkeypatch):
    from app.pipeline import media_check
    from app.pipeline.library import select

    select._span_dark.cache_clear()
    monkeypatch.setattr(media_check, "frame_stats", lambda *a: [(3.0, 50.0)] * 3 + [(120.0, 800.0)] * 2)
    assert select._span_dark("x.mp4", 0.0, 2.0)
    select._span_dark.cache_clear()
    monkeypatch.setattr(media_check, "frame_stats", lambda *a: [(3.0, 50.0)] + [(120.0, 800.0)] * 4)
    assert not select._span_dark("x.mp4", 0.0, 2.0)
    select._span_dark.cache_clear()


def test_select_launch_head_skip_and_audience_crop():
    from app.pipeline.library import select

    head = _seg(1, 10, 14)
    head.launch = True
    assert select._head_skip(head) == select.LAUNCH_FADE_IN
    # 虚拟块只有第一块带淡入
    head.id = "b~0"
    assert select._head_skip(head) == select.LAUNCH_FADE_IN
    head.id = "b~1"
    assert select._head_skip(head) == 0.0
    short = _seg(2, 10, 11)
    short.launch = True
    assert select._head_skip(short) == 0.0
    # 非回放仍按源片开头淡入
    plain = _seg(3, 0, 4)
    assert select._head_skip(plain) == select.SOURCE_FADE_IN
    aud = _seg(4, 10, 14)
    aud.launch, aud.desc = True, "红色新车,前景观众举手机"
    assert select._audience(aud) and not select._audience(_seg(5, 0, 3))


def test_select_audience_detects_dark_silhouette_strip(tmp_path):
    from PIL import Image

    from app.pipeline.library import select

    lit = Image.new("RGB", (320, 180), (230, 230, 230))
    lit.save(tmp_path / "lit.jpg")
    crowd = lit.copy()
    crowd.paste((10, 10, 10), (0, 140, 320, 180))
    crowd.save(tmp_path / "crowd.jpg")
    a, b = _seg(1, 0, 4), _seg(2, 0, 4)
    a.launch = b.launch = True
    a.frame, b.frame = str(tmp_path / "lit.jpg"), str(tmp_path / "crowd.jpg")
    assert not select._audience(a) and select._audience(b)
    b.launch = False
    assert not select._audience(b)
