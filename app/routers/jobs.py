from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional, Any
from pydantic import BaseModel, Field
from datetime import datetime
from arq.connections import create_pool, RedisSettings
import os
from dotenv import load_dotenv

from database import get_db
from utils.validation import PaginationParams

# Load environment variables
load_dotenv()

router = APIRouter(
    prefix="/jobs",
    tags=["jobs"]
)

# Redis settings from environment
REDIS_SETTINGS = RedisSettings(
    host=os.getenv("REDIS_HOST", "localhost"),
    port=int(os.getenv("REDIS_PORT", "6379")),
    password=os.getenv("REDIS_PASSWORD", None),
    database=int(os.getenv("REDIS_DB", "0"))
)

# Schemas
class JobInfo(BaseModel):
    job_id: str = Field(..., description="Unique identifier for the job")
    function: str = Field(..., description="Name of the function to be executed")
    args: List[Any] = Field(..., description="Positional arguments for the function")
    kwargs: dict = Field(..., description="Keyword arguments for the function")
    score: int = Field(..., description="Unix timestamp when job should run")
    queue_name: str = Field(..., description="Name of the queue the job belongs to")

@router.get("/queued", response_model=List[JobInfo],
         summary="Get queued jobs",
         description="Retrieve all queued jobs from ARQ with optional queue name filtering and pagination.")
async def get_queued_jobs(
    queue_name: Optional[str] = Query(None, description="Filter jobs by queue name"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db)
):
    """
    Get all queued jobs from ARQ
    """
    try:
        # Create Redis pool
        redis = await create_pool(REDIS_SETTINGS)
        
        # Get queued jobs
        jobs = await redis.queued_jobs(queue_name=queue_name)
        
        # Convert to response model
        job_infos = []
        for job in jobs:
            job_infos.append(JobInfo(
                job_id=job.job_id,
                function=job.function,
                args=job.args,
                kwargs=job.kwargs,
                score=job.score,
                queue_name=queue_name or "default"
            ))
        
        return job_infos
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if 'redis' in locals():
            await redis.aclose() 