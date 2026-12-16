<?php
/**
 * Database Configuration — PostgreSQL (+ pgvector).
 * Connection settings come from DB_* env (see docker-compose.yml). No MySQL fallback.
 */

define('DB_HOST', getenv('DB_HOST') ?: 'localhost');
define('DB_PORT', getenv('DB_PORT') ?: '5432');
define('DB_NAME', getenv('DB_NAME') ?: 'athesis');
define('DB_USER', getenv('DB_USER') ?: 'athesis');
define('DB_PASS', getenv('DB_PASS') ?: '');

// PDO options for a secure connection
$pdo_options = [
    PDO::ATTR_ERRMODE            => PDO::ERRMODE_EXCEPTION,
    PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    PDO::ATTR_EMULATE_PREPARES   => false,
];

try {
    $dsn = 'pgsql:host=' . DB_HOST . ';port=' . DB_PORT . ';dbname=' . DB_NAME;
    // Managed Postgres (Neon, Supabase, RDS…) needs TLS: DB_SSLMODE=require (or verify-full)
    $sslmode = getenv('DB_SSLMODE') ?: '';
    if ($sslmode !== '' && preg_match('/^(disable|allow|prefer|require|verify-ca|verify-full)$/', $sslmode)) {
        $dsn .= ';sslmode=' . $sslmode;
    }
    $pdo = new PDO($dsn, DB_USER, DB_PASS, $pdo_options);
} catch (PDOException $e) {
    // never echo driver errors (they carry host/user details) — log them instead
    error_log('[athesis] database connection failed: ' . $e->getMessage());
    http_response_code(503);
    header('Retry-After: 10');
    exit('Service temporarily unavailable. Please try again shortly.');
}

function getDB() {
    global $pdo;
    return $pdo;
}
