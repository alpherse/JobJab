"""Run full Trudvsem imports sequentially in a dedicated container."""
import logging
import os
import subprocess
import sys
import time

log = logging.getLogger("trudvsem")


def positive(name, default):
    value = int(os.getenv(name, default))
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


def run_cycle(queries, options):
    # Reconcile only after every query has completed, including overlapping searches.
    result = subprocess.run(
        [sys.executable, "-m", "app.sync_trudvsem", *(f"--query={q}" for q in queries), *options],
        check=False,
    )
    if result.returncode:
        log.error("Ошибка цикла синхронизации, код %d", result.returncode)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    phrases = os.getenv("TRUDVSEM_QUERIES", "python").split("|")
    queries = list(dict.fromkeys(q.strip() for q in phrases if q.strip()))
    if not queries:
        raise ValueError("TRUDVSEM_QUERIES must contain a query")
    interval = positive("TRUDVSEM_INTERVAL_HOURS", 6) * 3600
    size = positive("TRUDVSEM_PAGE_SIZE", 5)
    if size > 100:
        raise ValueError("TRUDVSEM_PAGE_SIZE must be at most 100")
    options = [
        "--page-size", str(size),
        "--timeout", str(positive("TRUDVSEM_TIMEOUT", 90)),
    ]
    mode = os.getenv("TRUDVSEM_LIFECYCLE", "report")
    options.extend(["--lifecycle", mode])
    if os.getenv("TRUDVSEM_PURGE", "false").lower() == "true":
        options.append("--purge")
    while True:
        started = time.monotonic()
        run_cycle(queries, options)
        # Skip missed slots instead of starting overlapping or catch-up imports.
        delay = interval - (time.monotonic() - started) % interval
        log.info("Следующий запуск через %.0f с", delay)
        time.sleep(delay)


if __name__ == "__main__":
    main()
