#!/usr/bin/env python3
import os
import re
from urllib.parse import urlparse

def parse_database_url(url):
    """Parse database URL into components using urllib"""
    if not url:
        raise ValueError("DATABASE_URL environment variable is not set")
    
    # Parse the URL
    parsed = urlparse(url)
    
    # Extract user and password from netloc
    if '@' in parsed.netloc:
        userinfo, hostinfo = parsed.netloc.split('@', 1)
        if ':' in userinfo:
            user, password = userinfo.split(':', 1)
        else:
            user, password = userinfo, ''
    else:
        user, password = '', ''
        hostinfo = parsed.netloc
    
    # Extract host and port from hostinfo
    if ':' in hostinfo:
        host, port = hostinfo.split(':', 1)
    else:
        host = hostinfo
        port = '5432'  # Default PostgreSQL port
    
    # Extract database name from path
    database = parsed.path.lstrip('/')
    
    return {
        'user': user,
        'password': password,
        'host': host,
        'port': port,
        'database': database
    }

def update_database_url():
    """Update DATABASE_URL to use pgbouncer"""
    try:
        # Get the original DATABASE_URL
        original_url = os.environ.get('DATABASE_URL')
        if not original_url:
            raise ValueError("DATABASE_URL environment variable is not set")

        # Parse the URL
        db_info = parse_database_url(original_url)
        
        # set db_user and db_password to db_info['user'] and db_info['password']
        db_user = db_info['user']
        db_password = db_info['password']

        # set the environment variables
        os.environ['DB_USER'] = db_user
        os.environ['DB_PASSWORD'] = db_password
        
        # Construct new URL for pgbouncer using the same credentials
        new_url = f"postgresql+asyncpg://{db_user}:{db_password}@localhost:6432/{db_info['database']}"
        
        # Update environment variable
        os.environ['DATABASE_URL'] = new_url
        
        # Print confirmation
        print(f"Successfully updated DATABASE_URL to: {new_url}")
        
        return new_url
        
    except Exception as e:
        print(f"Error updating database URL: {str(e)}")
        return None

if __name__ == "__main__":
    update_database_url()