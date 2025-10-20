#!/usr/bin/env python3
"""
Test script to verify CartIQ Crawler installation
"""

import sys
import os
from pathlib import Path

def test_installation():
    """Test if all required components are properly installed"""
    
    print("Testing CartIQ Crawler Installation...")
    print("=" * 50)
    
    # Test 1: Check Python version
    print(f"Python version: {sys.version}")
    if sys.version_info < (3, 11):
        print("❌ Python 3.11+ required")
        return False
    else:
        print("✅ Python version OK")
    
    # Test 2: Check if required modules can be imported
    required_modules = [
        'fastapi',
        'sqlalchemy',
        'aiohttp',
        'llama_cpp',
        'arq',
        'redis',
        'bs4',
        'pydantic'
    ]
    
    failed_imports = []
    for module in required_modules:
        try:
            __import__(module)
            print(f"✅ {module} imported successfully")
        except ImportError as e:
            print(f"❌ Failed to import {module}: {e}")
            failed_imports.append(module)
    
    if failed_imports:
        print(f"\n❌ Failed to import {len(failed_imports)} modules: {', '.join(failed_imports)}")
        return False
    
    # Test 3: Check project structure
    required_paths = [
        'app/main.py',
        'app/database.py',
        'app/worker/main.py',
        'app/routers/domain.py',
        'app/models/crawl.py',
        'app/services/llm_parse.py'
    ]
    
    missing_files = []
    for path in required_paths:
        if not os.path.exists(path):
            print(f"❌ Missing file: {path}")
            missing_files.append(path)
        else:
            print(f"✅ Found: {path}")
    
    if missing_files:
        print(f"\n❌ Missing {len(missing_files)} required files")
        return False
    
    # Test 4: Check if fixtures directory exists
    fixtures_dir = Path('app/fixtures/domains')
    if fixtures_dir.exists():
        domain_files = list(fixtures_dir.glob('*.json'))
        if domain_files:
            print(f"✅ Found {len(domain_files)} domain configuration files")
        else:
            print("⚠️  No domain configuration files found (this is OK for initial setup)")
    else:
        print("⚠️  Fixtures directory not found (this is OK for initial setup)")
    
    print("\n" + "=" * 50)
    print("✅ Installation verification completed successfully!")
    print("\nNext steps:")
    print("1. Copy .env.example to .env and configure settings")
    print("2. Add domain configuration files to app/fixtures/domains/")
    print("3. Run './start.sh' to start the application")
    print("4. Visit http://localhost:8000 to access the application")
    
    return True

if __name__ == "__main__":
    success = test_installation()
    sys.exit(0 if success else 1)