# Device Sync Component

AWS IoT Greengrass V2 component để đồng bộ dữ liệu camera từ API bên thứ ba vào SQLite database với hỗ trợ MQTT pub/sub.

## Tính năng

- **OAuth Authentication**: Tự động quản lý access token với refresh khi hết hạn
- **API Pagination**: Fetch toàn bộ dữ liệu camera với pagination tự động
- **SQLite Database**: Lưu trữ dữ liệu camera local với tracking sync history
- **MQTT Pub/Sub**:
  - Publish sync status và camera updates
  - Subscribe để nhận commands từ cloud
- **Auto Sync**: Tự động sync theo interval cấu hình
- **Manual Trigger**: Hỗ trợ trigger sync thủ công qua MQTT command

## Cấu trúc thư mục

```
device_sync_component/
├── .env                    # Environment variables (gitignored)
├── .gitignore              # Git ignore rules
├── recipe.yaml             # Greengrass component recipe template
├── requirements.txt        # Python dependencies
├── build.sh                # Build script để tạo artifacts
├── test_local.sh           # Script để test local
├── src/                    # Source code
│   ├── __init__.py
│   ├── main.py             # Entry point
│   ├── config.py           # Configuration management
│   ├── api_client.py       # API client với OAuth
│   └── db_manager.py       # SQLite database manager
└── README.md

# Generated khi build (gitignored):
├── artifacts/              # Build artifacts
│   └── com.vsf.DeviceSyncComponent/
│       └── 1.0.0/
│           └── artifacts-1.0.0.zip
└── recipe-1.0.0.yaml       # Generated recipe
```

## Cấu hình

Tất cả cấu hình được lưu trong file `.env`:

```bash
# API Configuration
API_HOST=https://your-api-host.example.com
CLIENT_ID=your-client-id-here
CLIENT_SECRET=your-client-secret-here
PAGING_LIMIT=20

# Database Configuration
DB_PATH=/tmp/device_sync.db

# Sync Configuration (in seconds)
SYNC_INTERVAL=300
```

**Lưu ý**: Copy file `.env.example` thành `.env` và điền thông tin thực tế:

```bash
cp .env.example .env
# Sau đó edit .env với credentials thật của bạn
```

## MQTT Topics

### Published Topics

1. **vsf/device-sync/status** - Sync status updates
   ```json
   {
     "status": "SUCCESS|FAILED|STARTED|STOPPED",
     "timestamp": "2025-12-23T10:00:00Z",
     "total_cameras": 100,
     "new_cameras": 5,
     "updated_cameras": 10,
     "error": "error message if failed"
   }
   ```

2. **vsf/device-sync/cameras/update** - Camera update notifications
   ```json
   {
     "new_count": 5,
     "updated_count": 10,
     "total_count": 100,
     "timestamp": "2025-12-23T10:00:00Z"
   }
   ```

### Subscribed Topics

1. **vsf/device-sync/command** - Commands
   ```json
   {
     "command": "sync_now|get_status",
     "params": {}
   }
   ```

## Test Local

Trước khi deploy lên Greengrass, test component local:

```bash
# Đảm bảo đã cấu hình .env file
# Chạy test script
./test_local.sh
```

Hoặc test thủ công:

```bash
# Activate virtual environment
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Load .env
export $(cat .env | grep -v '^#' | xargs)

# Run
cd src && python3 main.py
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
aws s3 cp artifacts/com.vsf.DeviceSyncComponent/${VERSION}/artifacts-${VERSION}.zip \
  s3://YOUR_BUCKET/com.vsf.DeviceSyncComponent/${VERSION}/artifacts.zip
```

### 3. Cập nhật recipe

Sửa URI trong `recipe-${VERSION}.yaml`:

```yaml
Artifacts:
  - URI: s3://YOUR_BUCKET/com.vsf.DeviceSyncComponent/1.0.0/artifacts.zip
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

### Cameras Table

Lưu thông tin chi tiết về cameras:
- id, name, ip_address, mac_address
- status, online_status, type, model
- Location: area, block, floor, unit, floc
- Timestamps: created_at, updated_at, synced_at
- raw_data: JSON đầy đủ từ API

### Sync History Table

Track sync operations:
- sync_started_at, sync_completed_at
- total_cameras, new_cameras, updated_cameras
- status, error_message

## Troubleshooting

### Component không start

1. Check logs: `/greengrass/v2/logs/com.vsf.DeviceSyncComponent.log`
2. Verify .env configuration
3. Check network connectivity đến API host

### OAuth token lỗi

1. Verify CLIENT_ID và CLIENT_SECRET
2. Check API host connectivity
3. Review logs để xem token response

### Database lỗi

1. Check DB_PATH có write permission
2. Verify SQLite database không bị corrupt
3. Check disk space

## Development

### Thêm field mới vào database

1. Sửa `_create_tables()` trong `db_manager.py`
2. Sửa `save_cameras()` để map field mới
3. Test local trước khi deploy

### Thêm MQTT topic mới

1. Define topic constant trong `main.py`
2. Implement publish/subscribe logic
3. Update README documentation

## License

Internal use only - VSF
