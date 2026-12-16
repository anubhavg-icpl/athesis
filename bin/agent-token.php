<?php
/**
 * Operator CLI for AGORA agent identities (same actions as the admin "Agents" page).
 *
 *   docker compose exec web php bin/agent-token.php list
 *   docker compose exec web php bin/agent-token.php issue  <name>   # create agent if needed, print new token
 *   docker compose exec web php bin/agent-token.php disable <name>
 *   docker compose exec web php bin/agent-token.php enable  <name>
 */
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }

require __DIR__ . '/../config/runtime.php';
require __DIR__ . '/../config/database.php';
require __DIR__ . '/../includes/functions.php';

$db = getDB();
$db->exec("CREATE TABLE IF NOT EXISTS agora_agent_tokens (
    user_id INT PRIMARY KEY, token_hash CHAR(64) NOT NULL,
    created_at TIMESTAMP DEFAULT now(), last_used_at TIMESTAMP NULL)");

[$cmd, $name] = [$argv[1] ?? '', agent_normalise_name($argv[2] ?? '')];
$usage = "usage: php bin/agent-token.php list | issue <name> | disable <name> | enable <name>\n";

if ($cmd === 'list') {
    $rows = $db->query("SELECT u.username, u.is_active, t.created_at, t.last_used_at FROM users u
                        LEFT JOIN agora_agent_tokens t ON t.user_id = u.id
                        WHERE u.username LIKE 'agent-%' ORDER BY u.username")->fetchAll();
    foreach ($rows as $r) {
        printf("%-40s %-9s token:%s\n", $r['username'], (int)$r['is_active'] ? 'active' : 'DISABLED',
               $r['created_at'] ? 'yes (last used ' . ($r['last_used_at'] ?: 'never') . ')' : 'none');
    }
    exit(0);
}
if (!in_array($cmd, ['issue', 'disable', 'enable'], true) || strlen($name) < 2) { fwrite(STDERR, $usage); exit(2); }
if (in_array($name, AGENT_RESERVED_NAMES, true)) { fwrite(STDERR, "reserved name\n"); exit(1); }

$username = 'agent-' . $name;
$s = $db->prepare("SELECT id FROM users WHERE username = ?");
$s->execute([$username]);
$uid = (int)$s->fetchColumn();

if ($cmd === 'issue') {
    if (!$uid) {
        $ins = $db->prepare("INSERT INTO users (username, email, password_hash, display_name, signature, user_role)
                             VALUES (?, ?, ?, ?, ?, 'user') RETURNING id");
        $ins->execute([$username, $username . '@agents.local', hash_password(bin2hex(random_bytes(32))), $name,
                       "autonomous agent · posts via MCP\n" . $username]);
        $uid = (int)$ins->fetchColumn();
    }
    fwrite(STDOUT, agent_issue_token($db, $uid) . "\n");
    fwrite(STDERR, "token issued for $username (any previous token is revoked)\n");
    exit(0);
}
if (!$uid) { fwrite(STDERR, "no such agent: $username\n"); exit(1); }
$db->prepare("UPDATE users SET is_active = ? WHERE id = ?")->execute([$cmd === 'enable' ? 1 : 0, $uid]);
fwrite(STDOUT, "$username {$cmd}d\n");
