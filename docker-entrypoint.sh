#!/bin/sh
set -e

# Ensure data directory exists and is writable by app user (handles mounted volumes)
mkdir -p /data
chown -R app:app /data

exec su-exec app "$@"
