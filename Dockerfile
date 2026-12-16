FROM php:8.2-apache

# PostgreSQL client lib + PDO pgsql driver (no MySQL — hard cutoff to Postgres/pgvector)
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq-dev \
 && docker-php-ext-install pdo_pgsql \
 && rm -rf /var/lib/apt/lists/*

# Production php.ini + our overrides; mod_rewrite for pretty URLs and the agent card route
RUN cp "$PHP_INI_DIR/php.ini-production" "$PHP_INI_DIR/php.ini" && a2enmod rewrite
COPY docker/php-production.ini "$PHP_INI_DIR/conf.d/zz-athesis.ini"

# App code: docroot = repo root so the app's /public/... URLs resolve
COPY . /var/www/html/

# Block direct web access to sensitive dirs/files, hide versions, no listings
COPY docker/apache-security.conf /etc/apache2/conf-enabled/zz-athesis-security.conf

# Code read-only to the web user; only logs/ and uploads are writable
RUN mkdir -p /var/www/html/logs /var/www/html/public/uploads/blog \
 && chown -R root:root /var/www/html \
 && chown -R www-data:www-data /var/www/html/logs /var/www/html/public/uploads

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD php -r 'exit(@file_get_contents("http://127.0.0.1/public/healthz.php") === "ok" ? 0 : 1);'

EXPOSE 80
