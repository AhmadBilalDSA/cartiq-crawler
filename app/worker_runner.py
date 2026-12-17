from arq.worker import run_worker
from logging_config import configure_logging
from worker.main import WorkerSettings

if __name__ == "__main__":
    configure_logging()
    run_worker(WorkerSettings)
