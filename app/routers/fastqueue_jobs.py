"""FastQueue-based job management router."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field
from datetime import datetime

from database import get_db
from utils.validation import PaginationParams
from services.fastqueue_service import get_fastqueue_service
from fastworker.tasks.models import TaskPriority

router = APIRouter(
    prefix="/fastqueue",
    tags=["fastqueue-jobs"]
)

# Schemas
class TaskSubmission(BaseModel):
    task_name: str = Field(..., description="Name of the task to submit")
    args: List[Any] = Field(default=[], description="Positional arguments for the task")
    kwargs: Dict[str, Any] = Field(default={}, description="Keyword arguments for the task")
    priority: str = Field(default="normal", description="Task priority: critical, high, normal, low")

class TaskSubmissionResponse(BaseModel):
    task_id: str = Field(..., description="Unique identifier for the submitted task")
    status: str = Field(..., description="Task submission status")
    message: str = Field(..., description="Submission result message")

@router.post("/submit", response_model=TaskSubmissionResponse,
           summary="Submit task to FastQueue",
           description="Submit a task to FastQueue workers with specified priority.")
async def submit_task(
    task: TaskSubmission,
    db: AsyncSession = Depends(get_db)
):
    """
    Submit a task to FastQueue workers.
    """
    try:
        # Map priority string to TaskPriority enum
        priority_map = {
            "critical": TaskPriority.CRITICAL,
            "high": TaskPriority.HIGH,
            "normal": TaskPriority.NORMAL,
            "low": TaskPriority.LOW
        }

        priority = priority_map.get(task.priority.lower(), TaskPriority.NORMAL)

        # Get FastQueue service
        fastqueue_service = await get_fastqueue_service()

        # Submit task
        result = await fastqueue_service.submit_task(
            task.task_name,
            *task.args,
            priority=priority,
            **task.kwargs
        )

        return TaskSubmissionResponse(
            task_id=result.task_id,
            status=result.status.value,
            message=f"Task {task.task_name} submitted successfully"
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/submit/scan", response_model=TaskSubmissionResponse,
           summary="Submit URL scan task",
           description="Submit a scan_urls_for_crawl task to discover URLs that need crawling.")
async def submit_scan_task(
    priority: str = Query("normal", description="Task priority"),
    db: AsyncSession = Depends(get_db)
):
    """
    Submit a URL scanning task.
    """
    try:
        # Map priority string to TaskPriority enum
        priority_map = {
            "critical": TaskPriority.CRITICAL,
            "high": TaskPriority.HIGH,
            "normal": TaskPriority.NORMAL,
            "low": TaskPriority.LOW
        }

        task_priority = priority_map.get(priority.lower(), TaskPriority.NORMAL)

        # Get FastQueue service
        fastqueue_service = await get_fastqueue_service()

        # Submit scan task
        result = await fastqueue_service.submit_task(
            'scan_urls_for_crawl',
            priority=task_priority
        )

        return TaskSubmissionResponse(
            task_id=result.task_id,
            status=result.status.value,
            message="URL scan task submitted successfully"
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/submit/cleanup", response_model=TaskSubmissionResponse,
           summary="Submit cleanup task",
           description="Submit a cleanup_old_logs task to clean up old log entries.")
async def submit_cleanup_task(
    priority: str = Query("low", description="Task priority"),
    db: AsyncSession = Depends(get_db)
):
    """
    Submit a cleanup task.
    """
    try:
        # Map priority string to TaskPriority enum
        priority_map = {
            "critical": TaskPriority.CRITICAL,
            "high": TaskPriority.HIGH,
            "normal": TaskPriority.NORMAL,
            "low": TaskPriority.LOW
        }

        task_priority = priority_map.get(priority.lower(), TaskPriority.LOW)

        # Get FastQueue service
        fastqueue_service = await get_fastqueue_service()

        # Submit cleanup task
        result = await fastqueue_service.submit_task(
            'cleanup_old_logs',
            priority=task_priority
        )

        return TaskSubmissionResponse(
            task_id=result.task_id,
            status=result.status.value,
            message="Cleanup task submitted successfully"
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/status",
          summary="Get FastQueue status",
          description="Get the status of the FastQueue service.")
async def get_fastqueue_status():
    """
    Get FastQueue service status.
    """
    try:
        fastqueue_service = await get_fastqueue_service()

        return {
            "status": "running" if fastqueue_service._started else "stopped",
            "discovery_address": fastqueue_service.discovery_address,
            "message": "FastQueue service is operational"
        }

    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "message": "FastQueue service unavailable"
        }