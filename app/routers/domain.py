from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from pydantic import BaseModel, validator
from datetime import datetime
import re

from database import get_db
from models.domain import Domain, DomainSettings, RateLimitType
from models.crawl import URL, URLType
import hashlib
import aiohttp

router = APIRouter(prefix="/domain", tags=["domain"])

def clean_domain(domain: str) -> str:
    """Clean and validate domain string.
    
    Args:
        domain: The domain string to clean
        
    Returns:
        Cleaned domain string without protocol
        
    Raises:
        ValueError: If domain is invalid
    """
    # Remove any protocol
    domain = re.sub(r'^https?://', '', domain)
    
    # Remove any path, query params, or fragments
    domain = domain.split('/')[0]
    
    # Remove any whitespace
    domain = domain.strip()
    
    # Basic domain validation
    if not re.match(r'^[a-zA-Z0-9][a-zA-Z0-9-]{1,61}[a-zA-Z0-9]\.[a-zA-Z]{2,}$', domain):
        raise ValueError("Invalid domain format")
        
    return domain.lower()

class DomainCreate(BaseModel):
    domain: str
    
    @validator('domain')
    def validate_domain(cls, v):
        try:
            return clean_domain(v)
        except ValueError as e:
            raise ValueError(str(e))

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
    # Domain is already validated and cleaned by Pydantic validator
    domain = domain_data.domain
    
    # Check if domain already exists
    existing_domain = await db.query(Domain).filter(Domain.domain == domain).first()
    if existing_domain:
        raise HTTPException(status_code=400, detail="Domain already exists")

    # Create new domain
    domain_obj = Domain(
        domain=domain,
        slug=domain.replace(".", "-"),
        is_active=False  # Set is_active to False initially
    )
    db.add(domain_obj)
    await db.flush()

    # Create default settings with rate limit
    settings = DomainSettings(
        domain_id=domain_obj.id,
        sitemap_frequency=3600,  # 1 hour default
        page_frequency=60,  # 1 minute default
        rate_limit_type=RateLimitType.MINUTE,
        rate_limit_value=100
    )
    db.add(settings)

    sitemap_url = f"https://{domain}/sitemap.xml"
    robots_url = f"https://{domain}/robots.txt"
    
    # Get robots.txt using aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.get(robots_url) as response:
            content = await response.text()
    
    # if not content the set default sitemap url
    if content:
        # Parse robots.txt, handle all cases
        sitemap_url = content.split("Sitemap: ")[1].strip()
    
    url_hash = hashlib.md5(sitemap_url.encode()).hexdigest()
    sitemap_url_obj = URL(
        url=sitemap_url,
        url_type=URLType.SITEMAP,
        url_hash=url_hash,
        url_frequency=settings.sitemap_frequency,
        domain_id=domain_obj.id,
        content_category='sitemap'
    )
    db.add(sitemap_url_obj)

    await db.commit()
    await db.refresh(domain_obj)
    return domain_obj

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