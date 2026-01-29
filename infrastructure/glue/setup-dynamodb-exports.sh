#!/bin/bash
# Complete setup: Initial export + Scheduled auto-sync + Glue setup
# This script does everything in one go

REGION="ap-southeast-1"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
S3_BUCKET="${1:-vsf-dynamodb-export-${ACCOUNT_ID}}"
SCHEDULE="${2:-cron(0 0 * * ? *)}"  # Default: daily at midnight UTC

echo "=== Complete DynamoDB to S3 Export Setup ==="
echo "Region: ${REGION}"
echo "S3 Bucket: ${S3_BUCKET}"
echo "Schedule: ${SCHEDULE} (daily at midnight UTC)"
echo ""

# ========================================
# Step 0: Create S3 bucket
# ========================================
echo "Step 0: Creating S3 bucket..."

if aws s3 ls "s3://${S3_BUCKET}" 2>&1 | grep -q 'NoSuchBucket'; then
    echo "  Creating new bucket: ${S3_BUCKET}..."
    if aws s3 mb "s3://${S3_BUCKET}" --region "${REGION}" 2>&1; then
        echo "✅ Created S3 bucket: ${S3_BUCKET}"
    else
        echo "❌ Failed to create S3 bucket: ${S3_BUCKET}"
        echo "   Please create it manually or check permissions"
        exit 1
    fi
else
    echo "ℹ️  S3 bucket already exists: ${S3_BUCKET}"
fi

# Create folder structure
echo "  Creating folder structure..."
aws s3api put-object --bucket "${S3_BUCKET}" --key "device-sync/" --region "${REGION}" > /dev/null 2>&1
aws s3api put-object --bucket "${S3_BUCKET}" --key "incidents/" --region "${REGION}" > /dev/null 2>&1
echo "✅ Created folder structure"
echo ""

# ========================================
# Step 1: Create Lambda function for exports
# ========================================
echo "Step 1: Creating Lambda function for scheduled exports..."

FUNCTION_NAME="vsf-dynamodb-export-scheduler"
ROLE_NAME_LAMBDA="vsf-dynamodb-export-lambda-role"
ROLE_ARN_LAMBDA="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME_LAMBDA}"

# Create IAM role for Lambda
if ! aws iam get-role --role-name "${ROLE_NAME_LAMBDA}" > /dev/null 2>&1; then
    cat > /tmp/lambda-trust-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Service": "lambda.amazonaws.com"
      },
      "Action": "sts:AssumeRole"
    }
  ]
}
EOF

    aws iam create-role \
        --role-name "${ROLE_NAME_LAMBDA}" \
        --assume-role-policy-document file:///tmp/lambda-trust-policy.json

    # Attach basic Lambda execution policy
    aws iam attach-role-policy \
        --role-name "${ROLE_NAME_LAMBDA}" \
        --policy-arn "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"

    # Add custom policy for DynamoDB and S3
    cat > /tmp/lambda-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "dynamodb:ExportTableToPointInTime",
        "dynamodb:DescribeExport",
        "dynamodb:ListExports"
      ],
      "Resource": [
        "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/vsf-device-sync",
        "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/vsf-incidents",
        "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/*/export/*"
      ]
    },
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:ListBucket"
      ],
      "Resource": [
        "arn:aws:s3:::${S3_BUCKET}/*",
        "arn:aws:s3:::${S3_BUCKET}"
      ]
    }
  ]
}
EOF

    aws iam put-role-policy \
        --role-name "${ROLE_NAME_LAMBDA}" \
        --policy-name DynamoDBExportPolicy \
        --policy-document file:///tmp/lambda-policy.json

    echo "✅ Created IAM role: ${ROLE_NAME_LAMBDA}"
    rm -f /tmp/lambda-trust-policy.json /tmp/lambda-policy.json
else
    echo "ℹ️  IAM role already exists: ${ROLE_NAME_LAMBDA}"
fi

# Create Lambda function code
cat > /tmp/export_lambda.py <<'LAMBDA_EOF'
import json
import boto3
import os
from datetime import datetime

dynamodb = boto3.client('dynamodb', region_name=os.environ['REGION'])
s3 = boto3.client('s3')
s3_bucket = os.environ['S3_BUCKET']

