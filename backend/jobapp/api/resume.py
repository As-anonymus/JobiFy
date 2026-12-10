from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from jobapp.api.schemas import ResumeOut
from jobapp.auth import require_owner

router = APIRouter(prefix="/api", tags=["resume"], dependencies=[Depends(require_owner)])


@router.get("/resume", response_model=ResumeOut)
def resume_info(request: Request):
    path = request.app.state.settings.resume_path
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Resume not found")
    st = path.stat()
    return {"name": path.name, "size_bytes": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)}
