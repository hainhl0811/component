#!/bin/bash
# Create IoT Core Rules to route device-sync messages to DynamoDB

RULE_NAME_STATUS="vsf_device_sync_status_to_dynamodb"
RULE_NAME_CAMERAS="vsf_device_sync_cameras_to_dynamodb"
TABLE_NAME="vsf-device-sync"
REGION="ap-southeast-1"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

echo "Creating IoT Rules for device-sync messages..."

# IoT Rule SQL for status messages
# Note: AWS IoT SQL doesn't support split(), so we use replace() to extract site_id from topic
# Filter out IN_PROGRESS messages to reduce noise - only store important statuses (STARTED, SUCCESS, FAILED, STOPPED)
RULE_SQL_STATUS=$(cat <<EOF
SELECT 
  topic() as topic,
  replace(replace(topic(), 'vsf/device-sync/', ''), '/status', '') as site_id,
  concat(cast(timestamp() as String), '-status') as message_id,
  'status' as message_type,
  payload.status as status,
  payload.timestamp as timestamp,
  payload.total_cameras as total_cameras,
  payload.new_cameras as new_cameras,
  payload.updated_cameras as updated_cameras,
  payload.current_page as current_page,
  payload.total_pages as total_pages,
  payload.cameras_fetched as cameras_fetched,
  payload.error as error,
  payload as payload,
  timestamp() as created_at
FROM 'vsf/device-sync/+/status'
WHERE payload.status != 'IN_PROGRESS'
EOF
)

# IoT Rule SQL for camera update messages
# Note: AWS IoT SQL doesn't support split(), so we use replace() to extract site_id from topic
RULE_SQL_CAMERAS=$(cat <<EOF
SELECT 
  topic() as topic,
  replace(replace(topic(), 'vsf/device-sync/', ''), '/cameras/update', '') as site_id,
  concat(cast(timestamp() as String), '-camera-update') as message_id,
  'camera_update' as message_type,
  payload.timestamp as timestamp,
  payload.new_count as new_count,
  payload.updated_count as updated_count,
  payload.total_count as total_count,
  payload as payload,
  timestamp() as created_at
FROM 'vsf/device-sync/+/cameras/update'
EOF
)

# Get IAM role ARN (should already exist from incidents rule setup)
ROLE_NAME="IoTDynamoDBIncidentsRole"
ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"

echo "Checking if IAM role exists..."
if ! aws iam get-role --role-name "${ROLE_NAME}" &>/dev/null; then
    echo "⚠️  IAM role ${ROLE_NAME} does not exist. Please run setup-incidents-iot-rule.sh first to create the role."
    exit 1
fi

# Update IAM policy to include device-sync table
echo "Updating IAM policy to include device-sync table..."
aws iam put-role-policy \
  --role-name "${ROLE_NAME}" \
  --policy-name DynamoDBWritePolicy \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [{
      \"Effect\": \"Allow\",
      \"Action\": [\"dynamodb:PutItem\"],
      \"Resource\": [
        \"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/vsf-incidents\",
        \"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${TABLE_NAME}\"
      ]
    }]
  }"

echo "Waiting for policy to propagate..."
sleep 5

# Create IoT Rule for status messages
echo "Creating IoT Rule: ${RULE_NAME_STATUS}..."

# Convert SQL with newlines to single line
RULE_SQL_STATUS_SINGLE_LINE=$(echo "$RULE_SQL_STATUS" | tr '\n' ' ' | sed 's/  */ /g' | sed 's/^ *//' | sed 's/ *$//')

# Create topic rule payload JSON file
TEMP_PAYLOAD_FILE_STATUS=$(mktemp)
cat > "${TEMP_PAYLOAD_FILE_STATUS}" <<EOF
{
  "sql": "${RULE_SQL_STATUS_SINGLE_LINE}",
  "ruleDisabled": false,
  "awsIotSqlVersion": "2016-03-23",
  "actions": [
    {
      "dynamoDBv2": {
        "roleArn": "${ROLE_ARN}",
        "putItem": {
          "tableName": "${TABLE_NAME}"
        }
      }
    }
  ]
}
EOF

