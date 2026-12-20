#!/usr/bin/env bash
# Amazon DynamoDB local on http://localhost:8000 (needs Java 17+). No Docker, no account.
# Then, in another terminal: cd backend && python local_server.py
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)/.dynamodb-local"
if [ ! -f "$DIR/DynamoDBLocal.jar" ]; then
  mkdir -p "$DIR"
  curl -fL -o "$DIR/ddb.zip" https://d1ni2b6xgvw0s0.cloudfront.net/v2.x/dynamodb_local_latest.zip
  (cd "$DIR" && unzip -q ddb.zip && rm ddb.zip)
fi
cd "$DIR"
exec java -Djava.library.path=./DynamoDBLocal_lib -jar DynamoDBLocal.jar -inMemory -port 8000