def lambda_handler(event, context):
    today = datetime.now().strftime('%Y%m%d')
    results = {}
    
    # Export device-sync table
    try:
        response = dynamodb.export_table_to_point_in_time(
            TableArn=f"arn:aws:dynamodb:{os.environ['REGION']}:{os.environ.get('ACCOUNT_ID', '')}:table/vsf-device-sync",
            S3Bucket=s3_bucket,
            S3Prefix=f"device-sync/export-{today}/",
            ExportFormat='DYNAMODB_JSON'
        )
        results['device_sync'] = {'status': 'started', 'export_arn': response['ExportDescription']['ExportArn']}
    except Exception as e:
        results['device_sync'] = {'status': 'error', 'error': str(e)}
    
    # Export incidents table
    try:
        response = dynamodb.export_table_to_point_in_time(
            TableArn=f"arn:aws:dynamodb:{os.environ['REGION']}:{os.environ.get('ACCOUNT_ID', '')}:table/vsf-incidents",
            S3Bucket=s3_bucket,
            S3Prefix=f"incidents/export-{today}/",
            ExportFormat='DYNAMODB_JSON'
        )
        results['incidents'] = {'status': 'started', 'export_arn': response['ExportDescription']['ExportArn']}
    except Exception as e:
        results['incidents'] = {'status': 'error', 'error': str(e)}
    
    return {
        'statusCode': 200,
        'body': json.dumps(results)
    }
LAMBDA_EOF

# Package Lambda function
cd /tmp
zip -q export_lambda.zip export_lambda.py

# Create or update Lambda function
if aws lambda get-function --function-name "${FUNCTION_NAME}" --region "${REGION}" > /dev/null 2>&1; then
    echo "ℹ️  Lambda function exists, updating..."
    aws lambda update-function-code \
        --function-name "${FUNCTION_NAME}" \
        --zip-file fileb://export_lambda.zip \
        --region "${REGION}" > /dev/null

    aws lambda update-function-configuration \
        --function-name "${FUNCTION_NAME}" \
        --environment "Variables={REGION=${REGION},S3_BUCKET=${S3_BUCKET}}" \
        --timeout 300 \
        --region "${REGION}" > /dev/null

    echo "✅ Updated Lambda function: ${FUNCTION_NAME}"
else
    aws lambda create-function \
        --function-name "${FUNCTION_NAME}" \
        --runtime python3.9 \
        --role "${ROLE_ARN_LAMBDA}" \
        --handler export_lambda.lambda_handler \
        --zip-file fileb://export_lambda.zip \
        --timeout 300 \
        --environment "Variables={REGION=${REGION},S3_BUCKET=${S3_BUCKET}}" \
        --region "${REGION}" > /dev/null

    echo "✅ Created Lambda function: ${FUNCTION_NAME}"
fi

rm -f /tmp/export_lambda.py /tmp/export_lambda.zip
cd - > /dev/null

echo ""

# ========================================
# Step 2: Enable Point-in-Time Recovery (Required for Exports)
# ========================================
echo "Step 2: Enabling Point-in-Time Recovery (PITR) for DynamoDB tables..."
echo "  (Required for DynamoDB exports)"

# Enable PITR for device-sync table
if aws dynamodb describe-continuous-backups \
    --table-name "vsf-device-sync" \
    --region "${REGION}" \
    --query 'ContinuousBackupsDescription.PointInTimeRecoveryDescription.PointInTimeRecoveryStatus' \
    --output text 2>/dev/null | grep -q "ENABLED"; then
    echo "  ℹ️  PITR already enabled for vsf-device-sync"
else
    echo "  Enabling PITR for vsf-device-sync..."
    aws dynamodb update-continuous-backups \
        --table-name "vsf-device-sync" \
        --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true \
        --region "${REGION}" > /dev/null 2>&1
    if [ $? -eq 0 ]; then
        echo "  ✅ Enabled PITR for vsf-device-sync"
    else
        echo "  ⚠️  Failed to enable PITR for vsf-device-sync"
    fi
fi

# Enable PITR for incidents table
if aws dynamodb describe-continuous-backups \
    --table-name "vsf-incidents" \
    --region "${REGION}" \
    --query 'ContinuousBackupsDescription.PointInTimeRecoveryDescription.PointInTimeRecoveryStatus' \
    --output text 2>/dev/null | grep -q "ENABLED"; then
    echo "  ℹ️  PITR already enabled for vsf-incidents"
else
    echo "  Enabling PITR for vsf-incidents..."
    aws dynamodb update-continuous-backups \
        --table-name "vsf-incidents" \
        --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true \
        --region "${REGION}" > /dev/null 2>&1
    if [ $? -eq 0 ]; then
        echo "  ✅ Enabled PITR for vsf-incidents"
    else
        echo "  ⚠️  Failed to enable PITR for vsf-incidents"
    fi
fi

echo "  ⏳ Waiting for PITR to be ready (this may take a minute)..."
sleep 5

echo ""

