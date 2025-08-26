from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).parent.parent / "templates"))


@router.get("/", response_class=HTMLResponse, include_in_schema=False,
         summary="Homepage",
         description="Serve the main index page of the application.")
async def index(request: Request):
    """
    Serve the main index page
    
    Returns:
        HTMLResponse: The main index page
    """
    return templates.TemplateResponse("index.html", {"request": request})


@router.get("/ping", 
         summary="Ping endpoint",
         description="Simple endpoint to check if the service is running.",
         responses={200: {"description": "Service is running"}})
async def ping():
    """
    Ping endpoint to check if service is running
    
    Returns:
        Dict containing a success message
    """
    return {"message": "pong"}
