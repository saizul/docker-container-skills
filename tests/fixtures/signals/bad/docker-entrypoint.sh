#!/bin/sh
set -e
echo "running migrations"
node migrate.js
"$@"
