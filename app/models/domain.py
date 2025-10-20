from sqlalchemy import Column, Integer, String, DateTime, Enum, Boolean
from .base import BaseModel
from sqlalchemy import ForeignKey
import enum
from sqlalchemy.orm import relationship

class Domain(BaseModel):
    __tablename__ = "domains"

    domain = Column(String, nullable=False)
    slug = Column(String, unique=True, nullable=False)

    # Relationships
    settings = relationship('DomainSettings', backref='domain')

    def __repr__(self):
        return f"<Domain(domain='{self.domain}')>"

class RateLimitType(enum.Enum):
    MINUTE = "minute"
    HOUR = "hour"
    DAY = "day"

class DomainSettings(BaseModel):
    __tablename__ = "domain_settings"

    domain_id = Column(Integer, ForeignKey('domains.id'))
    sitemap_frequency = Column(Integer)
    page_frequency = Column(Integer)
    rate_limit_type = Column(Enum(RateLimitType), nullable=False)
    rate_limit_value = Column(Integer)

    # JavaScript rendering settings
    enable_javascript_rendering = Column(Boolean, default=True)
    javascript_detection_threshold = Column(Integer, default=60)  # 0-100 confidence score

    def __repr__(self):
        return f"<DomainSettings(domain_id='{self.domain_id}', settings='{self.settings}')>"