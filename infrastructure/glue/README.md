# AWS Glue and Athena Setup

This directory contains scripts and SQL files for setting up AWS Glue Data Catalog, Athena tables, and managing DynamoDB exports to S3 for querying in Athena.

## 📁 Directory Structure

```
glue/
├── README.md                          # This file
├── setup-dynamodb-exports.sh          # Complete setup: Lambda, EventBridge, S3, Glue
├── cleanup-spam-tables.sh              # Clean up spam tables and disable crawlers
└── create-athena-tables.sql            # Manual Athena table creation with partition projection
```

## 🚀 Quick Start

### Option 1: Complete Automated Setup (Recommended for First Time)

```bash
# Run complete setup (creates Lambda, EventBridge, S3, Glue crawlers)
./setup-dynamodb-exports.sh [S3_BUCKET] [SCHEDULE]

# Example: Custom bucket and hourly schedule
./setup-dynamodb-exports.sh my-custom-bucket "cron(0 * * * ? *)"
```

### Option 2: Manual Tables (Recommended - No Crawlers)

```bash
# 1. Clean up any existing spam tables and disable crawlers
./cleanup-spam-tables.sh

# 2. Edit create-athena-tables.sql and replace bucket name
# 3. Run SQL in Athena Query Editor
```

## 📋 Detailed Documentation

### Scripts

#### `setup-dynamodb-exports.sh`

Complete automated setup script that creates the entire DynamoDB export pipeline.

**What it does:**
1. Creates S3 bucket for exports
2. Enables Point-in-Time Recovery (PITR) for DynamoDB tables (required for exports)
3. Creates Lambda function for scheduled exports
4. Runs initial export
5. Creates Glue database and crawlers (optional)
6. Sets up EventBridge schedule for automatic exports

**Usage:**
```bash
./setup-dynamodb-exports.sh [S3_BUCKET] [SCHEDULE]

# Arguments:
#   S3_BUCKET: S3 bucket name (default: vsf-dynamodb-export-{ACCOUNT_ID})
#   SCHEDULE:  Cron expression (default: cron(0 0 * * ? *) - daily at midnight UTC)
```

**Examples:**
```bash
# Default setup (daily exports)
./setup-dynamodb-exports.sh

# Custom bucket, hourly exports
./setup-dynamodb-exports.sh my-exports-bucket "cron(0 * * * ? *)"

# Every 6 hours
./setup-dynamodb-exports.sh my-exports-bucket "cron(0 */6 * * ? *)"
```

**Prerequisites:**
- AWS CLI configured with appropriate permissions
- DynamoDB tables (`vsf-incidents`, `vsf-device-sync`) must exist
- Region: `ap-southeast-1` (configurable in script)

**Output:**
- S3 bucket: `s3://{BUCKET}/device-sync/export-YYYYMMDD/`
- S3 bucket: `s3://{BUCKET}/incidents/export-YYYYMMDD/`
- Lambda function: `vsf-dynamodb-export-scheduler`
- EventBridge rule: `vsf-dynamodb-export-schedule`
- Glue database: `vsf_dynamodb_s3` (if crawlers enabled)
- Glue crawlers: `vsf-device-sync-s3-crawler`, `vsf-incidents-s3-crawler` (optional)

**Note:** Glue crawlers require AWS STS (Security Token Service) to be enabled. If STS is not enabled, the script will skip crawler setup and recommend manual table creation.

#### `cleanup-spam-tables.sh`

Cleans up spam tables created by Glue crawlers and disables crawlers.

**What it does:**
1. Deletes spam tables matching patterns:
   - `device_sync_01769042283218_*` (export timestamp tables)
   - `incidents_01769042283218_*` (export timestamp tables)
   - Other crawler-generated spam tables
2. Keeps important tables:
   - `device_sync_raw`, `device_sync` (if manually created)
   - `incidents_raw`, `incidents` (if manually created)
3. Disables crawler schedules (prevents future spam)

**Usage:**
```bash
./cleanup-spam-tables.sh
```

**Features:**
- Parallel deletion (batches of 20) for faster cleanup
- Colored output for better visibility
- Safe: Only deletes spam tables, preserves manual tables
- Disables crawlers to prevent future spam

**When to use:**
- After crawlers have created many spam tables
- When switching from crawlers to manual tables
- To clean up before creating manual tables

#### `create-athena-tables.sql`

SQL script to create manual Athena tables with partition projection.

**What it creates:**
1. **Database:** `vsf_dynamodb_s3` (if not exists)
2. **Raw Tables:**
   - `device_sync_raw` - Raw DynamoDB JSON from exports
   - `incidents_raw` - Raw DynamoDB JSON from exports
