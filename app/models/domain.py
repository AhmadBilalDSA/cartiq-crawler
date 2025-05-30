from sqlalchemy import Column, Integer, String, DateTime, Enum
from models.base import BaseModel
from sqlalchemy import ForeignKey
import enum
from sqlalchemy.orm import relationship

class Domain(BaseModel):
    __tablename__ = "domains"

    domain = Column(String, nullable=False)
    slug = Column(String, unique=True, nullable=False)

    def __repr__(self):
        return f"<Domain(domain='{self.domain}')>"

class RateLimitType(enum.Enum):
    MINUTE = "minute"
    HOUR = "hour"
    DAY = "day"

class DomainRateLimit(BaseModel):
    __tablename__ = "domain_rate_limits"

    domain_id = Column(Integer, ForeignKey('domains.id'))

    rate_limit_type = Column(Enum(RateLimitType), nullable=False)
    rate_limit_value = Column(Integer)
    counter = Column(Integer)
    last_reset_at = Column(DateTime)

    # Relationships
    domain = relationship('Domain', backref='rate_limits')

    def __repr__(self):
        return f"<DomainRateLimit(domain_id='{self.domain_id}', rate_limit='{self.rate_limit}')>"
    
class DomainSettings(BaseModel):
    __tablename__ = "domain_settings"

    domain_id = Column(Integer, ForeignKey('domains.id'))
    sitemap_frequency = Column(Integer)
    page_frequency = Column(Integer)

    # Relationships
    domain = relationship('Domain', backref='settings')

    def __repr__(self):
        return f"<DomainSettings(domain_id='{self.domain_id}', settings='{self.settings}')>"