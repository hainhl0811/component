# DynamoDB Setup and Management

This directory contains scripts and configuration files for setting up and managing DynamoDB tables, IoT Core Rules, and IAM policies for the VSF device sync and incident management system.

## 📁 Directory Structure

```
dynamodb/
├── README.md                          # This file
├── setup-incidents-table.sh           # Create vsf-incidents DynamoDB table
├── setup-device-sync-table.sh         # Create vsf-device-sync DynamoDB table
├── setup-incidents-iot-rule.sh        # Create IoT Rule for incidents → DynamoDB
├── setup-device-sync-iot-rules.sh     # Create IoT Rules for device-sync → DynamoDB
├── clear-incidents-table.sh           # Clear all items from vsf-incidents table
├── create-test-incident.py            # Create test incident for testing
├── iot-rule-sql.sql                   # IoT Rule SQL template (reference)
└── iam-policy.json                    # IAM policy template (reference)
```

## 🚀 Quick Start

### 1. Create DynamoDB Tables

```bash
# Create incidents table
./setup-incidents-table.sh

# Create device-sync table
./setup-device-sync-table.sh
```

### 2. Create IoT Core Rules

```bash
# Create IoT Rule for incidents (creates IAM role if needed)
./setup-incidents-iot-rule.sh

# Create IoT Rules for device-sync messages
./setup-device-sync-iot-rules.sh
```

### 3. Verify Setup

```bash
# Check incidents table
aws dynamodb describe-table --table-name vsf-incidents --region ap-southeast-1

# Check device-sync table
aws dynamodb describe-table --table-name vsf-device-sync --region ap-southeast-1

# List IoT Rules
aws iot list-topic-rules --region ap-southeast-1 | grep vsf
```

## 📋 Detailed Documentation

### Tables

#### `vsf-incidents` Table

Stores incident messages from the `@incident-forwarder` component.

**Schema:**
- **Partition Key:** `site_id` (String) - Site identifier (e.g., TMDM, VHGP)
- **Sort Key:** `incident_id` (String) - Unique incident identifier (e.g., INC-20260128123456-abc12345)
- **Attributes:**
  - `device_id` (String) - Camera/device identifier
  - `device_name` (String) - Camera/device name
  - `incident_type` (String) - Type of incident (e.g., "camera_offline")
  - `severity` (String) - Severity level (e.g., "high", "critical")
  - `detected_at` (String) - ISO timestamp when incident was detected
  - `camera_info` (Map) - Camera metadata (area, FLOC, IP, etc.)
  - `recovery_time_minutes` (Number) - Time to resolution in minutes (for resolved incidents)
  - `resolution_status` (String) - "active" or "resolved"
  - `resolved_at` (String) - ISO timestamp when incident was resolved
  - `created_at` (Number) - Unix timestamp when message was received by IoT Core
  - `ttl` (Number) - Time-to-live for automatic cleanup (30 days)

**TTL:** Enabled (30 days retention)

**Created by:** `setup-incidents-table.sh`

#### `vsf-device-sync` Table

Stores device-sync status and camera update messages from the `@device-sync` component.

**Schema:**
- **Partition Key:** `site_id` (String) - Site identifier
- **Sort Key:** `message_id` (String) - Unique message identifier
- **Attributes:**
  - `topic` (String) - MQTT topic
  - `message_type` (String) - "status" or "camera_update"
  - `status` (String) - Sync status (STARTED, SUCCESS, FAILED, STOPPED)
  - `timestamp` (String) - ISO timestamp
  - `total_cameras` (Number) - Total cameras synced
  - `new_cameras` (Number) - New cameras added
  - `updated_cameras` (Number) - Cameras updated
  - `payload` (Map) - Full message payload
  - `created_at` (Number) - Unix timestamp
  - `ttl` (Number) - Time-to-live for automatic cleanup (30 days)

**TTL:** Enabled (30 days retention)

**Created by:** `setup-device-sync-table.sh`

### IoT Core Rules

#### `vsf_incidents_to_dynamodb`

Routes incident messages from `vsf/incidents/+` topics to the `vsf-incidents` DynamoDB table.

**Source Topic Pattern:** `vsf/incidents/+`  
**Destination:** `vsf-incidents` table  
**Created by:** `setup-incidents-iot-rule.sh`

**SQL Logic:**
- Extracts `site_id` from topic (e.g., `vsf/incidents/TMDM` → `TMDM`)
- Extracts `incident_id` from NGSI-LD payload ID
- Extracts all incident fields from NGSI-LD payload structure
- Includes recovery fields (`recovery_time_minutes`, `resolution_status`, `resolved_at`)