3. **Views:**
   - `device_sync` - Flattened view of device-sync data
   - `incidents` - Flattened view of incidents data

**Features:**
- **Partition Projection:** Automatically discovers new exports without crawlers
- **No Maintenance:** New exports are queryable immediately
- **Performance:** Query-time partition discovery (no metadata refresh needed)
- **No Spam:** Single table per data type (no per-export tables)

**Usage:**
1. Edit the SQL file and replace bucket name:
   ```sql
   -- Replace this:
   LOCATION 's3://vsf-dynamodb-export-037776138283/device-sync/'
   
   -- With your bucket:
   LOCATION 's3://vsf-dynamodb-export-YOUR_ACCOUNT_ID/device-sync/'
   ```

2. Run in Athena Query Editor:
   - Open AWS Athena Console
   - Paste SQL from `create-athena-tables.sql`
   - Execute

3. Query data:
   ```sql
   -- Query device-sync data
   SELECT * FROM vsf_dynamodb_s3.device_sync LIMIT 10;
   
   -- Query incidents data
   SELECT * FROM vsf_dynamodb_s3.incidents LIMIT 10;
   
   -- Filter by date (partition projection)
   SELECT * FROM vsf_dynamodb_s3.incidents 
   WHERE "export_date" = '20260128';
   ```

**Partition Projection Configuration:**
- **Type:** Date-based
- **Format:** `yyyyMMdd` (e.g., `20260128`)
- **Range:** `20260101` to `20300101`
- **Location Template:** `s3://{BUCKET}/{TYPE}/export-${export_date}/AWSDynamoDB/*/data/`

**Benefits over Crawlers:**
- ✅ No table spam (one table per data type)
- ✅ Automatic discovery of new exports
- ✅ No crawler scheduling needed
- ✅ No STS requirement
- ✅ Better query performance
- ✅ Zero maintenance

## 🔄 Data Flow

```
┌─────────────────────┐
│  DynamoDB Tables     │
│  • vsf-incidents    │
│  • vsf-device-sync  │
└──────────┬──────────┘
           │
           │ DynamoDB Export
           │ (via Lambda)
           │
           ▼
┌─────────────────────┐
│      S3 Bucket       │
│  • device-sync/     │
│    export-YYYYMMDD/ │
│  • incidents/       │
│    export-YYYYMMDD/ │
└──────────┬──────────┘
           │
           │ Query via Athena
           │
           ▼
┌─────────────────────┐
│   Athena Tables      │
│  (Manual with        │
│   Partition          │
│   Projection)        │
└─────────────────────┘
```

## 📊 Table Schemas

### `device_sync_raw` / `device_sync`

**Raw Table:** Stores raw DynamoDB JSON export format

**View Columns:**
- `site_id` (String) - Site identifier
- `message_id` (String) - Unique message ID
- `message_type` (String) - "status" or "camera_update"
- `topic` (String) - MQTT topic
- `status` (String) - Sync status (STARTED, SUCCESS, FAILED, STOPPED)
- `timestamp` (Timestamp) - Message timestamp
- `total_cameras` (Bigint) - Total cameras synced
- `new_cameras` (Bigint) - New cameras added
- `updated_cameras` (Bigint) - Cameras updated
- `created_at` (Bigint) - Unix timestamp

### `incidents_raw` / `incidents`

**Raw Table:** Stores raw DynamoDB JSON export format

**View Columns:**
- `site_id` (String) - Site identifier
- `incident_id` (String) - Unique incident ID
- `device_id` (String) - Camera/device ID
- `device_name` (String) - Camera/device name
- `incident_type` (String) - Type of incident (e.g., "camera_offline")
- `severity` (String) - Severity level (high, critical)
- `detected_at` (Timestamp) - When incident was detected
- `recovery_time_minutes` (Double) - Time to resolution (for resolved incidents)
- `resolution_status` (String) - "active" or "resolved"
- `resolved_at` (Timestamp) - When incident was resolved
- `created_at` (Bigint) - Unix timestamp
- `camera_info` (Map) - Camera metadata (area, FLOC, IP, etc.)

## 🔧 Configuration

### Region

All scripts use `ap-southeast-1` by default. To change:

```bash
# Edit scripts and change REGION variable
REGION="your-region"
```

### S3 Bucket

Default bucket name: `vsf-dynamodb-export-{ACCOUNT_ID}`

To use a custom bucket:
```bash
./setup-dynamodb-exports.sh my-custom-bucket-name
```

### Export Schedule