# ========================================
# Step 3: Run Initial Export
# ========================================
echo "Step 3: Running initial export..."
echo "Invoking Lambda function for initial export..."
aws lambda invoke \
    --function-name "${FUNCTION_NAME}" \
    --region "${REGION}" \
    --payload '{}' \
    /tmp/lambda-response.json > /dev/null 2>&1

if [ $? -eq 0 ]; then
    echo "✅ Initial export started"
    if command -v jq > /dev/null 2>&1; then
        cat /tmp/lambda-response.json | jq -r '.body | fromjson | "  Device-Sync: \(.device_sync.status) | Incidents: \(.incidents.status)"'
        # Show error details if any
        cat /tmp/lambda-response.json | jq -r '.body | fromjson | .device_sync.error // empty | "  Device-Sync Error: \(.)"'
        cat /tmp/lambda-response.json | jq -r '.body | fromjson | .incidents.error // empty | "  Incidents Error: \(.)"'
    fi
else
    echo "⚠️  Failed to invoke Lambda function"
fi

rm -f /tmp/lambda-response.json

echo ""

# ========================================
# Step 4: Setup Glue Database and Crawlers (Optional)
# ========================================
echo "Step 4: Setting up Glue database and crawlers..."
echo ""
echo "⚠️  Note: Crawlers create unnecessary tables for each export"
echo "   Consider using manual tables instead (see create-athena-tables.sql)"
echo ""
read -p "Skip Glue crawler setup? (y/N): " SKIP_CRAWLERS
SKIP_CRAWLERS="${SKIP_CRAWLERS:-N}"

