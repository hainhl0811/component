#!/bin/bash
# Create IoT Core Rule to route incident messages to DynamoDB

RULE_NAME="vsf_incidents_to_dynamodb"
TABLE_NAME="vsf-incidents"
REGION="ap-southeast-1"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

echo "Creating IoT Rule: ${RULE_NAME}"

# IoT Rule SQL - extracts fields from NGSI-LD payload
# Note: AWS IoT SQL doesn't support split(), so we use replace() to extract site_id from topic
RULE_SQL=$(cat <<EOF
SELECT 
  replace(topic(), 'vsf/incidents/', '') as site_id, 
  replace(id, 'urn:ngsi-ld:Incident:', '') as incident_id, 
  device_id.value as device_id, 
  device_name.value as device_name, 
  incident_type.value as incident_type, 
  severity.value as severity, 
  detected_at.value as detected_at, 
  camera_info.value as camera_info, 
  recovery_time_minutes.value as recovery_time_minutes,
  resolution_status.value as resolution_status,
  resolved_at.value as resolved_at,
  cast(timestamp() as NUMBER) as created_at
FROM 'vsf/incidents/+'
EOF
)

# Create IAM role for IoT Rule (if not exists)
ROLE_NAME="IoTDynamoDBIncidentsRole"
ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"

echo "Checking if IAM role exists..."
if ! aws iam get-role --role-name "${ROLE_NAME}" &>/dev/null; then
    echo "Creating IAM role: ${ROLE_NAME}"
    
    # Create role
    aws iam create-role \
      --role-name "${ROLE_NAME}" \
      --assume-role-policy-document '{
        "Version": "2012-10-17",
        "Statement": [{
          "Effect": "Allow",
          "Principal": {"Service": "iot.amazonaws.com"},
          "Action": "sts:AssumeRole"
        }]
      }'
    
    # Attach policy (include both incidents and device-sync tables)
    aws iam put-role-policy \
      --role-name "${ROLE_NAME}" \
      --policy-name DynamoDBWritePolicy \
      --policy-document "{
        \"Version\": \"2012-10-17\",
        \"Statement\": [{
          \"Effect\": \"Allow\",
          \"Action\": [\"dynamodb:PutItem\"],
          \"Resource\": [
            \"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${TABLE_NAME}\",
            \"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/vsf-device-sync\"
          ]
        }]
      }"
    
    echo "Waiting for role to propagate..."
    sleep 5
fi

# Create IoT Rule
echo "Creating IoT Rule..."

# Convert SQL with newlines to single line
RULE_SQL_SINGLE_LINE=$(echo "$RULE_SQL" | tr '\n' ' ' | sed 's/  */ /g' | sed 's/^ *//' | sed 's/ *$//')

# Create topic rule payload JSON file
TEMP_PAYLOAD_FILE=$(mktemp)
cat > "${TEMP_PAYLOAD_FILE}" <<EOF
{
  "sql": "${RULE_SQL_SINGLE_LINE}",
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
if aws iot get-topic-rule --rule-name "${RULE_NAME}" --region "${REGION}" > /dev/null 2>&1; then
  echo "ℹ️  Rule exists, updating..."
  if aws iot replace-topic-rule \
    --rule-name "${RULE_NAME}" \
    --topic-rule-payload "file://${TEMP_PAYLOAD_FILE}" \
    --region "${REGION}" > /dev/null 2>&1; then
    echo "✅ IoT Rule updated: ${RULE_NAME}"
    rm -f "${TEMP_PAYLOAD_FILE}"
  else
    echo "❌ Failed to update IoT Rule: ${RULE_NAME}"
    echo "Error details:"
    aws iot replace-topic-rule \
      --rule-name "${RULE_NAME}" \
      --topic-rule-payload "file://${TEMP_PAYLOAD_FILE}" \
      --region "${REGION}" 2>&1
    rm -f "${TEMP_PAYLOAD_FILE}"
    exit 1
  fi
else
  echo "Creating new rule..."
  if aws iot create-topic-rule \
    --rule-name "${RULE_NAME}" \
    --topic-rule-payload "file://${TEMP_PAYLOAD_FILE}" \
    --region "${REGION}" > /dev/null 2>&1; then
    echo "✅ IoT Rule created: ${RULE_NAME}"
    rm -f "${TEMP_PAYLOAD_FILE}"
  else
    echo "❌ Failed to create IoT Rule: ${RULE_NAME}"
    echo "Error details:"
    aws iot create-topic-rule \
      --rule-name "${RULE_NAME}" \
      --topic-rule-payload "file://${TEMP_PAYLOAD_FILE}" \
      --region "${REGION}" 2>&1
    rm -f "${TEMP_PAYLOAD_FILE}"
    exit 1
  fi
fi
echo ""
echo "Rule will route messages from 'vsf/incidents/+' to DynamoDB table '${TABLE_NAME}'"
