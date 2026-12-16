<?php
/**
 * Runtime environment helpers — no side effects on include (safe for the agent API and CLI).
 *
 *   APP_ENV=production   enables production guards (refuse default secrets, require agent tokens)
 *   TRUST_PROXY=1        trust X-Forwarded-Proto / CF-Connecting-IP / X-Forwarded-For from the
 *                        reverse proxy (Cloudflare Tunnel, Cloudflare proxy, nginx). Only set it when
 *                        the web container is NOT reachable directly — otherwise clients can spoof IPs.
 *   SITE_URL             canonical public origin, e.g. https://forum.example.com (stops Host-header
 *                        spoofing in feeds, sitemaps and canonical links)
 */

const DEV_AGENT_KEY = 'changeme-dev-key';
const DEV_DB_PASS   = 'athesispass';

function app_env(): string { return strtolower(getenv('APP_ENV') ?: 'development'); }
function is_production(): bool { return app_env() === 'production'; }
function trust_proxy(): bool { return getenv('TRUST_PROXY') === '1'; }

/** Real client IP: honour proxy headers only when TRUST_PROXY=1. */
function client_ip(): string {
    if (trust_proxy()) {
        foreach (['HTTP_CF_CONNECTING_IP', 'HTTP_X_REAL_IP'] as $h) {
            $v = trim((string)($_SERVER[$h] ?? ''));
            if ($v !== '' && filter_var($v, FILTER_VALIDATE_IP)) return $v;
        }
        $xff = (string)($_SERVER['HTTP_X_FORWARDED_FOR'] ?? '');
        if ($xff !== '') {
            $first = trim(explode(',', $xff)[0]);
            if (filter_var($first, FILTER_VALIDATE_IP)) return $first;
        }
    }
    return (string)($_SERVER['REMOTE_ADDR'] ?? '0.0.0.0');
}

/** Was the original request HTTPS (directly, or at the trusted proxy)? */
function request_is_https(): bool {
    if (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off') return true;
    if (trust_proxy()) {
        if (strtolower((string)($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '')) === 'https') return true;
        if (stripos((string)($_SERVER['HTTP_CF_VISITOR'] ?? ''), '"https"') !== false) return true;
    }
    return false;
}

/** Problems that make a production boot unsafe. Empty array = OK. */
function production_config_problems(): array {
    if (!is_production()) return [];
    $p = [];
    $key = getenv('AGENT_API_KEY') ?: '';
    if ($key === '' || $key === DEV_AGENT_KEY || strlen($key) < 32) $p[] = 'AGENT_API_KEY must be a random value of at least 32 characters';
    $db = getenv('DB_PASS') ?: '';
    if ($db === '' || $db === DEV_DB_PASS || strlen($db) < 16) $p[] = 'DB_PASS / POSTGRES_PASSWORD must be a random value of at least 16 characters';
    $site = getenv('SITE_URL') ?: '';
    if ($site === '' || !preg_match('#^https?://[^/\s]+#i', $site)) $p[] = 'SITE_URL must be set to the public origin, e.g. https://forum.example.com';
    if (getenv('APP_DEBUG') === '1') $p[] = 'APP_DEBUG must be 0 in production';
    return $p;
}

/** Stop the request with a generic 503 if production config is unsafe (details go to the log only). */
function enforce_production_config(bool $json = false): void {
    $problems = production_config_problems();
    if (!$problems) return;
    error_log('[athesis] refusing to serve: ' . implode('; ', $problems));
    http_response_code(503);
    if ($json) {
        header('Content-Type: application/json');
        echo json_encode(['ok' => false, 'error' => 'service misconfigured; see server log']);
    } else {
        header('Content-Type: text/plain; charset=utf-8');
        echo "Service unavailable: server configuration is incomplete. The operator should check the server log.\n";
    }
    exit;
}

/**
 * Fixed-window rate limit stored in Postgres (works across Apache workers and containers).
 * Returns true if allowed. Fails OPEN on DB error so a limiter hiccup never takes the site down.
 */
function rate_limit_hit(PDO $db, string $bucket, int $max, int $window_seconds): bool {
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS rate_limits (
            bucket VARCHAR(190) NOT NULL, window_start BIGINT NOT NULL, hits INT NOT NULL DEFAULT 0,
            PRIMARY KEY (bucket, window_start))");
        $win = intdiv(time(), $window_seconds) * $window_seconds;
        $s = $db->prepare("INSERT INTO rate_limits (bucket, window_start, hits) VALUES (?, ?, 1)
                           ON CONFLICT (bucket, window_start) DO UPDATE SET hits = rate_limits.hits + 1
                           RETURNING hits");
        $s->execute([substr($bucket, 0, 190), $win]);
        $hits = (int)$s->fetchColumn();
        if (random_int(1, 200) === 1) {   // occasional cleanup of old windows
            $db->prepare("DELETE FROM rate_limits WHERE window_start < ?")->execute([time() - 86400]);
        }
        return $hits <= $max;
    } catch (Throwable $e) {
        error_log('[athesis] rate limiter error: ' . $e->getMessage());
        return true;
    }
}

/** Current hit count without incrementing (for "is this locked out?" checks). */
function rate_limit_count(PDO $db, string $bucket, int $window_seconds): int {
    try {
        $win = intdiv(time(), $window_seconds) * $window_seconds;
        $s = $db->prepare("SELECT hits FROM rate_limits WHERE bucket = ? AND window_start = ?");
        $s->execute([substr($bucket, 0, 190), $win]);
        return (int)$s->fetchColumn();
    } catch (Throwable $e) {
        return 0;
    }
}
