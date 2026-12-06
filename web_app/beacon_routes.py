"""REST API of the Beacon Lab (videos, renders, playback, trials, campaigns, results)."""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from beacon.protocol import BeaconConfig
from generators.beacon_video import split_params
from web_app.beacon_service import BeaconLab


class RenderRequest(BaseModel):
    beacon_id: int = 0
    params: dict[str, Any] = Field(default_factory=dict)
    force: bool = False


class PreviewRequest(BaseModel):
    beacon_id: int = 0
    params: dict[str, Any] = Field(default_factory=dict)


class PlaybackEvent(BaseModel):
    video_id: str | None = None
    event: str
    position: float = 0.0
    variant: str = "beacon"  # 'beacon' | 'reference'


class TransmitterEvent(BaseModel):
    action: str  # 'start' | 'restart' | 'resume' | 'pause' | 'stop'
    beacon_id: int | str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    position: float = 0.0
    schedule: list[dict[str, Any]] | None = None  # non-beacon generators (level decoder)
    generator_id: str | None = None
    loop: bool = True
    video_id: str | None = None  # rendered beacon video played by the transmitter


class TrialRequest(BaseModel):
    video_id: str
    conditions: dict[str, Any] = Field(default_factory=dict)
    campaign_id: str | None = None
    point: dict[str, Any] | None = None
    point_index: int | None = None
    variant: str = "beacon"  # 'reference' = baseline pass (video without beacon)


class StopRequest(BaseModel):
    aborted: bool = False


class CampaignRequest(BaseModel):
    name: str = ""
    base_params: dict[str, Any] = Field(default_factory=dict)
    sweep: dict[str, list[Any]] = Field(default_factory=dict)
    trials_per_point: int = 3
    beacon_ids: list[int] | None = None
    random_ids: bool = False
    conditions: dict[str, Any] = Field(default_factory=dict)
    condition_sweep: dict[str, list[Any]] = Field(default_factory=dict)
    fixed_conditions: dict[str, Any] = Field(default_factory=dict)
    description: str = ""
    baseline_passes: int = 0  # reference passes per content + setup (measured baseline)
    baseline_setup: dict[str, Any] = Field(default_factory=dict)  # cross-setup reference


