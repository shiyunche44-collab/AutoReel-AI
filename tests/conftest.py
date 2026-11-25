from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolated_audio_cache(tmp_path, monkeypatch):
    """BGM 曲库是跨项目的(data/_cache)。测试里假的音频
    绝不能写进真曲库。"""
    from app.pipeline import narration

    monkeypatch.setattr(narration, "TTS_BACKOFF_SECONDS", 0.0)
    from app.providers import audio as _audio

    monkeypatch.setattr(_audio, "TTS_RATE_LIMIT_BACKOFF", 0.0)
    monkeypatch.setattr(_audio, "TTS_MIN_BATCH_INTERVAL", 0.0)
    monkeypatch.setattr(narration, "cache_root", lambda: tmp_path / "_audio_cache")
    # 自备 BGM 目录指到空的临时目录,且不联网自动收曲子
    from app import config

    monkeypatch.setattr(config, "BGM_DIR", tmp_path / "_bgm")
    monkeypatch.setattr(config, "BGM_AUTO_COLLECT", False)
    # 语音质检默认关(假音频是等长正弦波,语速必然"异常");专门的测试自己打开。
    # 转写永远关,免得测试去加载模型
    monkeypatch.setattr(config, "VOICE_QA", False)
    monkeypatch.setattr(config, "VOICE_QA_ASR", False)
    # 整段合成直连接口,测试默认走被打桩的逐句路径;专门的测试自己打开
    monkeypatch.setattr(config, "TTS_ONE_TAKE", False)
    monkeypatch.setattr(config, "SPOKEN_PASS", False)
    # 统一风格封面要联网生图;默认关,专门的测试自己打开
    monkeypatch.setattr(config, "COVER_ART", False)
    # 选题自动放行在测试里默认关(原有测试测 proposed -> approve 流程),专门的测试自己打开
    monkeypatch.setattr(config, "TEAM_AUTO_APPROVE_TOPICS", False)
    # 原理拆解的排期日来自 .env;开着时主编会先占掉当天的档,别的排题测试就看星期几过不过
    monkeypatch.setattr(config, "TEAM_MECHANISM_WEEKDAYS", ())
    monkeypatch.setattr(config, "TEAM_MECHANISM_DURATION", 240)
    # 用车冷知识默认工作日天天排;同理默认关,专门的测试(tests/test_tips.py)自己打开
    monkeypatch.setattr(config, "TEAM_TIPS_WEEKDAYS", ())
    monkeypatch.setattr(config, "TEAM_TIPS_DURATION", 45)
    # 单栏目聚焦和横竖屏对照都来自本机 .env;默认关,专门的测试(tests/test_team_focus.py)自己打开
    monkeypatch.setattr(config, "TEAM_FOCUS_THEME", "")
    monkeypatch.setattr(config, "TEAM_FOCUS_OPENING", "")
    monkeypatch.setattr(config, "TEAM_FOCUS_DURATION", 0)
    monkeypatch.setattr(config, "TEAM_LANDSCAPE_WEEKDAYS", ())
    # 涨粉目标的起算日也来自 .env(聚焦期填了 2026-11-25),填了会把测试造的作品筛掉
    monkeypatch.setattr(config, "TEAM_GOAL_SINCE", "")
    monkeypatch.setattr(config, "TEAM_WEEK_PLAN",
                        ("model", "band", "model", "topic", "model", "band", "topic"))


@pytest.fixture(autouse=True)
def _no_remotion(monkeypatch):
    """Remotion 是唯一的合成器,但单测不拉起 node:`render_video` 换成 ffmpeg 出一段同尺寸的黑场,
    混音、合流、解码检查照常走真的。专门测 Remotion 的测试(verify_*)自己调真的。"""
    import subprocess

    from app import config
    from app.pipeline.edit import render as edit_render

    def fake(tl, work, *, preview=False):
        work.mkdir(parents=True, exist_ok=True)
        w, h = (tl.width // 2, tl.height // 2) if preview else (tl.width, tl.height)
        w, h = w - w % 2, h - h % 2
        out = work / f"{'preview' if preview else 'video'}_stub.mp4"
        subprocess.run([str(config.FFMPEG_PATH), "-y", "-v", "error", "-f", "lavfi",
                        "-i", f"color=c=black:s={w}x{h}:r={tl.fps}:d={tl.duration:.3f}",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)], check=True)
        return out

    monkeypatch.setattr(edit_render, "render_video", fake)
    # 概念动画同理:单测只给 HyperFrames 的 `_run_cli` 打桩,别让它先去拉起 Remotion
    monkeypatch.setattr(config, "MOTION_ENGINE", "hyperframes")


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    """所有测试默认用临时数据目录(库、项目目录、锁文件都在里面)。

    项目锁现在会写库里的租约(`project_leases`):只给 `orchestrator.db` 打桩、没用临时库的
    测试一调 `advance()` 就会往真实的 data/AutoReel-AI.db 写行。以前也有测试漏写过真实库。
    需要特定目录的测试照样自己 monkeypatch 覆盖。"""
    from app import config, db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "_data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "_data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)


@pytest.fixture(autouse=True)
def _no_machine_review(monkeypatch):
    """成片机审要抽帧 + 调视觉模型;默认关,专门的测试(test_cut_review)自己打开。"""
    from app import config

    monkeypatch.setattr(config, "TEAM_MACHINE_REVIEW", False)


@pytest.fixture(autouse=True)
def _no_carmedia_videos(monkeypatch):
    """素材池找源会去汽车之家 / 懂车帝 / 易车列车系视频(联网);默认返回空,要测的自己打桩。"""
    from app.providers import carmedia_video

    monkeypatch.setattr(carmedia_video, "videos", lambda *a, **k: [])


@pytest.fixture()
def job_runner(tmp_path, monkeypatch):
    """临时库 + 跑起来的后台任务执行器(`app/jobs.py`)。用完停掉,库重置。"""
    from app import config, db, jobs

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)
    monkeypatch.setattr(jobs, "POLL_SECONDS", 0.05)
    runner = jobs.Runner()
    monkeypatch.setattr(jobs, "runner", runner)
    runner.start()
    yield runner
    runner.stop()
    db._INITIALISED = False


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    """临时库(返回 `app.db`)。团队类测试共用;以前是从 test_coach 导入的。"""
    from app import config, db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)
    return db


def wait_until(cond, timeout: float = 5.0) -> bool:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


@pytest.fixture()
def photo_first():
    """老排法:静图和视频同档、节奏按 broll 拍数管(`Look.video_first=False`)。

    博主风默认视频优先;这些测试守的是关掉它时的排序 / 节奏规则(规则还在,只是没有视觉包再用)。"""
    import dataclasses

    from app.pipeline import looks

    with looks.use(dataclasses.replace(looks.current(), video_first=False)) as lk:
        yield lk
