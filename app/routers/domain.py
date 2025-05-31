from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from pydantic import BaseModel
from datetime import datetime

from database import get_db
from models.domain import Domain, DomainSettings, RateLimitType

router = APIRouter(prefix="/domain", tags=["domain"])

class DomainCreate(BaseModel):
    domain: str

class DomainSettingsCreate(BaseModel):
    sitemap_frequency: Optional[int] = None
    page_frequency: Optional[int] = None
    rate_limit_type: Optional[RateLimitType] = None
    rate_limit_value: Optional[int] = None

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

@router.post("", response_model=DomainResponse)
async def create_domain(
    domain_data: DomainCreate,
    db: AsyncSession = Depends(get_db)
):
    # Check if domain already exists
    existing_domain = await db.query(Domain).filter(Domain.domain == domain_data.domain).first()
    if existing_domain:
        raise HTTPException(status_code=400, detail="Domain already exists")

    # Create new domain
    domain = Domain(
        domain=domain_data.domain,
        slug=domain_data.domain.replace(".", "-"),
        is_active=False  # Set is_active to False initially
    )
    db.add(domain)
    await db.flush()

    # Create default settings with rate limit
    settings = DomainSettings(
        domain_id=domain.id,
        sitemap_frequency=3600,  # 1 hour default
        page_frequency=60,  # 1 minute default
        rate_limit_type=RateLimitType.MINUTE,
        rate_limit_value=60
    )
    db.add(settings)

    await db.commit()
    await db.refresh(domain)
    return domain

@router.post("/{domain}/settings")
async def update_domain_settings(
    domain: str,
    settings: DomainSettingsCreate,
    db: AsyncSession = Depends(get_db)
):
    # Get domain
    domain_obj = await db.query(Domain).filter(Domain.domain == domain).first()
    if not domain_obj:
        raise HTTPException(status_code=404, detail="Domain not found")

    # Update settings
    domain_settings = await db.query(DomainSettings).filter(DomainSettings.domain_id == domain_obj.id).first()
    if domain_settings:
        for key, value in settings.dict(exclude_unset=True).items():
            setattr(domain_settings, key, value)
    else:
        domain_settings = DomainSettings(
            domain_id=domain_obj.id,
            **settings.dict(exclude_unset=True)
        )
        db.add(domain_settings)

    await db.commit()
    return {"message": "Settings updated successfully"}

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