class AnalyzeRequest(BaseModel):
    csv: str
    video_id: str | None = None
    config: dict[str, Any] | None = None
    beacon_id: int | None = None
    start: str | float | None = "first"  # 'first' | 'auto' | seconds after first sample


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def create_beacon_router(lab: BeaconLab) -> APIRouter:
    r = APIRouter(prefix="/api/beacon", tags=["beacon"])

    # ---------------------------------------------------------- protocol
    @r.get("/schema", summary="Beacon parameters schema and defaults")
    async def schema():
        gen = lab.generator
        return {"parameters_schema": gen.parameters_schema,
                "defaults": BeaconConfig().to_dict()}

    @r.post("/preview", summary="Layout and waveform of a parameter set (no rendering)")
    async def preview(req: PreviewRequest):
        try:
            cfg, render = split_params(req.params)
            bid = cfg.check_id(req.beacon_id)
        except Exception as exc:
            raise _bad(exc) from exc
        import numpy as np

        t = np.arange(0, cfg.total_s, 0.1)
        return {"summary": cfg.summary(), "config": cfg.to_dict(), "units": cfg.encode(bid),
                "segments": [s.to_dict() for s in cfg.segments(bid)],
                "waveform": {"dt": 0.1, "gain": np.round(cfg.waveform(t, bid), 5).tolist()},
                "video_id": lab.video_id_for(req.params, bid), "render": render}

    # ------------------------------------------------------------ videos
    @r.get("/sources", summary="Source videos available for embedding")
    async def sources():
        return {"sources": lab.list_sources()}

    @r.get("/videos", summary="Rendered beacon videos")
    async def videos():
        return {"videos": lab.list_videos()}

    @r.get("/videos/{video_id}", summary="Sidecar of a rendered video (with traces)")
    async def video(video_id: str, traces: bool = False):
        meta = lab.get_video(video_id, full=traces)
        if not meta:
            raise HTTPException(status_code=404, detail="Unknown video")
        return {k: v for k, v in meta.items() if k != "_mtime"}

    @r.delete("/videos/{video_id}", summary="Delete a rendered video")
    async def delete_video(video_id: str):
        if not lab.delete_video(video_id):
            raise HTTPException(status_code=404, detail="Unknown video")
        return {"status": "ok"}

    @r.post("/render", summary="Queue the rendering of a beacon video")
    async def render(req: RenderRequest):
        try:
            return lab.enqueue_render(req.params, req.beacon_id, force=req.force)
        except Exception as exc:
            raise _bad(exc) from exc

    @r.get("/jobs", summary="Render queue")
    async def jobs():
        return {"jobs": lab.list_jobs()}

    @r.post("/jobs/{job_id}/cancel", summary="Cancel a render job")
    async def cancel(job_id: str):
        if not lab.cancel_job(job_id):
            raise HTTPException(status_code=404, detail="Unknown job")
        return {"status": "ok"}

    # ---------------------------------------------------------- playback
    @r.post("/playback", summary="Player events (start time used for trials and mock)")
    async def playback(ev: PlaybackEvent):
        return lab.report_playback(ev.video_id, ev.event, ev.position, ev.variant)

    @r.post("/transmitter", summary="Image transmitter playing a beacon preview (arms live decoder)")
    async def transmitter(ev: TransmitterEvent):
        try:
            return lab.transmitter_event(ev.action, ev.beacon_id, ev.params, ev.position,
                                         ev.schedule, ev.generator_id, ev.loop, ev.video_id)
        except Exception as exc:
            raise _bad(exc) from exc

    # ------------------------------------------------------------ trials
    @r.post("/trials", summary="Arm a trial (capture starts now, timing at playback)")
    async def start_trial(req: TrialRequest):
        try:
            return lab.start_trial(req.video_id, req.conditions, req.campaign_id, req.point,
                                   req.point_index, req.variant)
        except Exception as exc:
            raise _bad(exc) from exc

    @r.get("/trials/active", summary="Active trial")
    async def active_trial():
        t = lab.active_trial
        return {"trial": lab.trial_public(t) if t else None, "playback": lab.playback_public()}

    @r.post("/trials/{trial_id}/stop", summary="Stop, analyze and save a trial")
    async def stop_trial(trial_id: str, req: StopRequest | None = None):
        try:
            rec = lab.stop_trial(trial_id, aborted=bool(req and req.aborted))
        except Exception as exc:
            raise _bad(exc) from exc
        return {"trial": rec, "row": lab._row(rec)}

    @r.get("/trials", summary="All saved trials (flattened rows)")
    async def trials():
        return {"trials": lab.list_trials()}

    @r.get("/trials/{trial_id}", summary="Full trial record")
    async def trial(trial_id: str):
        rec = lab.get_trial(trial_id)
        if not rec:
            raise HTTPException(status_code=404, detail="Unknown trial")
        return rec

    @r.get("/trials/{trial_id}/samples.csv", summary="Raw samples of a trial")
    async def trial_csv(trial_id: str):
        path = lab.trial_samples_path(trial_id)
        if not path:
            raise HTTPException(status_code=404, detail="Unknown trial")
        return FileResponse(path, media_type="text/csv", filename=f"{trial_id}.csv")

    @r.post("/trials/{trial_id}/reanalyze", summary="Re-run the offline analysis")
    async def reanalyze(trial_id: str):
        try:
            return lab.reanalyze_trial(trial_id)
        except Exception as exc:
            raise _bad(exc) from exc

    @r.delete("/trials/{trial_id}", summary="Delete a trial")
    async def delete_trial(trial_id: str):
        if not lab.delete_trial(trial_id):
            raise HTTPException(status_code=404, detail="Unknown trial")
        return {"status": "ok"}

    @r.post("/analyze", summary="Analyze an uploaded capture CSV")
    async def analyze(req: AnalyzeRequest):
        try:
            return lab.analyze_csv(req.csv, req.config, req.video_id, req.beacon_id, req.start)
        except Exception as exc:
            raise _bad(exc) from exc

    # --------------------------------------------------------- campaigns
    @r.post("/campaigns", summary="Create a parameter-sweep campaign (queues renders)")
    async def create_campaign(req: CampaignRequest):
        try:
            return lab.create_campaign(req.name, req.base_params, req.sweep, req.trials_per_point,
                                       req.beacon_ids, req.random_ids, req.conditions,
                                       req.condition_sweep, req.fixed_conditions,
                                       req.description, req.baseline_passes,
                                       req.baseline_setup)
        except Exception as exc:
            raise _bad(exc) from exc

    @r.get("/campaigns", summary="List campaigns")
    async def campaigns():
        return {"campaigns": lab.list_campaigns()}

    @r.get("/campaigns/{campaign_id}", summary="Campaign status")
    async def campaign(campaign_id: str):
        st = lab.campaign_status(campaign_id)
        if not st:
            raise HTTPException(status_code=404, detail="Unknown campaign")
        return st

    @r.get("/campaigns/{campaign_id}/next", summary="Next point to play")
    async def campaign_next(campaign_id: str, only: str = ""):
        """``only``: JSON object of setup conditions (e.g. ``{"distance_cm": 35}``);
        only points (and baseline passes) in a matching setup are returned."""
        try:
            return lab.next_campaign_point(campaign_id, json.loads(only) if only else None)
        except Exception as exc:
            raise _bad(exc) from exc

    @r.delete("/campaigns/{campaign_id}", summary="Delete a campaign (trials are kept)")
    async def delete_campaign(campaign_id: str):
        if not lab.delete_campaign(campaign_id):
            raise HTTPException(status_code=404, detail="Unknown campaign")
        return {"status": "ok"}

    # ----------------------------------------------------------- results
    @r.get("/results", summary="Aggregated results for curves")
    async def results(x: str = "amplitude_pct", series: str | None = None,
                      campaign_id: str | None = None, input_source: str | None = None,
                      include_aborted: bool = False):
        rows = lab.results_rows(campaign_id, include_aborted, input_source)
        agg = lab.aggregate(rows, x, series or None)
        columns = sorted({k for row in rows for k in row})
        return {**agg, "columns": columns}

    @r.get("/results.csv", summary="All trial rows as CSV (for pandas / notebooks)")
    async def results_csv(campaign_id: str | None = None, include_aborted: bool = False):
        rows = lab.results_rows(campaign_id, include_aborted)
        return Response(
            content=lab.rows_to_csv(rows), media_type="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="beacon_results_{int(time.time())}.csv"'},
        )

    return r
