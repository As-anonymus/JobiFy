from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from jobapp.api.schemas import ResumeOut
from jobapp.auth import require_owner
from jobapp.db import get_session
from jobapp.resume_versions import resume_for

router = APIRouter(prefix="/api", tags=["resume"], dependencies=[Depends(require_owner)])


@router.get("/resume", response_model=ResumeOut)
def resume_info(request: Request, session: Session = Depends(get_session)):
    """The resume JobiFy uses now (the default version)."""
    path = resume_for(session, None, request.app.state.settings)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Resume not found")
    st = path.stat()
    return {"name": path.name, "size_bytes": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)}
