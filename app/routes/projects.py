"""项目的查看、审阅进度、素材与产出下载(只读;写操作走 `python -m app.cli`)。"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .. import config, db
from ..pipeline import aspect, concept_styles, orchestrator
from ..pipeline.locks import busy_project_ids
from ..state import State
from ..views import ProjectNotFound, build_detail, build_summary

log = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/projects")
def list_projects():
    return [build_summary(r) for r in db.list_projects()]


@router.get("/api/projects/{project_id}")
def get_project(project_id: str, stage: str = "final"):
    try:
        return build_detail(project_id, stage)
    except ProjectNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/projects/{project_id}/review")
def review(project_id: str):
    """门禁 B 的审片进度(整片一批)。"""
    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "项目不存在")
    return orchestrator.review_progress(project_id)


@router.get("/api/projects/{project_id}/edit")
def edit_cuts(project_id: str):
    """剪辑 v2 刀表 + 门禁 B 整片预览状态。"""
    if not db.get_project(project_id):
        raise HTTPException(404, "项目不存在")
    return orchestrator.edit_cuts(project_id)


@router.get("/api/projects/{project_id}/edit/cuts/{key}/thumb.jpg")
def edit_cut_thumb(project_id: str, key: str):
    from ..pipeline.edit import project as edit_project

    path = edit_project.cut_thumb(project_id, key)
    if path is None:
        raise HTTPException(404, "没有这一刀的画面")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/api/projects/{project_id}/edit/preview.mp4")
def edit_preview_file(project_id: str):
    from ..pipeline.edit import preview as edit_preview

    path = edit_preview.path(project_id)
    if not path.is_file():
        raise HTTPException(404, "预览还没出")
    return FileResponse(path, media_type="video/mp4")


@router.get("/api/concept-styles")
def concept_style_gallery():
    """全部概念动画风格 + 固定示例图(仓库里的静态文件,不生成)。"""
    return concept_styles.gallery()


@router.get("/api/concept-styles/image/{name}")
def concept_style_image(name: str):
    path = concept_styles.sample_image(Path(name).name)
    if not path:
        raise HTTPException(404, "图片不存在")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/api/projects/{project_id}/concept-style")
def concept_style_status(project_id: str):
    if not db.get_project(project_id):
        raise HTTPException(404, "项目不存在")
    return concept_styles.project_status(project_id)


@router.get("/api/projects/{project_id}/look")
def look_status(project_id: str):
    """项目的视觉包 + 可选列表。渲染开始后只读。"""
    from ..pipeline import looks

    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "项目不存在")
    return {
        "look": looks.of_project(project_id).id,
        "options": looks.options(),
        "editable": row["state"] in {str(s) for s in orchestrator._STYLE_FREE},
        "portrait": aspect.is_portrait(row),
    }


@router.get("/api/projects/{project_id}/events")
def events(project_id: str):
    return db.get_events(project_id)


@router.get("/api/projects/{project_id}/status")
def status(project_id: str):
    """轻量轮询端点:只返回 UI 需要的字段。"""
    row = db.get_project(project_id)
    if not row:
        raise HTTPException(404, "项目不存在")
    stage = "draft" if row["state"] == str(State.DRAFT_RENDERING) else "final"
    shots = db.get_shots(project_id, stage)
    counts: dict[str, int] = {}
    for s in shots:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    return {
        "id": row["id"],
        "state": row["state"],
        "state_reason": row.get("state_reason"),
        "spent_cost": row["spent_cost"],
        "quota_budget": row["quota_budget"],
        "stage": stage,
        "counts": counts,
        "total": len(shots),
        # Claude 会话正在推进它(持有项目写锁)
        "running": project_id in busy_project_ids(),
    }


@router.get("/api/projects/{project_id}/download")
def download(project_id: str):
    path = aspect.output_path(project_id)
    if not path.is_file():
        raise HTTPException(404, "成片尚未生成")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@router.get("/api/projects/{project_id}/cover")
def cover(project_id: str, variant: str = "a", ratio: str = ""):
    """封面。variant=a|b;ratio=3x4 取竖屏的 3:4 版(给小红书)。"""
    from ..pipeline import packaging

    if variant not in packaging.COVER_VARIANTS:
        raise HTTPException(400, "variant 只能是 a 或 b")
    path = packaging.cover_file(project_id, variant, ratio=ratio)
    if path is None:
        raise HTTPException(404, "封面尚未生成")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/media/{project_id}/{kind}/{name}")
def media(project_id: str, kind: str, name: str):
    """素材预览。kind ∈ {drafts, shots, audio}。"""
    allowed = {"drafts", "shots", "audio"}
    if kind not in allowed:
        raise HTTPException(400, f"不支持的目录:{kind}")
    safe = Path(name).name  # 阻断路径穿越
    path = config.project_dir(project_id) / kind / safe
    if not path.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(path)
