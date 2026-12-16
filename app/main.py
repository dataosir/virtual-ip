from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException

from app import __version__
from app.config import BASE_DIR, TTS_PROVIDER, ensure_dirs
from app.models.schemas import HealthResponse, ProduceRequest, ProduceResponse
from app.services.ip_loader import list_ips
from app.services.pipeline import PipelineError, produce_episode
from app.store.episode_store import list_episodes

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

app = FastAPI(
    title="virtual-ip",
    description="原创虚拟 IP 内容管线（读书优先 → 网易云导出包）",
    version=__version__,
)


@app.on_event("startup")
def _startup() -> None:
    ensure_dirs()


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok", version=__version__, tts_provider=TTS_PROVIDER
    )


@app.get("/api/ips")
def ips() -> dict:
    return {"ips": list_ips()}


@app.get("/api/episodes")
def episodes() -> dict:
    return {"episodes": list_episodes()}


@app.post("/api/produce", response_model=ProduceResponse)
def produce(req: ProduceRequest) -> ProduceResponse:
    path = Path(req.manuscript_path)
    if not path.is_absolute():
        path = BASE_DIR / path
    try:
        package = produce_episode(ip_id=req.ip_id, manuscript_path=path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ProduceResponse(
        ok=True,
        ip_id=package.ip_id,
        episode_id=package.episode_id,
        title=package.title,
        export_dir=str(package.export_dir),
        audio_path=str(package.audio_path),
        upload_guide_path=str(package.upload_guide_path),
        disclosure=package.disclosure,
        rights_kind=package.rights_kind,
        message="导出包已生成，按 netease-upload.md 手工上传网易云播客",
    )
