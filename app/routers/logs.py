from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, desc
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime

from database import get_db
from models.crawl import CrawlLog, ParserLog, URL
from models.domain import Domain

router = APIRouter(prefix="/logs", tags=["logs"])

class LogBase(BaseModel):
    id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class CrawlLogResponse(LogBase):
    url_id: int
    status: str
    process_id: Optional[str]
    http_status: Optional[int]
    content_hash: Optional[str]
    url: str
    domain: str

class ParserLogResponse(LogBase):
    url_id: int
    parser_type: Optional[str]
    parser_status: Optional[str]
    parser_error_trace: Optional[str]
    url: str
    domain: str

@router.get("/crawl", response_model=List[CrawlLogResponse])
async def get_crawl_logs(
    domain: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """Get crawl logs with optional domain filtering"""
    query = select(CrawlLog, URL.url, Domain.domain).join(
        URL, CrawlLog.url_id == URL.id
    ).join(
        Domain, URL.domain_id == Domain.id
    )

    if domain:
        query = query.where(Domain.domain == domain)

    query = query.order_by(desc(CrawlLog.created_at)).offset(offset).limit(limit)
    
    result = await db.execute(query)
    logs = result.all()
    
    return [
        CrawlLogResponse(
            id=log[0].id,
            created_at=log[0].created_at,
            updated_at=log[0].updated_at,
            url_id=log[0].url_id,
            status=log[0].status,
            process_id=log[0].process_id,
            http_status=log[0].http_status,
            content_hash=log[0].content_hash,
            url=log[1],
            domain=log[2]
        )
        for log in logs
    ]

@router.get("/crawl/{domain}", response_model=List[CrawlLogResponse])
async def get_domain_crawl_logs(
    domain: str,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """Get crawl logs for a specific domain"""
    return await get_crawl_logs(domain=domain, limit=limit, offset=offset, db=db)

@router.get("/parse", response_model=List[ParserLogResponse])
async def get_parser_logs(
    domain: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """Get parser logs with optional domain filtering"""
    query = select(ParserLog, URL.url, Domain.domain).join(
        URL, ParserLog.url_id == URL.id
    ).join(
        Domain, URL.domain_id == Domain.id
    )

    if domain:
        query = query.where(Domain.domain == domain)

    query = query.order_by(desc(ParserLog.created_at)).offset(offset).limit(limit)
    
    result = await db.execute(query)
    logs = result.all()
    
    return [
        ParserLogResponse(
            id=log[0].id,
            created_at=log[0].created_at,
            updated_at=log[0].updated_at,
            url_id=log[0].url_id,
            parser_type=log[0].parser_type,
            parser_status=log[0].parser_status,
            parser_error_trace=log[0].parser_error_trace,
            url=log[1],
            domain=log[2]
        )
        for log in logs
    ]

@router.get("/parse/{domain}", response_model=List[ParserLogResponse])
async def get_domain_parser_logs(
    domain: str,
    limit: int = 100,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """Get parser logs for a specific domain"""
    return await get_parser_logs(domain=domain, limit=limit, offset=offset, db=db) 