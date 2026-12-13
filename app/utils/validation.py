import re
from typing import Optional
from pydantic import BaseModel, validator, Field
from fastapi import HTTPException, status

class DomainValidationMixin:
    """Mixin class for domain-related validations"""
    
    @validator('domain')
    def validate_domain(cls, v):
        if not v:
            raise ValueError('Domain cannot be empty')
        
        # Remove protocol if present
        v = re.sub(r'^https?://', '', v)
        
        # Remove path, query params, or fragments
        v = v.split('/')[0]
        
        # Remove whitespace
        v = v.strip()
        
        # Validate domain format
        if not re.match(r'^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$', v):
            raise ValueError('Invalid domain format')
            
        return v.lower()

class URLValidationMixin:
    """Mixin class for URL-related validations"""
    
    @validator('url')
    def validate_url(cls, v):
        if not v:
            raise ValueError('URL cannot be empty')
            
        # Basic URL validation
        if not re.match(r'^https?://[^\s/$.?#].[^\s]*$', v):
            raise ValueError('Invalid URL format')
            
        return v

class PaginationParams(BaseModel):
    """Common pagination parameters"""
    skip: int = Field(0, ge=0, description="Number of items to skip")
    limit: int = Field(100, ge=1, le=1000, description="Number of items to return (max 1000)")
    
    class Config:
        allow_population_by_field_name = True

class DomainPathParams(BaseModel):
    """Path parameters for domain endpoints"""
    domain: str = Field(..., description="Domain name")
    
    @validator('domain')
    def validate_domain(cls, v):
        if not v:
            raise ValueError('Domain cannot be empty')
        
        # Remove protocol if present
        v = re.sub(r'^https?://', '', v)
        
        # Remove path, query params, or fragments
        v = v.split('/')[0]
        
        # Remove whitespace
        v = v.strip()
        
        # Validate domain format
        if not re.match(r'^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$', v):
            raise ValueError('Invalid domain format')
            
        return v.lower()

def validate_domain_name(domain: str) -> str:
    """Validate and normalize domain name"""
    if not domain:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Domain cannot be empty"
        )
    
    # Remove protocol if present
    domain = re.sub(r'^https?://', '', domain)
    
    # Remove path, query params, or fragments
    domain = domain.split('/')[0]
    
    # Remove whitespace
    domain = domain.strip()
    
    # Validate domain format
    if not re.match(r'^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$', domain):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid domain format"
        )
        
    return domain.lower()

def validate_url_format(url: str) -> str:
    """Validate URL format"""
    if not url:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL cannot be empty"
        )
        
    # Basic URL validation
    if not re.match(r'^https?://[^\s/$.?#].[^\s]*$', url):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid URL format"
        )
        
    return url