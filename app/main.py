from fastapi import FastAPI, Query, HTTPException
from typing import Optional, List
import aiosqlite
from datetime import datetime
import json
from pathlib import Path
from pydantic import BaseModel

app = FastAPI(title="CartIQ Crawl API")

class PaginatedResponse(BaseModel):
    items: List[dict]
    total: int
    page: int
    page_size: int
    total_pages: int

async def get_db_connection(domain: str, db_name: str):
    data_dir = Path("../data")
    domain_dir = data_dir / domain
    db_path = str(domain_dir / db_name)
    
    if not domain_dir.exists():
        raise HTTPException(status_code=404, detail=f"Domain {domain} not found")
    
    return aiosqlite.connect(db_path)

@app.get("/{domain}/products", response_model=PaginatedResponse)
async def get_products(
    domain: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    search: Optional[str] = None,
    sort_by: str = Query("updated_at", regex="^(updated_at|price|title)$"),
    sort_order: str = Query("desc", regex="^(asc|desc)$")
):
    db = await get_db_connection(domain, "products.db")
    async with db:
        # Build query
        query = "SELECT * FROM products"
        count_query = "SELECT COUNT(*) FROM products"
        params = []
        
        if search:
            query += " WHERE url LIKE ? OR title LIKE ?"
            count_query += " WHERE url LIKE ? OR title LIKE ?"
            search_param = f"%{search}%"
            params.extend([search_param, search_param])
        
        # Add sorting
        query += f" ORDER BY {sort_by} {sort_order}"
        
        # Add pagination
        offset = (page - 1) * page_size
        query += " LIMIT ? OFFSET ?"
        params.extend([page_size, offset])
        
        # Get total count
        async with db.execute(count_query, params[:-2] if search else []) as cursor:
            total = (await cursor.fetchone())[0]
        
        # Get paginated results
        async with db.execute(query, params) as cursor:
            columns = [description[0] for description in cursor.description]
            items = [dict(zip(columns, row)) for row in await cursor.fetchall()]
        
        return PaginatedResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size
        )

@app.get("/{domain}/crawl/urls", response_model=PaginatedResponse)
async def get_urls(
    domain: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    search: Optional[str] = None,
    sort_by: str = Query("created_at", regex="^(created_at|last_modified|priority)$"),
    sort_order: str = Query("desc", regex="^(asc|desc)$")
):
    db = await get_db_connection(domain, "crawl_data.db")
    async with db:
        # Build query
        query = "SELECT * FROM urls"
        count_query = "SELECT COUNT(*) FROM urls"
        params = []
        
        if search:
            query += " WHERE url LIKE ?"
            count_query += " WHERE url LIKE ?"
            search_param = f"%{search}%"
            params.append(search_param)
        
        # Add sorting
        query += f" ORDER BY {sort_by} {sort_order}"
        
        # Add pagination
        offset = (page - 1) * page_size
        query += " LIMIT ? OFFSET ?"
        params.extend([page_size, offset])
        
        # Get total count
        async with db.execute(count_query, params[:-2] if search else []) as cursor:
            total = (await cursor.fetchone())[0]
        
        # Get paginated results
        async with db.execute(query, params) as cursor:
            columns = [description[0] for description in cursor.description]
            items = [dict(zip(columns, row)) for row in await cursor.fetchall()]
        
        return PaginatedResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size
        )

@app.get("/{domain}/crawl/queue", response_model=PaginatedResponse)
async def get_crawl_queue(
    domain: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    search: Optional[str] = None,
    sort_by: str = Query("updated_at", regex="^(updated_at|crawl_priority)$"),
    sort_order: str = Query("desc", regex="^(asc|desc)$")
):
    db = await get_db_connection(domain, "crawl_data.db")
    async with db:
        # Build query
        query = "SELECT * FROM crawl_queue"
        count_query = "SELECT COUNT(*) FROM crawl_queue"
        params = []
        
        if search:
            query += " WHERE url LIKE ?"
            count_query += " WHERE url LIKE ?"
            search_param = f"%{search}%"
            params.append(search_param)
        
        # Add sorting
        query += f" ORDER BY {sort_by} {sort_order}"
        
        # Add pagination
        offset = (page - 1) * page_size
        query += " LIMIT ? OFFSET ?"
        params.extend([page_size, offset])
        
        # Get total count
        async with db.execute(count_query, params[:-2] if search else []) as cursor:
            total = (await cursor.fetchone())[0]
        
        # Get paginated results
        async with db.execute(query, params) as cursor:
            columns = [description[0] for description in cursor.description]
            items = [dict(zip(columns, row)) for row in await cursor.fetchall()]
        
        return PaginatedResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size
        )

@app.get("/{domain}/crawl/logs", response_model=PaginatedResponse)
async def get_crawl_logs(
    domain: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    search: Optional[str] = None,
    sort_by: str = Query("created_at", regex="^(created_at)$"),
    sort_order: str = Query("desc", regex="^(asc|desc)$")
):
    db = await get_db_connection(domain, "crawl_logs.db")
    async with db:
        # Build query
        query = "SELECT * FROM crawl_log"
        count_query = "SELECT COUNT(*) FROM crawl_log"
        params = []
        
        if search:
            query += " WHERE url LIKE ? OR crawl_output LIKE ?"
            count_query += " WHERE url LIKE ? OR crawl_output LIKE ?"
            search_param = f"%{search}%"
            params.extend([search_param, search_param])
        
        # Add sorting
        query += f" ORDER BY {sort_by} {sort_order}"
        
        # Add pagination
        offset = (page - 1) * page_size
        query += " LIMIT ? OFFSET ?"
        params.extend([page_size, offset])
        
        # Get total count
        async with db.execute(count_query, params[:-2] if search else []) as cursor:
            total = (await cursor.fetchone())[0]
        
        # Get paginated results
        async with db.execute(query, params) as cursor:
            columns = [description[0] for description in cursor.description]
            items = [dict(zip(columns, row)) for row in await cursor.fetchall()]
        
        return PaginatedResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size
        )

@app.get("/{domain}/crawl/sitemaps", response_model=PaginatedResponse)
async def get_sitemaps(
    domain: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    search: Optional[str] = None,
    sort_by: str = Query("last_modified", regex="^(last_modified|created_at|priority)$"),
    sort_order: str = Query("desc", regex="^(asc|desc)$")
):
    db = await get_db_connection(domain, "crawl_data.db")
    async with db:
        # Build query
        query = "SELECT * FROM sitemaps"
        count_query = "SELECT COUNT(*) FROM sitemaps"
        params = []
        
        if search:
            query += " WHERE url LIKE ?"
            count_query += " WHERE url LIKE ?"
            search_param = f"%{search}%"
            params.append(search_param)
        
        # Add sorting
        query += f" ORDER BY {sort_by} {sort_order}"
        
        # Add pagination
        offset = (page - 1) * page_size
        query += " LIMIT ? OFFSET ?"
        params.extend([page_size, offset])
        
        # Get total count
        async with db.execute(count_query, params[:-2] if search else []) as cursor:
            total = (await cursor.fetchone())[0]
        
        # Get paginated results
        async with db.execute(query, params) as cursor:
            columns = [description[0] for description in cursor.description]
            items = [dict(zip(columns, row)) for row in await cursor.fetchall()]
        
        return PaginatedResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size
        )
