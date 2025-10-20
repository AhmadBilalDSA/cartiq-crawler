#!/bin/bash

# CartIQ Crawler Start Script

echo "Starting CartIQ Crawler..."

# Check if we're in the right directory
if [ ! -f "pyproject.toml" ]; then
    echo "Error: pyproject.toml not found. Please run this script from the project root directory."
    exit 1
fi

# Check if poetry is installed
if ! command -v poetry &> /dev/null; then
    echo "Error: Poetry is not installed. Please install poetry first."
    exit 1
fi

# Install dependencies if needed
if [ ! -d ".venv" ]; then
    echo "Installing dependencies..."
    poetry install
fi

# Check if Redis is running
if ! command -v redis-cli &> /dev/null; then
    echo "Warning: redis-cli not found. Please ensure Redis is installed and running."
else
    if ! redis-cli ping &> /dev/null; then
        echo "Warning: Redis server is not running. Please start Redis server."
    fi
fi

# Start the application
echo "Starting FastAPI server on port 8000..."
poetry run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
API_PID=$!

echo "Starting worker processes..."
poetry run python app/worker_runner.py &
WORKER_PID=$!

echo "Application started!"
echo "API: http://localhost:8000"
echo "API Docs: http://localhost:8000/docs"
echo "Press Ctrl+C to stop"

# Wait for processes
wait $API_PID
wait $WORKER_PID