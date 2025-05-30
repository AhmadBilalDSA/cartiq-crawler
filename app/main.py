from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from routers import domain

app = FastAPI()

# Set up templates directory
templates = Jinja2Templates(directory="templates")

# Include routers
app.include_router(domain.router)

@app.get("/")
async def read_root(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})
