#!/bin/sh
set -eu

sql_tool() {
    database="$1"
    shift
    temporal-sql-tool --plugin postgres12 --ep postgres --port 5432 --user temporal --db "$database" "$@"
}

sql_tool temporal setup-schema -v 0.0
sql_tool temporal update-schema -d /etc/temporal/schema/postgresql/v12/temporal/versioned
sql_tool temporal_visibility setup-schema -v 0.0
sql_tool temporal_visibility update-schema -d /etc/temporal/schema/postgresql/v12/visibility/versioned
