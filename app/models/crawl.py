from sqlalchemy import Column, Integer, String, DateTime, Enum
from models.base import BaseModel
from sqlalchemy.orm import relationship
from sqlalchemy import ForeignKey
import enum

class URLType(enum.Enum):
    SITEMAP = "sitemap"
    PAGE = "page"

class CrawlStatus(enum.Enum):
    NEW = "new"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"
    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    NOT_FOUND = "not_found"

class URL(BaseModel):
    __tablename__ = "urls"

    url_type = Column(Enum(URLType), nullable=False) # sitemap, page
    url = Column(String, unique=True, nullable=False)
    url_hash = Column(String, unique=True, nullable=False, index=True)
    url_frequency = Column(Integer) # Seconds

    domain_id = Column(Integer, ForeignKey('domains.id'))

    last_crawl_log_id = Column(Integer, ForeignKey('crawl_logs.id'), nullable=True)
    last_crawl_log = relationship('CrawlLog', foreign_keys=[last_crawl_log_id], backref='last_url')
    last_crawl_at = Column(DateTime, nullable=True, index=True)
    last_crawl_status = Column(Enum(CrawlStatus), nullable=True)

    last_parser_log_id = Column(Integer, ForeignKey('parser_logs.id'), nullable=True)
    last_parser_log = relationship('ParserLog', foreign_keys=[last_parser_log_id], backref='last_url')

    # Content category (sitemap, product, category, etc.)
    content_category = Column(String, nullable=True)

    # Relationships
    domain = relationship('Domain', backref='urls')
    crawl_logs = relationship('CrawlLog', backref='url', foreign_keys='CrawlLog.url_id')
    parser_logs = relationship('ParserLog', backref='url', foreign_keys='ParserLog.url_id')

    def __repr__(self):
        return f"<CrawlURL(url='{self.url}')>"

class CrawlLog(BaseModel):
    __tablename__ = "crawl_logs"

    url_id = Column(Integer, ForeignKey('urls.id'))
    
    status = Column(Enum(CrawlStatus), nullable=False)
    process_id = Column(String, nullable=True) # Process ID
    http_status = Column(Integer, nullable=True) # 200, 404, 500, etc.
    content_hash = Column(String, nullable=True) # Hash of the content
    compressed_content = Column(String, nullable=True) # Compressed content

    def __repr__(self):
        return f"<CrawlLog(status='{self.status}')>"

class ParserLog(BaseModel):
    __tablename__ = "parser_logs"

    url_id = Column(Integer, ForeignKey('urls.id'))

    # Parser
    parser_type = Column(String, nullable=True) # sitemap, product, category, etc.
    parser_status = Column(String, nullable=True) # Success, Failed
    parser_error_trace = Column(String, nullable=True) 
    parser_output = Column(String, nullable=True) 

    def __repr__(self):
        return f"<ParserLog(parser_status='{self.parser_status}')>"