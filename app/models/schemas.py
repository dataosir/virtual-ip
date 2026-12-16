from __future__ import annotations

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    tts_provider: str


class ProduceRequest(BaseModel):
    ip_id: str = Field(..., description="ips/<id>.yaml 中的 IP id")
    manuscript_path: str = Field(
        ..., description="相对仓库根或绝对路径的文稿 Markdown"
    )


class ProduceResponse(BaseModel):
    ok: bool
    ip_id: str
    episode_id: str
    title: str
    export_dir: str
    audio_path: str
    upload_guide_path: str
    disclosure: str
    rights_kind: str
    message: str = ""
