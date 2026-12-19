from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Dict, Any
import psutil
import time
from datetime import datetime

from database import get_db
from models.domain import Domain
from models.crawl import URL, CrawlLog, ParserLog

router = APIRouter(
    prefix="/monitoring",
    tags=["monitoring"],
    responses={404: {"description": "Not found"}},
)

@router.get("/live")
async def live_check():
    return {"status": "alive"}


@router.get("/ready")
async def ready_check(request: Request, db: AsyncSession = Depends(get_db)):
    if not getattr(request.app.state, "startup_complete", False):
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "failed_check": "startup"},
        )

    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "failed_check": "database"},
        )

    return {"status": "ready"}


@router.get("/health", 
         summary="Health check endpoint",
         description="Check the health status of the application and its dependencies.")
async def health_check(db: AsyncSession = Depends(get_db)):
    try:
        await db.execute(text("SELECT 1"))
        db_status = "healthy"
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"

    memory = psutil.virtual_memory()
    health = {
        "status": "healthy" if db_status == "healthy" else "unhealthy",
        "timestamp": datetime.utcnow().isoformat(),
        "services": {"database": db_status},
        "system": {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_percent": memory.percent,
            "memory_available": memory.available,
        },
    }

    return JSONResponse(
        status_code=200 if db_status == "healthy" else 503,
        content=health,
    )

@router.get("/metrics", 
         summary="Application metrics",
         description="Retrieve various metrics about the application's performance and data.")
async def get_metrics(db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """
    Get application metrics including counts of domains, URLs, and logs.
    
    Returns:
        Dict containing various metrics about the application.
    """
    try:
        # Count domains
        domain_count = await db.execute(select(func.count(Domain.id)))
        domain_count = domain_count.scalar()
        
        # Count URLs
        url_count = await db.execute(select(func.count(URL.id)))
        url_count = url_count.scalar()
        
        # Count crawl logs
        crawl_log_count = await db.execute(select(func.count(CrawlLog.id)))
        crawl_log_count = crawl_log_count.scalar()
        
        # Count parser logs
        parser_log_count = await db.execute(select(func.count(ParserLog.id)))
        parser_log_count = parser_log_count.scalar()
        
        # Get recent crawl activity (last 24 hours)
        twenty_four_hours_ago = datetime.utcnow().timestamp() - (24 * 60 * 60)
        recent_crawls = await db.execute(
            select(func.count(CrawlLog.id))
            .where(CrawlLog.created_at >= datetime.fromtimestamp(twenty_four_hours_ago))
        )
        recent_crawls = recent_crawls.scalar()
        
        return {
            "domains": domain_count,
            "urls": url_count,
            "crawl_logs": crawl_log_count,
            "parser_logs": parser_log_count,
            "recent_crawls_24h": recent_crawls,
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error retrieving metrics: {str(e)}")

@router.get("/status", 
         summary="System status",
         description="Get detailed system status including resource usage.")
async def system_status() -> Dict[str, Any]:
    """
    Get detailed system status including CPU, memory, and disk usage.
    
    Returns:
        Dict containing detailed system status information.
    """
    # CPU information
    cpu_percent = psutil.cpu_percent(interval=1)
    cpu_count = psutil.cpu_count()
    cpu_freq = psutil.cpu_freq()
    
    # Memory information
    memory = psutil.virtual_memory()
    
    # Disk information
    disk = psutil.disk_usage('/')
    
    # Network information
    net_io = psutil.net_io_counters()
    
    return {
        "cpu": {
            "percent": cpu_percent,
            "count": cpu_count,
            "frequency": cpu_freq.current if cpu_freq else None
        },
        "memory": {
            "total": memory.total,
            "available": memory.available,
            "percent": memory.percent,
            "used": memory.used,
            "free": memory.free
        },
        "disk": {
            "total": disk.total,
            "used": disk.used,
            "free": disk.free,
            "percent": (disk.used / disk.total) * 100 if disk.total > 0 else 0
        },
        "network": {
            "bytes_sent": net_io.bytes_sent,
            "bytes_recv": net_io.bytes_recv,
            "packets_sent": net_io.packets_sent,
            "packets_recv": net_io.packets_recv
        },
        "timestamp": datetime.utcnow().isoformat()
    }