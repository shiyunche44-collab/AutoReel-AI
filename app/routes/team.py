"""AI 团队看板(只读):待办、排期、角色动态、评论、偏好、对标。

写操作(批选题、发布、打回、评论审核、偏好、对标号……)都在 `python -m app.cli team`。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from .. import config
from ..categories import load_profile
from ..team import views as team_views
from ..templating import templates

router = APIRouter()


@router.get("/team", response_class=HTMLResponse)
def team_page(request: Request):
    """AI 团队:待我处理、选题排期、各角色动态。"""
    return templates.TemplateResponse(request, "team.html", {"request": request})


def _team_themes(category: str) -> list[dict[str, Any]]:
    profile = load_profile(category)
    out = []
    for name, spec in profile.themes.items():
        out.append({"name": name, "label": spec.label, "multi": spec.multi,
                    "requires_angle": spec.requires_angle,
                    "durations": {a: list(profile.theme_durations(spec, a)) for a in config.ASPECTS}})
    return out


@router.get("/api/team")
def team_overview():
    data = team_views.overview()
    data["themes"] = _team_themes(data["category"])
    return data


@router.get("/api/projects/{project_id}/repurpose/{name}")
def repurpose_file(project_id: str, name: str):
    """分发官的衍生品预览:笔记图片 note_NN.jpg、切片 clipN.mp4。"""
    from ..pipeline import repurpose

    if name not in repurpose.preview_names():
        raise HTTPException(400, "不支持的文件")
    path = repurpose.folder(project_id) / name
    if not path.is_file():
        raise HTTPException(404, "衍生品还没出")
    return FileResponse(path, media_type="video/mp4" if name.endswith(".mp4") else "image/jpeg")


@router.get("/api/team/plan/{item_id}/refine/status")
def team_refine_status(item_id: str):
    from ..team import publisher

    return publisher.refine_status(item_id)


@router.get("/api/team/active")
def team_active_overview():
    """「活跃官」面板:今天的额度、已用多少、最近的留痕。"""
    from ..team import activator

    return activator.stats()


@router.get("/api/team/preferences")
def team_preferences():
    from ..team import preference

    return preference.overview()


@router.get("/api/team/benchmark/report")
def team_bench_report():
    """对标差距报告:爆款清单 + 我们和爆款的开场 / 节奏 / 标题 / 时长对照。"""
    from ..team import benchmark

    return benchmark.gap_report()


@router.get("/api/team/growth")
def team_growth(days: int = 14, since: str | None = None):
    """涨粉看板(只读):粉丝曲线、每条主片漏斗、账号暂停状态、两周目标达标情况。

    `since`(YYYY-MM-DD):目标只算这天之后发的作品;不传用 `TEAM_GOAL_SINCE`。"""
    from ..team import growth

    return growth.summary(days=max(1, min(days, 90)), since=since)


@router.get("/api/team/search-terms")
def team_search_terms():
    from ..team import search_terms

    return {"top": search_terms.top(50)}
