from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from routers import domain, logs, urls, jobs, base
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


app = FastAPI(title="CartIQ Crawler",
    description="API for managing crawler",
    version="1.0.0",
    lifespan=lifespan)

# Set up templates directory
templates = Jinja2Templates(directory="templates")

# Include routers
app.include_router(base.router)
app.include_router(domain.router)
app.include_router(logs.router)
app.include_router(urls.router)
app.include_router(jobs.router)