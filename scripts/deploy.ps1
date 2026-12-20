# Optional: deploy Blanket Run to your AWS account with the AWS SAM CLI.
# Needs AWS credentials and Bedrock model access in the region. Local use needs none of this.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$region = if ($env:AWS_REGION) { $env:AWS_REGION } else { "ap-south-1" }
$stack = if ($env:STACK_NAME) { $env:STACK_NAME } else { "blanket-run" }
sam validate --lint
sam build
sam deploy --stack-name $stack --region $region --capabilities CAPABILITY_IAM --resolve-s3 --no-confirm-changeset
function Get-Out($key) { aws cloudformation describe-stacks --stack-name $stack --region $region --query "Stacks[0].Outputs[?OutputKey=='$key'].OutputValue" --output text }
aws s3 sync frontend "s3://$(Get-Out SiteBucketName)" --delete --region $region
aws cloudfront create-invalidation --distribution-id (Get-Out DistributionId) --paths "/*" | Out-Null
Write-Host "Open $(Get-Out AppUrl)"
