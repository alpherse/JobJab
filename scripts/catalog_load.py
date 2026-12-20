"""Small concurrency check against local JobJab only."""
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from urllib.request import urlopen


def visit(i):
    start = perf_counter()
    path = ('/catalog', '/catalog?q=Python', '/catalog?work_format=remote', '/catalog?sort=title')[i % 4]
    with urlopen('http://127.0.0.1:8000' + path, timeout=15) as response:
        if response.status != 200 or b'vacancy-search' not in response.read():
            raise RuntimeError(path)
    return (perf_counter() - start) * 1000


if __name__ == '__main__':
    visit(0)
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=8) as pool:
        times = sorted(pool.map(visit, range(100)))
    print(f'100 OK, 8 workers, {100/(perf_counter()-start):.1f} req/s, '
          f'p50={times[49]:.1f} ms, p95={times[94]:.1f} ms')
