#!/bin/bash

# Start script for CartIQ crawler with FastQueue

echo "Starting CartIQ Crawler with FastQueue..."

# Load environment variables
if [ -f .env ]; then
    export $(cat .env | grep -v '^#' | xargs)
fi

# Function to kill background processes on exit
cleanup() {
    echo "Shutting down..."
    jobs -p | xargs -r kill
    wait
    echo "Shutdown complete"
}

# Set up trap for cleanup
trap cleanup EXIT INT TERM

# Start FastAPI server
echo "Starting FastAPI server..."
poetry run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
API_PID=$!

# Wait for API to start
sleep 3

# Start FastQueue worker
echo "Starting FastQueue worker..."
cd app
poetry run python fastqueue_worker.py &
WORKER_PID=$!

# Start scheduler for periodic tasks
echo "Starting task scheduler..."
poetry run python scheduler.py &
SCHEDULER_PID=$!

# Wait for all processes
echo "All services started. Press Ctrl+C to stop."
echo "API PID: $API_PID"
echo "Worker PID: $WORKER_PID"
echo "Scheduler PID: $SCHEDULER_PID"

wait