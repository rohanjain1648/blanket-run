#!/usr/bin/env bash
# Run the real Lambda handler in the SAM CLI's Lambda container, against LocalStack.
#   docker compose up -d && scripts/sam-local.sh   ->  API on http://127.0.0.1:3000/api/state
set -euo pipefail
cd "$(dirname "$0")/.."
sam build
sam local start-api --env-vars env.local.json --parameter-overrides "AgentProvider=ollama DynamoDbEndpoint=http://host.docker.internal:4566"
