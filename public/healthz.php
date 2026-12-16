<?php
// Liveness + DB readiness probe for Docker / load balancers / Cloudflare health checks. No details leaked.
require_once __DIR__ . '/../config/runtime.php';
header('Content-Type: text/plain');
header('Cache-Control: no-store');
if (production_config_problems()) { http_response_code(503); exit('misconfigured'); }
require_once __DIR__ . '/../config/database.php';   // exits 503 itself if the DB is unreachable
try { getDB()->query('SELECT 1'); } catch (Throwable $e) { http_response_code(503); exit('db'); }
echo 'ok';
