# CartIQ Crawler

[![CI](https://github.com/cartiq-ai/cartiq-crawler/actions/workflows/ci.yml/badge.svg)](https://github.com/cartiq-ai/cartiq-crawler/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/cartiq-ai/cartiq-crawler)](LICENSE)

CartIQ Crawler is an intelligent web crawling and data extraction system designed for e-commerce domains. It automatically discovers URLs through sitemap parsing and uses local LLMs to classify and extract structured data from HTML pages.

## Key Features

- **Automatic Sitemap Discovery**: Automatically finds and processes sitemap.xml files to discover URLs
- **Intelligent HTML Classification**: Uses local LLMs to classify HTML pages (product, category, homepage, etc.)
- **Structured Data Extraction**: Extracts product information using local LLMs in instruct mode
- **Flexible Content Processing**: Handles multiple content types with appropriate parsers
- **Self-Contained AI**: Uses local GGUF models with llama-cpp-python - no external API dependencies
- **Distributed Architecture**: Built with FastAPI, [FastWorker](https://github.com/neul-labs/fastworker) (brokerless task queue), and Redis for scalable crawling
- **Rate Limiting**: Respects domain-specific rate limits to be a good web citizen

## Use Cases

### 1. E-commerce Product Data Extraction
- Discover product pages automatically through sitemaps
- Classify pages to identify product content
- Extract structured product information (title, price, description, etc.)

### 2. Competitor Analysis
- Monitor competitor websites for product changes
- Track pricing and inventory updates
- Analyze product catalogs and categories

### 3. Market Research
- Discover new products and trends
- Analyze product attributes and specifications
- Track brand presence across domains

## Architecture Overview

```
[Domain Setup] 
    ↓
[Sitemap Discovery] → [Sitemap URLs] → [Sitemap Parser] → [More URLs]
    ↓
[HTML Pages] → [LLM Classification] → [Content-Type Routing] → [Appropriate Parser]
```

1. **Sitemap Processing**: Automatic discovery and parsing of sitemap.xml files
2. **HTML Classification**: Local LLM classifies HTML pages into content types
3. **Intelligent Routing**: Pages routed to appropriate parsers based on classification
4. **Data Extraction**: Product pages parsed for structured data extraction

## Prerequisites

- Python 3.11+
- Docker (recommended for deployment)
- Redis server
- At least 4GB RAM (for LLM model loading)

## Installation

### Option 1: Using Poetry (Development)

```bash
# Clone the repository
git clone https://github.com/cartiq-ai/cartiq-crawler.git
cd crawler

# Install dependencies
poetry install

# Set up environment variables
cp .env.example .env
# Edit .env to configure your settings
```

### Option 2: Using Docker (Production)

```bash
# Clone the repository
git clone https://github.com/cartiq-ai/cartiq-crawler.git
cd crawler

# Build and run with Docker
docker build -t cartiq-crawler .
docker run -p 8000:8000 cartiq-crawler
```

### Environment Configuration

Create a `.env` file with the following settings:

```env
# Database configuration
DATABASE_URL=sqlite+aiosqlite:///./crawl_data.db

# Redis configuration
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_PASSWORD=
REDIS_DB=0

# Worker configuration
WORKER_CONCURRENCY=4

# LLM Model configuration
LLM_MODEL_PATH=/app/models/tinyllama.gguf

# Logging configuration
LOG_LEVEL=INFO
LOG_FORMAT=text
```

`LOG_LEVEL` accepts the standard level names (`DEBUG`, `INFO`, `WARNING`,
`ERROR`, `CRITICAL`). `LOG_FORMAT` is `text` (default) or `json`, which emits
one JSON object per line (`timestamp`, `level`, `logger`, `message`,
`process`, plus `exc_info` and any `extra=` fields) for log pipelines such as
Loki, Elasticsearch, CloudWatch or Datadog. Logging is configured once per
process in `app/logging_config.py`; uvicorn/gunicorn logs use the same format.

## Responsible crawling

The crawler sends an identifiable `CartIQCrawler/<version>` User-Agent on every request. Configure `CRAWLER_USER_AGENT` and optionally `CRAWLER_CONTACT_URL` in the environment; see [Responsible crawling](docs/responsible-crawling.md) for identity, per-domain rate/frequency settings, robots.txt status, persisted page data and site-owner opt-out guidance.

## Domain Configuration

Add domain configurations in `fixtures/domains/` as JSON files. Every JSON file in
`app/fixtures/domains/` is validated by `tests/test_domain_fixtures.py`, which runs in CI, so an
invalid fixture fails the build before the domain can be skipped at startup:

```json
{
    "domain": "example.com",
    "settings": {
        "sitemap_frequency": 3600,
        "page_frequency": 60,
        "rate_limit_type": "MINUTE",
        "rate_limit_value": 100
    }
}
```

## Usage

### Starting the Application

```bash
# Start the web server
poetry run uvicorn app.main:app --host 0.0.0.0 --port 8000

# Start the worker processes
poetry run python app/worker_runner.py
```

### Using the API

1. **Access the API Documentation**: 
   - Swagger UI: `http://localhost:8000/docs`
   - ReDoc: `http://localhost:8000/redoc`

2. **Key Endpoints**:
   - `GET /`: Homepage with links to documentation
   - `GET /monitoring/health`: Health check endpoint
   - `GET /monitoring/metrics`: Application metrics
   - `GET /domain/{domain}`: Get domain details
   - `GET /urls/`: Get all URLs
   - `GET /logs/crawl`: Get crawl logs
   - `GET /logs/parse`: Get parse logs

### Monitoring and Management

```bash
# Check application health
curl http://localhost:8000/monitoring/health

# Check application liveness
curl http://localhost:8000/monitoring/live

# Check application readiness
curl http://localhost:8000/monitoring/ready

# Get application metrics
curl http://localhost:8000/monitoring/metrics

# Get system status
curl http://localhost:8000/monitoring/status
```

The `/monitoring/health` endpoint returns HTTP 503 when the database is unhealthy.

Use these Kubernetes probes to distinguish process liveness from application readiness:

```yaml
livenessProbe:
  httpGet:
    path: /monitoring/live
    port: 8000
  initialDelaySeconds: 10
  periodSeconds: 30

readinessProbe:
  httpGet:
    path: /monitoring/ready
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 10
  failureThreshold: 3
```

### Adding Domains

1. Create a JSON file in `fixtures/domains/` with domain configuration
2. Restart the application to sync domains
3. The system will automatically discover sitemaps and start crawling

## LLM Model Configuration

The system uses local GGUF models for classification and parsing:

### Default Model
- **TinyLlama**: Lightweight model included by default
- **Location**: `/app/models/tinyllama.gguf`
- **Size**: ~0.6GB

### Using Custom Models

1. Download your preferred GGUF model
2. Update `LLM_MODEL_PATH` in `.env`
3. Rebuild Docker image or restart application

### Supported Model Types
- LLaMA family models in GGUF format
- Mistral family models in GGUF format
- Any llama.cpp compatible models

## Data Flow

1. **Domain Initialization**: Domains loaded from fixtures with initial sitemap URLs
2. **Sitemap Discovery**: Sitemaps automatically parsed to discover more URLs
3. **Crawling**: URLs crawled based on configured frequencies
4. **Classification**: HTML pages classified using local LLM
5. **Parsing**: Content parsed based on classification results
6. **Data Storage**: Results stored in database for analysis

## Monitoring

The system provides comprehensive monitoring endpoints:

- **Health Checks**: Database connectivity, service status
- **Metrics**: URL counts, crawl statistics, parsing results
- **System Status**: CPU, memory, disk usage
- **Logs**: Detailed crawl and parse logs

## Development

### Running Tests

```bash
# Run syntax checks
python -m py_compile app/main.py

# Run specific tests (when available)
poetry run pytest
```

### Code Structure

```
app/
├── main.py                 # FastAPI application entry point
├── database.py             # Database configuration
├── worker/                 # Background worker functions
│   ├── main.py            # Worker configuration
│   └── functions/         # Individual worker functions
├── routers/                # API endpoints
├── models/                 # Database models
├── services/               # Business logic services
└── fixtures/              # Domain configuration files
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## Releasing

1. Move the `## [Unreleased]` entries in [CHANGELOG.md](CHANGELOG.md) into a new `## [X.Y.Z] - YYYY-MM-DD` section, bump `version` in `pyproject.toml`, and update the links at the bottom.
2. Tag the release commit `vX.Y.Z` and push the tag (`git tag vX.Y.Z && git push origin vX.Y.Z`).
3. The `Release` workflow creates the GitHub Release with that changelog section as its notes. It fails if the section is missing.

## Tests

```bash
pip install pytest pytest-asyncio "sqlalchemy[asyncio]>=2" aiosqlite fastapi pydantic python-dotenv
python -m pytest
```

The unit tests use a throwaway SQLite database and need no Redis, browser or model. Scripts in
`scripts/manual/` exercise the real services and are run by hand.

## License

MIT License - see LICENSE file for details

## Support

For issues and questions, please open an issue on the GitHub repository.