# Check if rule exists
if aws iot get-topic-rule --rule-name "${RULE_NAME_STATUS}" --region "${REGION}" > /dev/null 2>&1; then
  echo "ℹ️  Rule exists, updating..."
  if aws iot replace-topic-rule \
    --rule-name "${RULE_NAME_STATUS}" \
    --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_STATUS}" \
    --region "${REGION}" > /dev/null 2>&1; then
    echo "✅ IoT Rule updated: ${RULE_NAME_STATUS}"
    rm -f "${TEMP_PAYLOAD_FILE_STATUS}"
  else
    echo "❌ Failed to update IoT Rule: ${RULE_NAME_STATUS}"
    echo "Error details:"
    aws iot replace-topic-rule \
      --rule-name "${RULE_NAME_STATUS}" \
      --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_STATUS}" \
      --region "${REGION}" 2>&1
    rm -f "${TEMP_PAYLOAD_FILE_STATUS}"
    exit 1
  fi
else
  echo "Creating new rule..."
  if aws iot create-topic-rule \
    --rule-name "${RULE_NAME_STATUS}" \
    --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_STATUS}" \
    --region "${REGION}" > /dev/null 2>&1; then
    echo "✅ IoT Rule created: ${RULE_NAME_STATUS}"
    rm -f "${TEMP_PAYLOAD_FILE_STATUS}"
  else
    echo "❌ Failed to create IoT Rule: ${RULE_NAME_STATUS}"
    echo "Error details:"
    aws iot create-topic-rule \
      --rule-name "${RULE_NAME_STATUS}" \
      --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_STATUS}" \
      --region "${REGION}" 2>&1
    rm -f "${TEMP_PAYLOAD_FILE_STATUS}"
    exit 1
  fi
fi

# Create IoT Rule for camera update messages
echo "Creating IoT Rule: ${RULE_NAME_CAMERAS}..."

# Convert SQL with newlines to single line
RULE_SQL_CAMERAS_SINGLE_LINE=$(echo "$RULE_SQL_CAMERAS" | tr '\n' ' ' | sed 's/  */ /g' | sed 's/^ *//' | sed 's/ *$//')

# Create topic rule payload JSON file
TEMP_PAYLOAD_FILE_CAMERAS=$(mktemp)
cat > "${TEMP_PAYLOAD_FILE_CAMERAS}" <<EOF
{
  "sql": "${RULE_SQL_CAMERAS_SINGLE_LINE}",
  "ruleDisabled": false,
  "awsIotSqlVersion": "2016-03-23",
  "actions": [
    {
      "dynamoDBv2": {
        "roleArn": "${ROLE_ARN}",
        "putItem": {
          "tableName": "${TABLE_NAME}"
        }
      }
    }
  ]
}
EOF

# Check if rule exists
if aws iot get-topic-rule --rule-name "${RULE_NAME_CAMERAS}" --region "${REGION}" > /dev/null 2>&1; then
  echo "ℹ️  Rule exists, updating..."
  if aws iot replace-topic-rule \
    --rule-name "${RULE_NAME_CAMERAS}" \
    --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_CAMERAS}" \
    --region "${REGION}" > /dev/null 2>&1; then
    echo "✅ IoT Rule updated: ${RULE_NAME_CAMERAS}"
    rm -f "${TEMP_PAYLOAD_FILE_CAMERAS}"
  else
    echo "❌ Failed to update IoT Rule: ${RULE_NAME_CAMERAS}"
    echo "Error details:"
    aws iot replace-topic-rule \
      --rule-name "${RULE_NAME_CAMERAS}" \
      --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_CAMERAS}" \
      --region "${REGION}" 2>&1
    rm -f "${TEMP_PAYLOAD_FILE_CAMERAS}"
    exit 1
  fi
else
  echo "Creating new rule..."
  if aws iot create-topic-rule \
    --rule-name "${RULE_NAME_CAMERAS}" \
    --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_CAMERAS}" \
    --region "${REGION}" > /dev/null 2>&1; then
    echo "✅ IoT Rule created: ${RULE_NAME_CAMERAS}"
    rm -f "${TEMP_PAYLOAD_FILE_CAMERAS}"
  else
    echo "❌ Failed to create IoT Rule: ${RULE_NAME_CAMERAS}"
    echo "Error details:"
    aws iot create-topic-rule \
      --rule-name "${RULE_NAME_CAMERAS}" \
      --topic-rule-payload "file://${TEMP_PAYLOAD_FILE_CAMERAS}" \
      --region "${REGION}" 2>&1
    rm -f "${TEMP_PAYLOAD_FILE_CAMERAS}"
    exit 1
  fi
fi

echo "✅ IoT Rule created: ${RULE_NAME_CAMERAS}"
echo ""
echo "Rules will route messages from:"
echo "  - 'vsf/device-sync/+/status' -> DynamoDB table '${TABLE_NAME}'"
echo "  - 'vsf/device-sync/+/cameras/update' -> DynamoDB table '${TABLE_NAME}'"
