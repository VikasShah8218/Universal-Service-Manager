from fastapi import APIRouter, Depends, Query, Request

from app.runtime.services import Engine, get_engine
from app.trains.models import TrainRun
from app.trains.schemas import TrainResultOut, TrainRunOut
from utilities.security import actor, require_token

router = APIRouter(prefix="/api/v1/projects/{project_id}/services/{service_id}/trains", tags=["Trains"],
                   dependencies=[Depends(require_token)])


@router.post("/{name}/run", response_model=TrainResultOut)
async def run_train(project_id: str, service_id: str, name: str, request: Request,
                    engine: Engine = Depends(get_engine)):
    """Run a train stage (install, pre_start, ...) or a named action now. Waits until it finishes."""
    return await engine.run_train(project_id, service_id, name, actor(request))


@router.get("/runs", response_model=list[TrainRunOut])
async def train_runs(project_id: str, service_id: str, limit: int = Query(50, ge=1, le=500),
                     engine: Engine = Depends(get_engine)):
    """Recent train step executions, newest first."""
    engine.get_service(project_id, service_id)  # 404 for unknown services
    return await TrainRun.filter(project_id=project_id, service_id=service_id).order_by("-id").limit(limit)
