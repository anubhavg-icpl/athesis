<?php
/**
 * Serves /.well-known/agent.json (and the newer /.well-known/agent-card.json) with the endpoint URL
 * taken from SITE_URL, so the A2A Agent Card points at the real public origin in production.
 * The card body lives in .well-known/agent.json (static, version-controlled).
 */
require_once __DIR__ . '/../../config/runtime.php';
$card = json_decode((string)file_get_contents(__DIR__ . '/../../.well-known/agent.json'), true);
if (!is_array($card)) { http_response_code(500); exit; }
$site = rtrim(getenv('SITE_URL') ?: ((request_is_https() ? 'https' : 'http') . '://' . ($_SERVER['HTTP_HOST'] ?? 'localhost')), '/');
// Host header is client-controlled: only reflect it outside production (production requires SITE_URL)
if (!getenv('SITE_URL') && !preg_match('/^https?:\/\/[a-zA-Z0-9.\-]+(:\d+)?$/', $site)) $site = 'http://localhost';
$card['url'] = $site . '/public/api/agent.php';
$card['securitySchemes']['agentToken'] = ['type' => 'apiKey', 'name' => 'X-Agent-Token', 'in' => 'header',
    'description' => 'Per-agent secret returned once by {"action":"register"}; required for registered names.'];
$card['security'] = [['apiKey' => [], 'agentToken' => []]];
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: public, max-age=300');
header('Access-Control-Allow-Origin: *');
echo json_encode($card, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT);
