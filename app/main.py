from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.docs import get_swagger_ui_html
from pathlib import Path
from routers import domain, logs, urls, jobs, base, monitoring
from contextlib import asynccontextmanager
from services.sync_domains import sync_domains
import logging

# Set up logging
logger = logging.getLogger(__name__)

# FastAPI setup
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Add any startup initialization here
    logger.info("Starting application initialization...")
    await sync_domains()
    logger.info("Domain sync completed")
    yield
    # Add any cleanup code here


app = FastAPI(
    title="CartIQ Crawler",
    description="API for managing web crawler operations, including domain management, URL tracking, and crawl monitoring.",
    version="1.0.0",
    lifespan=lifespan,
    contact={
        "name": "CartIQ Support",
        "email": "support@cartiq.net",
    },
    license_info={
        "name": "MIT License",
        "url": "https://opensource.org/licenses/MIT",
    },
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json"
)

# Set up templates directory
from pathlib import Path
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

# Include routers
app.include_router(base.router)
app.include_router(domain.router)
app.include_router(logs.router)
app.include_router(urls.router)
app.include_router(jobs.router)
app.include_router(monitoring.router)

# Custom documentation endpoint
@app.get("/documentation", include_in_schema=False)
async def custom_swagger_ui_html():
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=app.title + " - Swagger UI",
        oauth2_redirect_url="/docs/oauth2-redirect",
        init_oauth=None,
    )