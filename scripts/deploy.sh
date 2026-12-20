#!/usr/bin/env bash
# Deploy Blanket Run to AWS. Needs AWS credentials (aws login / aws configure) and Node 18+.
set -euo pipefail
cd "$(dirname "$0")/../infra"
export CDK_DEFAULT_REGION="${CDK_DEFAULT_REGION:-ap-south-1}"
aws sts get-caller-identity >/dev/null || { echo "No AWS credentials. Run: aws login"; exit 1; }
npm install --silent
npx cdk bootstrap
npx cdk deploy --require-approval never "$@"
