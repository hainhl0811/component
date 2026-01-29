# Incident Message Forwarder Component

AWS IoT Greengrass V2 component để forward incidents từ SQLite message queue lên AWS IoT Core qua MQTT với hỗ trợ retry logic và offline resilience.

## Tính năng

- **Offline Resilience**: Messages được queue trong SQLite khi network không available
- **Automatic Retry**: Exponential backoff với configurable max retries
- **Batch Processing**: Process nhiều messages mỗi cycle (configurable) - 10x faster
- **Duplicate Prevention**: Tự động phòng chống duplicate incidents với state tracking
- **Deduplication**: Chặn duplicate messages trong queue dựa trên device_id
- **Priority Queue**: High-severity incidents được xử lý trước
- **Failure Tracking**: Failed messages được log với error details

## Cấu trúc thư mục

```
incident-forwarder/
├── .env                    # Environment variables (gitignored)
├── .gitignore              # Git ignore rules
├── recipe.yaml             # Greengrass component recipe template
├── requirements.txt        # Python dependencies
├── build.sh                # Build script để tạo artifacts
├── src/                    # Source code
│   ├── __init__.py
│   ├── forwarder_service.py   # Entry point
│   ├── config.py              # Configuration management
│   ├── message_queue_dao.py   # Database access for message_queue table
│   ├── camera_monitor.py      # Camera monitoring and incident creation
│   ├── camera_state_tracker.py # State tracking for duplicate prevention
│   └── incident_dao.py        # Incident processing utilities (legacy)
└── README.md

# Generated khi build (gitignored):
├── artifacts/              # Build artifacts
│   └── com.vsf.IncidentMessageForwarder/
│       └── 1.0.0/
│           └── artifacts.zip
└── recipe-1.0.0.yaml       # Generated recipe
```

## Cấu hình

Tất cả cấu hình được lưu trong file `.env`:

```bash
# Site Configuration
SITE_ID=site-001

# Polling Configuration
POLL_INTERVAL=10
BATCH_SIZE=10

# Retry Configuration
MAX_RETRIES=5
RETRY_DELAY=10

# Incident Creation Rules
MIN_OFFLINE_MINUTES=5  # Min minutes offline before creating incident (one per offline period)

# Database Configuration
# DB_PATH is set automatically by recipe.yaml when deployed
# For local testing, set manually: DB_PATH=/tmp/device_sync.db

# MQTT Configuration
MQTT_TOPIC_PREFIX=vsf/incidents

# Logging
LOG_LEVEL=INFO
STATS_INTERVAL=10
```

**Lưu ý**: Copy file `.env.example` thành `.env` và điền thông tin thực tế:

```bash
cp .env.example .env
# Sau đó edit .env với thông tin của bạn
```

## MQTT Topics

### Published Topics

1. **vsf/incidents/{site_id}** - Incident notifications
   ```json
   {
     "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
     "id": "urn:ngsi-ld:Incident:INC-20260101100000-abc12345",
     "type": "Incident",
     "device_id": {
       "type": "Property",
       "value": "CAM-192-168-1-100"
     },
     "incident_type": {
       "type": "Property",
       "value": "camera_offline"
     },
     "severity": {
       "type": "Property",
       "value": "high"
     },
     "detected_at": {
       "type": "Property",
       "value": "2026-01-01T10:00:00Z",
       "observedAt": "2026-01-01T10:00:00Z"
     }
   }
   ```

## Test Local

Trước khi deploy lên Greengrass, test component local:

```bash
# Đảm bảo đã cấu hình .env file hoặc set DB_PATH
# Install dependencies
pip3 install -r requirements.txt

# Load .env hoặc set DB_PATH manually
export $(cat .env | grep -v '^#' | xargs)
# Hoặc: export DB_PATH=/tmp/device_sync.db

# Run
cd src && python3 forwarder_service.py
```

Hoặc test với arguments:

```bash
python3 src/forwarder_service.py \
  --site-id site-001 \
  --poll-interval 10 \
  --batch-size 10 \
  --log-level INFO
```

## Deploy lên Greengrass

### 1. Build artifacts cho version mới

```bash
# Build version 1.0.0
./build.sh 1.0.0

# Hoặc build version khác
./build.sh 1.0.1
```

### 2. Upload artifacts lên S3

```bash
# Thay YOUR_BUCKET bằng S3 bucket của bạn
VERSION=1.0.0
aws s3 cp artifacts/com.vsf.IncidentMessageForwarder/${VERSION}/artifacts.zip \
  s3://YOUR_BUCKET/com.vsf.IncidentMessageForwarder/${VERSION}/artifacts.zip
```

### 3. Cập nhật recipe

Sửa URI trong `recipe-${VERSION}.yaml`:

```yaml
Artifacts:
  - URI: s3://YOUR_BUCKET/com.vsf.IncidentMessageForwarder/1.0.0/artifacts.zip
```

### 4. Tạo component trên AWS IoT

```bash
aws greengrassv2 create-component-version \
  --inline-recipe fileb://recipe-1.0.0.yaml
```

### 5. Deploy component

Sử dụng AWS Console hoặc CLI để deploy component lên Greengrass Core device.

---

## Version Management với Git

### Tạo version mới

