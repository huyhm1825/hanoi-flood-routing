"""Opt-in research inference. No telemetry, hazard snapshot or database writes."""
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from pathlib import Path
import sys
from threading import Lock

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime

logger=logging.getLogger(__name__)


class HistoryRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    decision_at: AwareDatetime
    history_cm: list[float]=Field(min_length=6,max_length=6)
    history_at: list[AwareDatetime]=Field(min_length=6,max_length=6)
    bundle_sha256: str=Field(pattern=r'^[a-f0-9]{64}$')


def create_research_router(settings,loader=None):
    router=APIRouter(prefix='/api/research',tags=['research'])
    lock=Lock();cached=None

    def get_bundle():
        nonlocal cached
        if not settings.research_enabled:
            raise HTTPException(503,'Research inference is disabled')
        with lock:
            if cached is None:
                try:
                    if loader is not None:cached=loader()
                    else:
                        root=Path(__file__).resolve().parents[2]
                        if str(root) not in sys.path:sys.path.insert(0,str(root))
                        from research.bundle import BUNDLE, ResearchBundle
                        cached=(ResearchBundle(),hashlib.sha256((BUNDLE/'manifest.json').read_bytes()).hexdigest())
                except Exception:
                    logger.exception('Research bundle unavailable or invalid')
                    raise HTTPException(503,'Research bundle is missing or failed validation')
            return cached

    @router.get('/model')
    def metadata():
        model,checksum=get_bundle()
        return {'manifest':model.manifest,'bundle_sha256':checksum}

    @router.post('/predict')
    def inference(request:HistoryRequest):
        model,checksum=get_bundle()
        if request.bundle_sha256!=checksum:
            raise HTTPException(409,'Replay and server model versions differ')
        at=request.decision_at.astimezone(timezone.utc)
        if at.second or at.microsecond or at.minute%5:
            raise HTTPException(422,'Decision must end a UTC five-minute bin')
        if any(value<0 or value>10000 for value in request.history_cm):
            raise HTTPException(422,'Depth must be between 0 and 10000 cm')
        times=[t.astimezone(timezone.utc) for t in request.history_at]
        if times!=[at-timedelta(minutes=5*i) for i in range(6)]:
            return {'status':'insufficient_history','prediction_cm':None,'bundle_sha256':checksum}
        try:
            result=model.predict_history(request.history_cm,times,at)
        except (ValueError,TypeError) as error:
            raise HTTPException(422,str(error)) from error
        return {**result,'bundle_sha256':checksum,'mode':'research_history_inference','saved_to_database':False}

    return router
