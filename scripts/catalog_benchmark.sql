-- Run in a disposable database at 0008. DDL and sample rows are rolled back.
\set ON_ERROR_STOP on
BEGIN;
INSERT INTO sources(code, name) VALUES ('bench-jj-100k', 'Benchmark') RETURNING id AS sid \gset
INSERT INTO vacancies(source_id, external_id, title, original_url, published_at, status)
SELECT :sid, n::text, 'Developer ' || n, 'https://example.org/' || n,
       now() - (n % 1000) * interval '1 minute',
       CASE WHEN n % 5 = 0 THEN 'closed' ELSE 'active' END
FROM generate_series(1,100000) AS n;
ANALYZE vacancies;
PREPARE catalog_page AS
SELECT v.*, s.name, e.name FROM vacancies v
JOIN sources s ON v.source_id = s.id LEFT JOIN employers e ON v.employer_id = e.id
WHERE v.status <> 'closed' ORDER BY v.published_at DESC NULLS LAST, v.id DESC LIMIT 12;
EXPLAIN (ANALYZE, BUFFERS) EXECUTE catalog_page;
EXPLAIN (ANALYZE, BUFFERS) EXECUTE catalog_page;
CREATE INDEX ix_catalog_recent ON vacancies (published_at DESC NULLS LAST, id DESC)
WHERE status <> 'closed';
EXPLAIN (ANALYZE, BUFFERS) EXECUTE catalog_page;
EXPLAIN (ANALYZE, BUFFERS) EXECUTE catalog_page;
DEALLOCATE catalog_page;
ROLLBACK;
