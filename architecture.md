# CartIQ Crawler Architecture

## Overview
CartIQ Crawler is a web crawling and data extraction system designed to discover, crawl, and parse web content from e-commerce domains. The system uses a distributed architecture with asynchronous processing to efficiently handle large-scale crawling operations. The enhanced approach maintains flexibility for different content types while using LLM-based classification for intelligent routing.

## System Components

### 1. Core API (FastAPI)
The main application is built using FastAPI, providing RESTful endpoints for managing domains, URLs, and monitoring crawl operations.

#### Key Features:
- Domain management (activation/deactivation, settings)
- URL management and tracking
- Crawl and parser log retrieval
- Job queue monitoring
- Template-based frontend interface

### 2. Database Layer (SQLAlchemy)
Uses SQLAlchemy with async support for database operations.

#### Models:
- **Domain**: Represents e-commerce domains to crawl
- **DomainSettings**: Rate limiting and frequency settings per domain
- **URL**: Individual URLs to crawl (sitemaps or pages) with enhanced classification
- **CrawlLog**: Records of crawl attempts with status and content
- **ParserLog**: Records of parsing operations with extracted data

### 3. Worker System (ARQ)
Distributed task processing using Redis as a message broker.

#### Worker Functions:
- **scan_urls_for_crawl**: Periodically scans for URLs that need crawling based on frequency settings
- **crawl_url**: Fetches URL content and creates crawl logs
- **parse_url**: Classifies content using LLM and routes to appropriate parser
- **cleanup_old_logs**: Removes old log entries to manage database size

### 4. Services
Independent service modules for specialized functionality.

#### Service Components:
- **SitemapCrawler**: Discovers and processes sitemap files to extract URLs
- **LLMParseService**: Classifies web pages and extracts structured information using local LLM
- **RateLimiter**: Implements leaky bucket algorithm for rate limiting per domain
- **DomainSync**: Initializes domains from fixture files

### 5. Data Flow

1. **Domain Initialization**:
   - Domains are loaded from JSON fixtures in the `fixtures/domains` directory
   - Domain settings (rate limits, frequencies) are configured
   - Initial sitemap URLs are created

2. **URL Discovery**:
   - Sitemap crawler processes sitemap.xml files
   - URLs are extracted and stored in the database
   - All URLs start unclassified (`content_category = NULL`)

3. **Crawl Scheduling**:
   - Scanner periodically checks for URLs that need crawling
   - Respects domain-specific rate limits
   - Queues crawl jobs based on priority and availability

4. **Content Crawling and Classification**:
   - Worker fetches URL content
   - Content is compressed and stored in crawl logs
   - LLM classifies the content type (sitemap/product/category/homepage/blog/other)
   - URLs are marked with appropriate `content_category` and confidence score

5. **Content Parsing**:
   - Based on classification, content is routed to appropriate parser:
     - **Sitemap**: Parse to discover more URLs
     - **Product**: Extract structured product information
     - **Other**: No parsing required (classification only)

## Technology Stack
- **Framework**: FastAPI (Python)
- **Database**: SQLAlchemy async ORM with SQLite/PostgreSQL support
- **Task Queue**: ARQ with Redis
- **HTTP Client**: aiohttp
- **Template Engine**: Jinja2
- **AI Services**: llama-cpp-python with GGUF models for local LLM processing
- **Containerization**: Docker with multi-stage build

## Deployment Architecture
- Docker-based deployment with Captain definition
- Multi-process setup using PM2
- Connection pooling with PgBouncer for PostgreSQL
- Environment-based configuration using .env files

## Enhanced State Management

The system now uses an enhanced state management approach that maintains flexibility:

### URL Classification
- All URLs start with `content_category = NULL` (unclassified)
- After crawling, LLM classifies the content type with confidence scoring
- URLs are marked with appropriate category (sitemap/product/category/homepage/blog/other)
- Confidence scores (0-100) indicate classification reliability

### Flexible Parsing Workflow
- **Sitemap URLs**: Parsed to discover additional URLs, maintaining sitemap crawling capability
- **Product URLs**: Parsed to extract structured product information using LLM
- **Other URLs**: Classified only, no further parsing required
- Parser routing based on LLM classification results

### Data Model Relationships
```
Domain 1 -----> Many DomainSettings
Domain 1 -----> Many URLs
URL 1 -----> Many CrawlLogs
URL 1 -----> Many ParserLogs
URL 1 -----> 1 Last CrawlLog (FK)
URL 1 -----> 1 Last ParserLog (FK)
```