#### `vsf_device_sync_status_to_dynamodb`

Routes device-sync status messages from `vsf/device-sync/+/status` topics to the `vsf-device-sync` DynamoDB table.

**Source Topic Pattern:** `vsf/device-sync/+/status`  
**Destination:** `vsf-device-sync` table  
**Created by:** `setup-device-sync-iot-rules.sh`

**SQL Logic:**
- Filters out `IN_PROGRESS` messages (only stores STARTED, SUCCESS, FAILED, STOPPED)
- Extracts `site_id` from topic
- Includes sync progress and statistics

#### `vsf_device_sync_cameras_to_dynamodb`

Routes device-sync camera update messages from `vsf/device-sync/+/cameras/update` topics to the `vsf-device-sync` DynamoDB table.

**Source Topic Pattern:** `vsf/device-sync/+/cameras/update`  
**Destination:** `vsf-device-sync` table  
**Created by:** `setup-device-sync-iot-rules.sh`

**SQL Logic:**
- Extracts `site_id` from topic
- Includes camera update counts (new_count, updated_count, total_count)

### IAM Role

#### `IoTDynamoDBIncidentsRole`

IAM role used by IoT Core Rules to write to DynamoDB tables.

**Permissions:**
- `dynamodb:PutItem` on `vsf-incidents` table
- `dynamodb:PutItem` on `vsf-device-sync` table

