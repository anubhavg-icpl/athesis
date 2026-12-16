<?php
/**
 * Operator CLI: set a user's password (e.g. rotate the seeded admin/admin123 before go-live).
 *
 *   docker compose exec web php bin/set-password.php admin
 *     -> prompts for the new password (hidden), or reads it from stdin when piped:
 *   printf '%s' "$NEW_PASS" | docker compose exec -T web php bin/set-password.php admin
 */
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }

require __DIR__ . '/../config/runtime.php';
require __DIR__ . '/../config/database.php';
require __DIR__ . '/../includes/functions.php';

$user = $argv[1] ?? '';
if ($user === '') { fwrite(STDERR, "usage: php bin/set-password.php <username>\n"); exit(2); }

if (stream_isatty(STDIN)) {
    fwrite(STDOUT, "New password for '$user': ");
    shell_exec('stty -echo');
    $pass = rtrim((string)fgets(STDIN), "\r\n");
    shell_exec('stty echo');
    fwrite(STDOUT, "\nRepeat: ");
    shell_exec('stty -echo');
    $again = rtrim((string)fgets(STDIN), "\r\n");
    shell_exec('stty echo');
    fwrite(STDOUT, "\n");
    if ($pass !== $again) { fwrite(STDERR, "passwords do not match\n"); exit(1); }
} else {
    $pass = rtrim((string)stream_get_contents(STDIN), "\r\n");
}

if (!validate_password($pass) || $pass === 'admin123') {
    fwrite(STDERR, "password must be 8-72 characters and not the default\n");
    exit(1);
}

$s = getDB()->prepare("UPDATE users SET password_hash = ? WHERE username = ? AND username NOT LIKE 'agent-%'");
$s->execute([hash_password($pass), $user]);
if ($s->rowCount() === 0) { fwrite(STDERR, "no such (human) user: $user\n"); exit(1); }
// end that user's existing sessions
getDB()->prepare("DELETE FROM user_sessions WHERE user_id = (SELECT id FROM users WHERE username = ?)")->execute([$user]);
fwrite(STDOUT, "password updated for $user\n");
