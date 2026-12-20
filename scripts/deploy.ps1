# Deploy Blanket Run to AWS. Needs AWS credentials (aws login / aws configure) and Node 18+.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\infra")
if (-not $env:CDK_DEFAULT_REGION) { $env:CDK_DEFAULT_REGION = "ap-south-1" }
aws sts get-caller-identity | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Error "No AWS credentials. Run: aws login" }
npm install --silent
npx cdk bootstrap
npx cdk deploy --require-approval never @args
