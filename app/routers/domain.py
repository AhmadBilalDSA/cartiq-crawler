from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from pydantic import BaseModel, validator
from datetime import datetime
import re

from database import get_db
from models.domain import Domain, DomainSettings, RateLimitType
from models.crawl import URL, URLType

router = APIRouter(prefix="/domain", tags=["domain"])
class DomainResponse(BaseModel):
    id: int
    domain: str
    slug: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class DomainSettingsResponse(BaseModel):
    sitemap_frequency: Optional[int]
    page_frequency: Optional[int]
    rate_limit_type: RateLimitType
    rate_limit_value: int

    class Config:
        from_attributes = True

class DomainDetailResponse(BaseModel):
    id: int
    domain: str
    slug: str
    created_at: datetime
    updated_at: datetime
    settings: Optional[DomainSettingsResponse]

    class Config:
        from_attributes = True

@router.get("/{domain}", response_model=DomainDetailResponse)
async def get_domain_details(
    domain: str,
    db: AsyncSession = Depends(get_db)
):
    # Get domain
    domain_obj = await db.query(Domain).filter(Domain.domain == domain).first()
    if not domain_obj:
        raise HTTPException(status_code=404, detail="Domain not found")

    # Get associated settings
    settings = await db.query(DomainSettings).filter(DomainSettings.domain_id == domain_obj.id).first()

    # Attach settings to domain object
    domain_obj.settings = settings

    return domain_obj

@router.post("/{domain}/toggle-status")
async def toggle_domain_status(
    domain: str,
    db: AsyncSession = Depends(get_db)
):
    # Get domain
    domain_obj = await db.query(Domain).filter(Domain.domain == domain).first()
    if not domain_obj:
        raise HTTPException(status_code=404, detail="Domain not found")

    # Toggle is_active status
    domain_obj.is_active = not domain_obj.is_active
    await db.commit()
    
    return {
        "message": f"Domain {'activated' if domain_obj.is_active else 'deactivated'} successfully",
        "is_active": domain_obj.is_active
    } 