Default schedule: `cron(0 0 * * ? *)` (daily at midnight UTC)

Common schedules:
- **Hourly:** `cron(0 * * * ? *)`
- **Every 6 hours:** `cron(0 */6 * * ? *)`
- **Every 12 hours:** `cron(0 */12 * * ? *)`
- **Daily:** `cron(0 0 * * ? *)`
- **Weekly:** `cron(0 0 ? * MON *)`

To change schedule:
```bash
# Update EventBridge rule
aws events put-rule \
  --name vsf-dynamodb-export-schedule \
  --schedule-expression "cron(0 */6 * * ? *)" \
  --region ap-southeast-1
```

### Partition Projection Date Range

In `create-athena-tables.sql`, the partition projection range is:
- **Start:** `20260101`
- **End:** `20300101`

To change, edit the `projection.export_date.range` property:
```sql
'projection.export_date.range' = '20200101,20351231'
```

## 🔍 Troubleshooting

### Exports Not Running

```bash
# Check Lambda function
aws lambda get-function --function-name vsf-dynamodb-export-scheduler --region ap-southeast-1

# Check Lambda logs
aws logs tail /aws/lambda/vsf-dynamodb-export-scheduler --follow --region ap-southeast-1

# Check EventBridge rule
aws events describe-rule --name vsf-dynamodb-export-schedule --region ap-southeast-1

# Manually trigger export
aws lambda invoke \
  --function-name vsf-dynamodb-export-scheduler \
  --region ap-southeast-1 \
  --payload '{}' \
  /tmp/response.json
```

### PITR Not Enabled

```bash
# Check PITR status
aws dynamodb describe-continuous-backups \
  --table-name vsf-incidents \
  --region ap-southeast-1 \
  --query 'ContinuousBackupsDescription.PointInTimeRecoveryDescription.PointInTimeRecoveryStatus'

# Enable PITR manually
aws dynamodb update-continuous-backups \
  --table-name vsf-incidents \
  --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true \
  --region ap-southeast-1
```

### No Data in Athena

1. **Check if exports exist in S3:**
   ```bash
   aws s3 ls s3://vsf-dynamodb-export-{ACCOUNT_ID}/incidents/ --recursive
   ```

2. **Check export status:**
   ```bash
   aws dynamodb list-exports --region ap-southeast-1
   ```

3. **Verify table location in Athena:**
   ```sql
   SHOW CREATE TABLE vsf_dynamodb_s3.incidents_raw;
   ```

4. **Test partition projection:**
   ```sql
   SELECT COUNT(*) FROM vsf_dynamodb_s3.incidents_raw 
   WHERE "export_date" = '20260128';
   ```

### Crawler Errors

If crawlers fail with STS errors:
1. Enable STS in IAM Account Settings
2. Or skip crawlers and use manual tables (recommended)

### Table Spam

If crawlers create too many tables:
```bash
# Clean up spam tables
./cleanup-spam-tables.sh

# Then create manual tables
# (run create-athena-tables.sql in Athena)
```

## 📝 Best Practices

### Recommended Approach: Manual Tables

1. **Skip crawlers** when running `setup-dynamodb-exports.sh`
2. **Use manual tables** with partition projection (`create-athena-tables.sql`)
3. **Benefits:**
   - No table spam
   - Automatic discovery of new exports
   - Better performance
   - No maintenance

### Export Frequency

- **High-frequency data:** Hourly exports (`cron(0 * * * ? *)`)
- **Standard monitoring:** Daily exports (`cron(0 0 * * ? *)`)
- **Low-frequency data:** Weekly exports (`cron(0 0 ? * MON *)`)

### S3 Storage

- Exports are stored in dated folders: `export-YYYYMMDD/`
- Old exports can be archived or deleted based on retention policy
- Consider S3 Lifecycle policies for automatic cleanup

### Query Performance

- Use partition projection date filters when possible:
  ```sql
  WHERE "export_date" = '20260128'  -- Good
  WHERE "export_date" >= '20260101' AND "export_date" <= '20260131'  -- Good
  ```
- Avoid scanning all partitions:
  ```sql
  -- Bad: Scans all dates
  SELECT * FROM vsf_dynamodb_s3.incidents
  ```

## 🔗 Related Documentation

- [DynamoDB Setup](../dynamodb/README.md)
- [AWS Athena Partition Projection](https://docs.aws.amazon.com/athena/latest/ug/partition-projection.html)
- [DynamoDB Point-in-Time Recovery](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/PointInTimeRecovery.html)
- [DynamoDB Exports](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DataExport.html)

## 📄 License

Part of the VSF Device Sync and Incident Management system.
