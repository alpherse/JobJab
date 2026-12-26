"""Run full Trudvsem imports sequentially in a dedicated container."""
import argparse
import fcntl
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

log = logging.getLogger("trudvsem")


def positive(name, default):
    value = int(os.getenv(name, default))
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


def run_cycle(queries, options):
    # The scheduler and docker compose exec --once share the container's /tmp.
    with open("/tmp/jobjab-trudvsem.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.warning("Сбор уже идёт, второй проход пропущен")
            return 1
        log.info("Начинаю сбор, поисковых фраз: %d", len(queries))
        result = subprocess.run(
            [sys.executable, "-m", "app.sync_trudvsem", *(f"--query={q}" for q in queries), *options],
            check=False,
            pass_fds=(lock.fileno(),),
        )
        if result.returncode:
            log.error("Ошибка цикла синхронизации, код %d", result.returncode)
        else:
            log.info("Сбор завершён")
        return result.returncode


def main(*, once=False):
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
    if once:
        return run_cycle(queries, options)
    while True:
        started = time.monotonic()
        run_cycle(queries, options)
        # Skip missed slots instead of starting overlapping or catch-up imports.
        delay = interval - (time.monotonic() - started) % interval
        due = datetime.fromtimestamp(time.time() + delay, timezone.utc)
        log.info("Следующий запуск %s UTC (через %.0f с)", due.strftime("%Y-%m-%d %H:%M:%S"), delay)
        time.sleep(delay)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Выполнить один проход с настройками контейнера")
    raise SystemExit(main(once=parser.parse_args().once))
