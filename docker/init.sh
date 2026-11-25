#!/bin/sh
set -e
password=${PRICEWATCH_DB_PASSWORD:-$(cat /proc/sys/kernel/random/uuid)}
printf '%s' "$password" > /run/pricewatch/password
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v app_password="$password" <<'SQL'
CREATE ROLE pricewatch LOGIN CREATEDB PASSWORD :'app_password';
ALTER DATABASE pricewatch OWNER TO pricewatch;
SQL
