from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.docs import get_swagger_ui_html
from pathlib import Path
from routers import domain, logs, urls, base, monitoring, fastqueue_jobs
# from routers import jobs  # Old ARQ-based jobs router - disabled for FastQueue migration
from contextlib import asynccontextmanager
from services.sync_domains import sync_domains
from services.fastqueue_service import get_fastqueue_service, shutdown_fastqueue_service
from services.javascript_renderer import get_js_renderer, shutdown_js_renderer
from services.browser_pool import get_browser_pool, shutdown_browser_pool
import logging

from logging_config import configure_logging

configure_logging()
logger = logging.getLogger(__name__)

# FastAPI setup
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.startup_complete = False

    # Add any startup initialization here
    logger.info("Starting application initialization...")
    await sync_domains()
    logger.info("Domain sync completed")

    # Initialize FastQueue service
    logger.info("Initializing FastQueue service...")
    await get_fastqueue_service()
    logger.info("FastQueue service initialized")

    # Initialize JavaScript renderer and browser pool (lazy initialization in background)
    logger.info("JavaScript renderer and browser pool will be initialized on first use")

    app.state.startup_complete = True
    yield

    # Add any cleanup code here
    app.state.startup_complete = False
    logger.info("Shutting down services...")
    await shutdown_fastqueue_service()
    await shutdown_js_renderer()
    await shutdown_browser_pool()
    logger.info("Application shutdown completed")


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
# app.include_router(jobs.router)  # Old ARQ-based jobs router - disabled
app.include_router(fastqueue_jobs.router)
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