```bash
# 1. Sửa code trong src/
# 2. Commit changes
git add .
git commit -m "Add new feature for v1.0.1"
git tag v1.0.1

# 3. Build version mới
./build.sh 1.0.1

# 4. Upload và deploy
```

### Rollback version

```bash
# Checkout version cũ
git checkout v1.0.0

# Build lại
./build.sh 1.0.0

# Deploy version cũ
```

## Database Schema

### message_queue Table

Lưu trữ messages cần forward:

```sql
CREATE TABLE message_queue (
    message_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    priority INTEGER DEFAULT 3,
    attempts INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 3,
    scheduled_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_attempt_at DATETIME,
    last_error TEXT,
    device_id TEXT
);

CREATE INDEX idx_status_priority 
ON message_queue(status, priority DESC, scheduled_at);

CREATE INDEX idx_device_id 
ON message_queue(device_id, created_at);

CREATE INDEX idx_topic_created 
ON message_queue(topic, created_at);
```

**Status values:**
- `pending` - Chờ xử lý
- `processing` - Đang xử lý
- `completed` - Đã xử lý thành công
- `failed` - Đã thất bại sau max retries

**Priority:**
- `1` - High (cao nhất)
- `2` - Medium
- `3` - Low (mặc định)

### camera_state_tracking Table

Tự động tạo để track camera states và prevent duplicates:

```sql
CREATE TABLE camera_state_tracking (
    camera_id TEXT PRIMARY KEY,
    last_status TEXT,
    last_online_status TEXT,
    last_state_check_at DATETIME,
    last_incident_created_at DATETIME,
    incident_count INTEGER DEFAULT 0
);
```

## Retry Logic

| Attempt | Wait Time | Action |
|---------|-----------|--------|
| 1 | 0s | Immediate |
| 2 | 10s | First retry |
| 3 | 10s | Second retry |
| 4 | 10s | Third retry |
| 5 | 10s | Fourth retry |
| 6+ | - | Mark as failed |

## Monitoring

### Check Component Status

```bash
sudo /greengrass/v2/bin/greengrass-cli component list | grep IncidentMessageForwarder
```

### View Logs

```bash
sudo tail -f /greengrass/v2/logs/com.vsf.IncidentMessageForwarder.log
```

### Check Message Queue Status

```bash
sqlite3 /greengrass/v2/work/com.vsf.device-sync/device_sync.db \
  "SELECT status, COUNT(*) FROM message_queue GROUP BY status;"
```

### Statistics

Component logs statistics mỗi 10 iterations (100s):

```json
{
  "site_id": "site-001",
  "iterations": 100,
  "messages_processed": 45,
  "messages_succeeded": 43,
  "messages_failed": 2,
  "queue_pending": 5,
  "queue_processing": 0,
  "queue_completed": 43,
  "queue_failed": 2,
  "max_retries": 5,
  "poll_interval": 10,
  "ipc_connected": true
}
```

## Troubleshooting

### Component không start

1. Check logs: `/greengrass/v2/logs/com.vsf.IncidentMessageForwarder.log`
2. Verify .env configuration
3. Check database path có write permission

### No Messages Being Processed

**Check if forwarder is running:**
```bash
sudo /greengrass/v2/bin/greengrass-cli component list | grep IncidentMessageForwarder
```

**Check if messages exist:**
```bash
sqlite3 /greengrass/v2/work/com.vsf.device-sync/device_sync.db \
  "SELECT COUNT(*) FROM message_queue WHERE status='pending';"
```

### IPC Connection Failed

**Error:** `Failed to connect to Greengrass IPC`

**Solution:**
- Ensure component is running as Greengrass component (not standalone)
- Check Greengrass Nucleus is running: `sudo systemctl status greengrass`
- Verify IPC socket exists: `ls -la /greengrass/v2/ipc.socket`

### MQTT Publish Failed

**Check AWS IoT Core connectivity:**
```bash
aws iot describe-endpoint --endpoint-type iot:Data-ATS
```

**Check Thing exists:**
```bash
aws iot describe-thing --thing-name GreengrassCore-site-001-hanoi
```

**Check policy permissions:**
- Policy must allow `iot:Publish` on topic `vsf/incidents/*`

### Database lỗi

1. Check DB_PATH có write permission
2. Verify SQLite database không bị corrupt
3. Check disk space
4. Verify message_queue table exists

## Development

### Thêm field mới vào message_queue

1. Sửa `_create_table_if_not_exists()` trong `message_queue_dao.py`
2. Update các methods để handle field mới
3. Test local trước khi deploy

### Thay đổi retry logic

1. Sửa `MAX_RETRIES` và `RETRY_DELAY` trong config
2. Update `mark_failed()` method trong `message_queue_dao.py` nếu cần
3. Test với various failure scenarios

### Thêm MQTT topic mới

1. Define topic trong `config.py` hoặc recipe
2. Update `publish_to_mqtt()` logic nếu cần
3. Update README documentation

## Related Components

- **com.aismc.ZabbixEventSubscriber** - Receives webhooks, enqueues messages
- **com.aismc.ZabbixHostRegistrySync** - Syncs device metadata
- **Edge Database DAO Layer** - Provides SQLite data access

## License

Internal use only - AISMC