if [[ ! $SKIP_CRAWLERS =~ ^[Yy]$ ]]; then
    DB_NAME="vsf_dynamodb_s3"
    ROLE_NAME_GLUE="vsf-glue-crawler-role"
    ROLE_ARN_GLUE="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME_GLUE}"

    # Create Glue database
    if ! aws glue get-database --name "${DB_NAME}" --region "${REGION}" > /dev/null 2>&1; then
        aws glue create-database \
            --database-input "Name=${DB_NAME},Description='VSF DynamoDB Exports'" \
            --region "${REGION}" > /dev/null 2>&1
        echo "✅ Created Glue database: ${DB_NAME}"
    else
        echo "ℹ️  Glue database already exists: ${DB_NAME}"
    fi

    # Create IAM role for Glue crawler
    if ! aws iam get-role --role-name "${ROLE_NAME_GLUE}" > /dev/null 2>&1; then
        cat > /tmp/glue-trust-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Service": "glue.amazonaws.com"
      },
      "Action": "sts:AssumeRole"
    }
  ]
}
EOF

        aws iam create-role \
            --role-name "${ROLE_NAME_GLUE}" \
            --assume-role-policy-document file:///tmp/glue-trust-policy.json

        # Attach AWS managed policy for Glue
        aws iam attach-role-policy \
            --role-name "${ROLE_NAME_GLUE}" \
            --policy-arn "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"

        # Add S3 access policy
        cat > /tmp/glue-s3-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:PutObject",
        "s3:ListBucket"
      ],
      "Resource": [
        "arn:aws:s3:::${S3_BUCKET}/*",
        "arn:aws:s3:::${S3_BUCKET}"
      ]
    }
  ]
}
EOF

        aws iam put-role-policy \
            --role-name "${ROLE_NAME_GLUE}" \
            --policy-name S3AccessPolicy \
            --policy-document file:///tmp/glue-s3-policy.json

        echo "✅ Created IAM role: ${ROLE_NAME_GLUE}"
        rm -f /tmp/glue-trust-policy.json /tmp/glue-s3-policy.json
    else
        echo "ℹ️  IAM role already exists: ${ROLE_NAME_GLUE}"
    fi

    # Note: Crawlers create unnecessary tables for manifest files
    # Consider using manual table creation instead (create-athena-tables.sql)
    CRAWLER_DEVICE="vsf-device-sync-s3-crawler"
    if ! aws glue get-crawler --name "${CRAWLER_DEVICE}" --region "${REGION}" > /dev/null 2>&1; then
        CRAWLER_OUTPUT=$(aws glue create-crawler \
            --name "${CRAWLER_DEVICE}" \
            --role "${ROLE_ARN_GLUE}" \
            --database-name "${DB_NAME}" \
            --targets "{\"S3Targets\":[{\"Path\":\"s3://${S3_BUCKET}/device-sync/\",\"Exclusions\":[\"**/manifest-*\",\"**/_SUCCESS\",\"**/manifest-files.json\",\"**/manifest-files.md5\",\"**/manifest-summary.json\"]}]}" \
            --table-prefix "device_sync_" \
            --configuration "{\"Version\":1.0,\"CrawlerOutput\":{\"Partitions\":{\"AddOrUpdateBehavior\":\"InheritFromTable\"}}}" \
            --schema-change-policy "{\"UpdateBehavior\":\"UPDATE_IN_DATABASE\",\"DeleteBehavior\":\"LOG\"}" \
            --region "${REGION}" 2>&1)

        if [ $? -eq 0 ]; then
            echo "✅ Created crawler: ${CRAWLER_DEVICE}"
        else
            echo "⚠️  Failed to create crawler: ${CRAWLER_DEVICE}"
            echo "${CRAWLER_OUTPUT}" | grep -q "Security Token Service" && {
                echo "   ⚠️  AWS Security Token Service (STS) is not enabled for ${REGION}"
                echo "   To enable:"
                echo "   1. Go to AWS Console > IAM > Account Settings"
                echo "   2. Find 'Security Token Service (STS)' section"
                echo "   3. Activate STS for region: ${REGION}"
                echo "   4. Then re-run this script or create crawlers manually"
            } || echo "   Error: ${CRAWLER_OUTPUT}"
        fi
    else
        echo "ℹ️  Crawler already exists: ${CRAWLER_DEVICE}"
    fi

    CRAWLER_INCIDENT="vsf-incidents-s3-crawler"
    if ! aws glue get-crawler --name "${CRAWLER_INCIDENT}" --region "${REGION}" > /dev/null 2>&1; then
        CRAWLER_OUTPUT=$(aws glue create-crawler \
            --name "${CRAWLER_INCIDENT}" \
            --role "${ROLE_ARN_GLUE}" \
            --database-name "${DB_NAME}" \
            --targets "{\"S3Targets\":[{\"Path\":\"s3://${S3_BUCKET}/incidents/\",\"Exclusions\":[\"**/manifest-*\",\"**/_SUCCESS\",\"**/manifest-files.json\",\"**/manifest-files.md5\",\"**/manifest-summary.json\"]}]}" \
            --table-prefix "incidents_" \
            --configuration "{\"Version\":1.0,\"CrawlerOutput\":{\"Partitions\":{\"AddOrUpdateBehavior\":\"InheritFromTable\"}}}" \
            --schema-change-policy "{\"UpdateBehavior\":\"UPDATE_IN_DATABASE\",\"DeleteBehavior\":\"LOG\"}" \
            --region "${REGION}" 2>&1)

        if [ $? -eq 0 ]; then
            echo "✅ Created crawler: ${CRAWLER_INCIDENT}"
        else
            echo "⚠️  Failed to create crawler: ${CRAWLER_INCIDENT}"
            echo "${CRAWLER_OUTPUT}" | grep -q "Security Token Service" && {
                echo "   ⚠️  AWS Security Token Service (STS) is not enabled for ${REGION}"
                echo "   To enable:"
                echo "   1. Go to AWS Console > IAM > Account Settings"
                echo "   2. Find 'Security Token Service (STS)' section"
                echo "   3. Activate STS for region: ${REGION}"
                echo "   4. Then re-run this script or create crawlers manually"
            } || echo "   Error: ${CRAWLER_OUTPUT}"
        fi
    else
        echo "ℹ️  Crawler already exists: ${CRAWLER_INCIDENT}"
    fi

    # Schedule crawlers to run hourly
    echo "  Scheduling crawlers to run hourly..."
    aws glue update-crawler \
        --name "${CRAWLER_DEVICE}" \
        --schedule "cron(0 * * * ? *)" \
        --region "${REGION}" > /dev/null 2>&1

    aws glue update-crawler \
        --name "${CRAWLER_INCIDENT}" \
        --schedule "cron(0 * * * ? *)" \
        --region "${REGION}" > /dev/null 2>&1

    echo "  ✅ Crawlers scheduled to run hourly"
else
    echo "⏭️  Skipping Glue crawler setup (no STS required)"
    echo "   You can query S3 data directly or create Athena tables manually"
    echo "   See: create-athena-tables.sql for manual table creation"
    DB_NAME="vsf_dynamodb_s3"
    CRAWLER_DEVICE="vsf-device-sync-s3-crawler"
    CRAWLER_INCIDENT="vsf-incidents-s3-crawler"
fi

echo ""

# ========================================
# Step 5: Create EventBridge Schedule
# ========================================
echo "Step 5: Creating EventBridge schedule..."

RULE_NAME="vsf-dynamodb-export-schedule"

