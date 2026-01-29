#!/bin/bash
# Create DynamoDB table for device-sync messages

TABLE_NAME="vsf-device-sync"
REGION="ap-southeast-1"

echo "Creating DynamoDB table: ${TABLE_NAME}"

aws dynamodb create-table \
  --table-name "${TABLE_NAME}" \
  --attribute-definitions \
    AttributeName=site_id,AttributeType=S \
    AttributeName=message_id,AttributeType=S \
  --key-schema \
    AttributeName=site_id,KeyType=HASH \
    AttributeName=message_id,KeyType=RANGE \
  --billing-mode PAY_PER_REQUEST \
  --region "${REGION}"

echo "Waiting for table to be active..."
aws dynamodb wait table-exists \
  --table-name "${TABLE_NAME}" \
  --region "${REGION}"

echo "Enabling TTL..."
aws dynamodb update-time-to-live \
  --table-name "${TABLE_NAME}" \
  --time-to-live-specification Enabled=true,AttributeName=ttl \
  --region "${REGION}"

echo "✅ Table created: ${TABLE_NAME}"
echo ""
echo "Table ARN:"
aws dynamodb describe-table \
  --table-name "${TABLE_NAME}" \
  --region "${REGION}" \
  --query 'Table.TableArn' \
  --output text
