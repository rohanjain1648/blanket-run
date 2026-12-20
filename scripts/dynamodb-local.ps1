# Amazon DynamoDB local on http://localhost:8000 (needs Java 17+). No Docker, no account.
# Then, in another terminal: cd backend; python local_server.py
$ErrorActionPreference = "Stop"
$dir = Join-Path (Split-Path $PSScriptRoot -Parent) ".dynamodb-local"
if (-not (Test-Path (Join-Path $dir "DynamoDBLocal.jar"))) {
  New-Item -ItemType Directory -Force $dir | Out-Null
  $zip = Join-Path $dir "ddb.zip"
  Invoke-WebRequest -Uri "https://d1ni2b6xgvw0s0.cloudfront.net/v2.x/dynamodb_local_latest.zip" -OutFile $zip
  Expand-Archive $zip -DestinationPath $dir -Force
  Remove-Item $zip
}
Set-Location $dir
java "-Djava.library.path=./DynamoDBLocal_lib" -jar DynamoDBLocal.jar -inMemory -port 8000
