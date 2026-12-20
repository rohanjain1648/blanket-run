#!/usr/bin/env bash
# Optional: deploy Blanket Run to your AWS account with the AWS SAM CLI.
# Needs AWS credentials and Bedrock model access in the region. Local use needs none of this.
set -euo pipefail
cd "$(dirname "$0")/.."
REGION="${AWS_REGION:-ap-south-1}"
STACK="${STACK_NAME:-blanket-run}"
sam validate --lint
sam build
sam deploy --stack-name "$STACK" --region "$REGION" --capabilities CAPABILITY_IAM --resolve-s3 --no-confirm-changeset
out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
aws s3 sync frontend "s3://$(out SiteBucketName)" --delete --region "$REGION"
aws cloudfront create-invalidation --distribution-id "$(out DistributionId)" --paths "/*" >/dev/null
echo "Open $(out AppUrl)"
