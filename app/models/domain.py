from sqlalchemy import Column, Integer, String, DateTime
from models.base import Base

class Domain(Base):
    __tablename__ = "domains"
    id = Column(Integer, primary_key=True)
    domain = Column(String)
    sitemap_url = Column(String)
    created_at = Column(DateTime)
    updated_at = Column(DateTime)