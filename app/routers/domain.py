from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional
from pydantic import BaseModel, validator, Field
from datetime import datetime
import re

from database import get_db
from models.domain import Domain, DomainSettings, RateLimitType
from models.crawl import URL, URLType
from utils.validation import validate_domain_name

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
    domain: str = Path(..., description="Domain name to retrieve details for"),
    db: AsyncSession = Depends(get_db)
):
    # Validate domain name
    domain = validate_domain_name(domain)
    
    # Get domain
    stmt = select(Domain).where(Domain.domain == domain)
    result = await db.execute(stmt)
    domain_obj = result.scalar_one_or_none()
    if not domain_obj:
        raise HTTPException(status_code=404, detail="Domain not found")

    # Get associated settings
    stmt = select(DomainSettings).where(DomainSettings.domain_id == domain_obj.id)
    result = await db.execute(stmt)
    settings = result.scalar_one_or_none()

    return DomainDetailResponse(
        id=domain_obj.id,
        domain=domain_obj.domain,
        slug=domain_obj.slug,
        created_at=domain_obj.created_at,
        updated_at=domain_obj.updated_at,
        settings=(
            DomainSettingsResponse.model_validate(settings) if settings is not None else None
        ),
    )

@router.post("/{domain}/toggle-status")
async def toggle_domain_status(
    domain: str = Path(..., description="Domain name to toggle status for"),
    db: AsyncSession = Depends(get_db)
):
    # Validate domain name
    domain = validate_domain_name(domain)
    
    # Get domain
    stmt = select(Domain).where(Domain.domain == domain)
    result = await db.execute(stmt)
    domain_obj = result.scalar_one_or_none()
    if not domain_obj:
        raise HTTPException(status_code=404, detail="Domain not found")

    # Toggle is_active status
    domain_obj.is_active = not domain_obj.is_active
    await db.commit()
    
    return {
        "message": f"Domain {'activated' if domain_obj.is_active else 'deactivated'} successfully",
        "is_active": domain_obj.is_active
    } 