"""DynamoDB connection: AWS in the cloud, LocalStack on your machine.

Set DYNAMODB_ENDPOINT=http://localhost:4566 to use LocalStack. Leave it unset on AWS.
"""
import os

import boto3
from botocore.config import Config

TABLE_SCHEMA = dict(
    KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
    AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
    BillingMode="PAY_PER_REQUEST",
)


def resource():
    endpoint = (os.environ.get("DYNAMODB_ENDPOINT") or "").strip() or None
    cfg = Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=3, read_timeout=10)
    return boto3.resource("dynamodb", endpoint_url=endpoint, config=cfg)


def ensure_table(ddb, name):
    """Create the table (with TTL) if it does not exist. Used locally; on AWS the SAM template owns it."""
    client = ddb.meta.client
    existing = client.list_tables().get("TableNames", [])
    if name not in existing:
        client.create_table(TableName=name, **TABLE_SCHEMA)
        client.get_waiter("table_exists").wait(TableName=name)
        try:
            client.update_time_to_live(TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttl"})
        except Exception:
            pass  # TTL is a nicety locally
    return ddb.Table(name)
