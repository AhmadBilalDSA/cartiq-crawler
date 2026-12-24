from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum

from database import get_db
from models.crawl import URL, URLType, CrawlStatus
from models.domain import Domain
from utils.validation import PaginationParams, validate_url_format

router = APIRouter(
    prefix="/urls",
    tags=["urls"]
)

# Schemas
class CrawlLogResponse(BaseModel):
    id: int
    status: CrawlStatus
    process_id: Optional[str] = None
    http_status: Optional[int] = None
    content_hash: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class ParserLogResponse(BaseModel):
    id: int
    parser_type: Optional[str] = None
    parser_status: Optional[str] = None
    parser_error_trace: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class URLBase(BaseModel):
    url: str
    url_type: URLType
    url_frequency: Optional[int] = None
    content_category: Optional[str] = None

class URLCreate(URLBase):
    pass

class URLResponse(URLBase):
    id: int
    url_hash: str
    domain_id: Optional[int] = None
    
    # Crawl related fields
    last_crawl_at: Optional[datetime] = None
    last_crawl_status: Optional[CrawlStatus] = None
    last_crawl_log: Optional[CrawlLogResponse] = None
    
    # Parser related fields
    last_parser_log: Optional[ParserLogResponse] = None
    
    # Timestamps
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# Endpoints
@router.get("/", response_model=List[URLResponse], 
         summary="Get all URLs",
         description="Retrieve URLs ordered by ascending ID, with pagination support.")
async def get_urls(
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db)
):
    """
    Get all URLs with pagination
    """
    query = select(URL).options(
        selectinload(URL.domain),
        selectinload(URL.last_crawl_log),
        selectinload(URL.last_parser_log)
    ).order_by(URL.id).offset(pagination.skip).limit(pagination.limit)
    result = await db.execute(query)
    urls = result.scalars().all()
    return urls


@router.get("/{domain_id}", response_model=List[URLResponse],
         summary="Get URLs by domain",
         description="Retrieve URLs for a domain ordered by ascending ID; an empty page returns an empty list.")
async def get_urls_by_domain(
    domain_id: int = Path(..., description="Domain ID to filter URLs by", ge=1),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db)
):
    """
    Get all URLs for a specific domain with pagination
    """
    if await db.get(Domain, domain_id) is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    query = select(URL).options(
        selectinload(URL.domain),
        selectinload(URL.last_crawl_log),
        selectinload(URL.last_parser_log)
    ).where(URL.domain_id == domain_id).order_by(URL.id).offset(pagination.skip).limit(pagination.limit)
    result = await db.execute(query)
    urls = result.scalars().all()
    return urls
