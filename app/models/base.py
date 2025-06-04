from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy import Column, DateTime, String, Boolean, Integer
from sqlalchemy.sql import func

import random
import string

def generated_id():
    """
    Generates a YouTube-like ID (11 characters long, URL-safe)
    YouTube IDs are base64 encoded but use URL-safe characters
    """
    # YouTube uses a mix of letters (both cases), numbers, and some special characters
    chars = string.ascii_letters + string.digits + '-_'
    # Generate 11 random characters
    return ''.join(random.choice(chars) for _ in range(11)) 

Base = declarative_base()

class BaseModel(Base):
    __abstract__ = True
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    is_active = Column(Boolean, default=True)
    is_deleted = Column(Boolean, default=False)
    virtual_id = Column(String(11), default=generated_id, unique=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), index=True)

    def __repr__(self):
        return f"<{self.__class__.__name__} {self.id}>"