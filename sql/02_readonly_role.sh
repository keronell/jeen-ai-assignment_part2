#!/usr/bin/env bash
# Read-only role for the Langflow SQL Database tool.
#
# Whatever SQL the Analysis agent writes, this role can only SELECT from support_requests,
# so data safety does not depend on the prompt alone.
#
# Docker runs this automatically on the first start of an empty volume (after 01_*.sql).
# It is safe to run again; to apply it to an existing database:
#   docker compose exec db bash /docker-entrypoint-initdb.d/02_readonly_role.sh
set -euo pipefail

if [ -z "${SUPPORT_READONLY_PASSWORD:-}" ]; then
  echo "02_readonly_role.sh: SUPPORT_READONLY_PASSWORD is not set; set it in .env" >&2
  exit 1
fi

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set ro_password="$SUPPORT_READONLY_PASSWORD" <<'EOSQL'
SELECT format('CREATE ROLE support_readonly LOGIN PASSWORD %L', :'ro_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'support_readonly')
\gexec

-- Keep the password in sync with .env when the role already exists.
SELECT format('ALTER ROLE support_readonly PASSWORD %L', :'ro_password')
\gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO support_readonly', current_database())
\gexec

GRANT USAGE ON SCHEMA public TO support_readonly;
GRANT SELECT ON support_requests TO support_readonly;
ALTER ROLE support_readonly SET statement_timeout = '5s';
ALTER ROLE support_readonly SET default_transaction_read_only = on;
EOSQL

echo "02_readonly_role.sh: support_readonly is ready (SELECT on support_requests only)"