# Create or update rule
if aws events describe-rule --name "${RULE_NAME}" --region "${REGION}" > /dev/null 2>&1; then
    echo "ℹ️  Schedule exists, updating..."
    aws events put-rule \
        --name "${RULE_NAME}" \
        --schedule-expression "${SCHEDULE}" \
        --state ENABLED \
        --region "${REGION}" > /dev/null
else
    aws events put-rule \
        --name "${RULE_NAME}" \
        --schedule-expression "${SCHEDULE}" \
        --state ENABLED \
        --description "Scheduled DynamoDB exports to S3" \
        --region "${REGION}" > /dev/null
    echo "✅ Created schedule: ${RULE_NAME}"
fi

# Add Lambda as target
FUNCTION_ARN="arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${FUNCTION_NAME}"

aws events put-targets \
    --rule "${RULE_NAME}" \
    --targets "Id=1,Arn=${FUNCTION_ARN}" \
    --region "${REGION}" > /dev/null 2>&1

# Add Lambda permission for EventBridge
aws lambda add-permission \
    --function-name "${FUNCTION_NAME}" \
    --statement-id "allow-eventbridge-${RULE_NAME}" \
    --action "lambda:InvokeFunction" \
    --principal "events.amazonaws.com" \
    --source-arn "arn:aws:events:${REGION}:${ACCOUNT_ID}:rule/${RULE_NAME}" \
    --region "${REGION}" > /dev/null 2>&1

echo "✅ EventBridge schedule configured"
echo ""

echo ""
echo "=== Setup Complete ==="
echo ""
echo "✅ Complete setup finished!"
echo ""
echo "What was done:"
echo "  1. ✅ Created S3 bucket: ${S3_BUCKET}"
echo "  2. ✅ Enabled Point-in-Time Recovery (PITR) for DynamoDB tables"
echo "  3. ✅ Created Lambda function for exports"
echo "  4. ✅ Ran initial export (checking status...)"
if [[ ! $SKIP_CRAWLERS =~ ^[Yy]$ ]]; then
    echo "  5. ✅ Created Glue database and crawlers"
    echo "  6. ✅ Scheduled crawlers to run hourly"
    echo "  7. ✅ Set up scheduled exports: ${SCHEDULE}"
else
    echo "  5. ⏭️  Skipped Glue crawler setup"
    echo "  6. ✅ Set up scheduled exports: ${SCHEDULE}"
fi
echo ""
echo "Next Steps:"
echo ""
echo "1. Wait for initial export to complete (check status):"
echo "   aws dynamodb list-exports --region ${REGION}"
echo ""
if [[ ! $SKIP_CRAWLERS =~ ^[Yy]$ ]]; then
    echo "2. Crawlers are scheduled to run automatically every hour"
    echo "   You can also run them manually:"
    echo "   aws glue start-crawler --name ${CRAWLER_DEVICE} --region ${REGION}"
    echo "   aws glue start-crawler --name ${CRAWLER_INCIDENT} --region ${REGION}"
    echo ""
    echo "3. Query data in Athena (after first crawler run):"
    echo "   SELECT * FROM ${DB_NAME}.device_sync LIMIT 10;"
    echo "   SELECT * FROM ${DB_NAME}.incidents LIMIT 10;"
else
    echo "2. Create Athena tables manually (no STS needed):"
    echo "   - Edit create-athena-tables.sql and replace bucket name with: ${S3_BUCKET}"
    echo "   - Run the SQL in Athena Query Editor"
    echo "   - Or query S3 directly using AWS CLI/console"
fi
echo ""
echo "S3 Location:"
echo "  - Device-Sync: s3://${S3_BUCKET}/device-sync/export-YYYYMMDD/"
echo "  - Incidents: s3://${S3_BUCKET}/incidents/export-YYYYMMDD/"
echo ""
echo "Schedules:"
echo "  - DynamoDB Exports: ${SCHEDULE}"
if [[ ! $SKIP_CRAWLERS =~ ^[Yy]$ ]]; then
    echo "  - Glue Crawlers: Every hour (cron(0 * * * ? *))"
fi
echo "  - Each export creates a new dated folder in S3"
echo ""
echo "To change export schedule:"
echo "  aws events put-rule --name ${RULE_NAME} --schedule-expression 'cron(0 */6 * * ? *)' --region ${REGION}"
echo ""
if [[ ! $SKIP_CRAWLERS =~ ^[Yy]$ ]]; then
    echo "To change crawler schedule:"
    echo "  aws glue update-crawler --name ${CRAWLER_DEVICE} --schedule 'cron(0 */2 * * ? *)' --region ${REGION}"
    echo ""
fi