**Created by:** `setup-incidents-iot-rule.sh` (automatically creates role if it doesn't exist)

**Policy Document:** See `iam-policy.json` (template)

## 🛠️ Scripts Reference

### `setup-incidents-table.sh`

Creates the `vsf-incidents` DynamoDB table with:
- Composite primary key (`site_id`, `incident_id`)
- Pay-per-request billing mode
- TTL enabled (30 days)

**Usage:**
```bash
./create-table.sh
```

**Output:**
- Creates table
- Waits for table to be active
- Enables TTL
- Prints table ARN

### `setup-device-sync-table.sh`

Creates the `vsf-device-sync` DynamoDB table with:
- Composite primary key (`site_id`, `message_id`)
- Pay-per-request billing mode
- TTL enabled (30 days)

**Usage:**
```bash
./create-device-sync-table.sh
```

### `setup-incidents-iot-rule.sh`

Creates the IoT Core Rule `vsf_incidents_to_dynamodb` that routes incident messages to DynamoDB.

**Features:**
- Creates IAM role if it doesn't exist
- Updates IAM policy to include both tables
- Creates or updates IoT Rule
- Handles errors gracefully

**Usage:**
```bash
./create-iot-rule.sh
```

**Prerequisites:**
- AWS CLI configured with appropriate permissions
- Region: `ap-southeast-1` (configurable in script)

### `setup-device-sync-iot-rules.sh`

Creates two IoT Core Rules for device-sync messages:
1. `vsf_device_sync_status_to_dynamodb` - Status messages
2. `vsf_device_sync_cameras_to_dynamodb` - Camera update messages

**Features:**
- Updates IAM policy to include device-sync table
- Creates or updates both rules
- Filters IN_PROGRESS messages (status rule only)

**Usage:**
```bash
./create-device-sync-rules.sh
```

**Prerequisites:**
- IAM role `IoTDynamoDBIncidentsRole` must exist (created by `setup-incidents-iot-rule.sh`)

### `clear-incidents-table.sh`

Clears all items from the `vsf-incidents` DynamoDB table.

**Safety:**
- Requires explicit confirmation (`yes` argument)
- Shows item count before deletion
- Deletes in batches (25 items at a time)

**Usage:**
```bash
# Preview (shows count only)
./clear-incidents-table.sh

# Actually delete (requires confirmation)
./clear-incidents-table.sh yes
```

**Warning:** This permanently deletes all incidents. Use with caution!

### `create-test-incident.py`

Creates a test incident by inserting directly into the `message_queue` SQLite table. The incident will be processed by the `@incident-forwarder` component using the same code path as real incidents.

**Features:**
- Supports both "new" (active) and "resolved" incidents
- Uses same NGSI-LD payload format as component
- Automatically detects database path (Greengrass or local)

**Usage:**
```bash
# Create active incident (default)
python3 create-test-incident.py [SITE_ID] new

# Create resolved incident with recovery time
python3 create-test-incident.py [SITE_ID] resolved

# Examples
python3 create-test-incident.py VHGP new
python3 create-test-incident.py TMDM resolved
```

**Prerequisites:**
- Python 3
- Access to SQLite database (same path as component uses)
- Component database must exist

**Output:**
- Creates incident in `message_queue` table
- Component will pick it up and publish to MQTT
- Incident will appear in DynamoDB after processing

## 🔧 Configuration

### Region

All scripts use `ap-southeast-1` by default. To change:

```bash
# Edit scripts and change REGION variable
REGION="your-region"
```

### Table Names

Default table names:
- `vsf-incidents` - Incidents table
- `vsf-device-sync` - Device sync table

To change, edit the `TABLE_NAME` variable in each script.

### TTL Duration

TTL is set to 30 days (2,592,000 seconds). Items are automatically deleted after TTL expires.

To change TTL, update the `ttl` attribute calculation in IoT Rules or modify items directly.

## 📊 Data Flow

```
┌─────────────────────┐
│  Greengrass Device  │
└──────────┬──────────┘
           │
           │ MQTT Messages
           │
           ▼
┌─────────────────────┐
│   AWS IoT Core      │
│   (MQTT Broker)     │
└──────────┬──────────┘
           │
           │ IoT Rules
           │
           ▼
┌─────────────────────┐
│    DynamoDB Tables  │
│  • vsf-incidents    │
│  • vsf-device-sync  │
└──────────┬──────────┘
           │
           │ DynamoDB Export
           │ (hourly)
           │
           ▼
┌─────────────────────┐
│      S3 Bucket       │
│  (DynamoDB Exports) │
└──────────┬──────────┘
           │
           │ Glue Crawler
           │ (disabled)
           │
           ▼
┌─────────────────────┐
│   Athena Tables     │
│  (Manual with       │
│   Partition         │
│   Projection)       │
└─────────────────────┘
```

## 🔍 Troubleshooting

### Table Not Found

```bash
# Check if table exists
aws dynamodb describe-table --table-name vsf-incidents --region ap-southeast-1

# Create if missing
./setup-incidents-table.sh
```

### IoT Rule Not Working

```bash
# Check rule exists
aws iot get-topic-rule --rule-name vsf_incidents_to_dynamodb --region ap-southeast-1

# Check IAM role
aws iam get-role --role-name IoTDynamoDBIncidentsRole

# Test rule (publish test message)
aws iot-data publish \
  --topic "vsf/incidents/TEST" \
  --payload '{"id":"urn:ngsi-ld:Incident:TEST-001","type":"Incident"}' \
  --region ap-southeast-1
```

### No Data in DynamoDB

1. **Check MQTT messages are being published:**
   ```bash
   # Monitor IoT Core logs or use AWS Console
   # Check component logs
   sudo tail -f /greengrass/v2/logs/com.vsf.IncidentMessageForwarder.log
   ```

2. **Check IoT Rule is active:**
   ```bash
   aws iot get-topic-rule --rule-name vsf_incidents_to_dynamodb --region ap-southeast-1 | jq '.rule.ruleDisabled'
   # Should be false
   ```

3. **Check IAM permissions:**
   ```bash
   aws iam get-role-policy \
     --role-name IoTDynamoDBIncidentsRole \
     --policy-name DynamoDBWritePolicy
   ```

### TTL Not Working

```bash
# Check TTL is enabled
aws dynamodb describe-time-to-live --table-name vsf-incidents --region ap-southeast-1

# Enable if needed
aws dynamodb update-time-to-live \
  --table-name vsf-incidents \
  --time-to-live-specification Enabled=true,AttributeName=ttl \
  --region ap-southeast-1
```

## 📝 Notes

- **TTL:** Items are automatically deleted 30 days after creation (based on `ttl` attribute)
- **Billing:** Tables use pay-per-request billing (no provisioned capacity needed)
- **Region:** All resources are created in `ap-southeast-1` by default
- **IAM Role:** Shared between all IoT Rules (created once, reused)
- **SQL Limitations:** AWS IoT SQL doesn't support `split()`, so `replace()` is used to extract site_id from topics

## 🔗 Related Documentation

- [Incident Forwarder Component](../incident-forwarder/README.md)
- [Device Sync Component](../device-sync-greengrass-component-master/device-sync-greengrass-component-master/README.md)
- [Athena Tables Setup](../incident-forwarder/dynamodb-setup/glue/create-athena-tables.sql)

## 📄 License

Part of the VSF Device Sync and Incident Management system.
