# Anomaly Detection Component

AWS IoT Greengrass V2 component that detects unusual patterns in camera behavior and predicts failures before they occur.

## Features

- **Anomaly Detection**: Detects unusual offline patterns, gradual degradation, and unusual time patterns
- **Statistical Analysis**: Uses Z-score analysis to identify cameras outside normal behavior
- **Failure Prediction**: Predicts camera failures 7-30 days in advance
- **Geographic Clustering**: Detects network outages affecting multiple cameras
- **MQTT Publishing**: Publishes anomalies to AWS IoT Core for visualization and alerting

## Architecture

```
Anomaly Detection Component
    ↓ (reads from)
SQLite Database (shared with Device Sync & Incident Forwarder)
    ↓ (analyzes)
Camera State Tracking Data
    ↓ (publishes)
MQTT: vsf/aiops/{site_id}/anomalies
    ↓ (routes via)
AWS IoT Core → S3/TimeStream → QuickSight Dashboard
```

## Anomaly Types Detected

### 1. Unusual Offline Pattern
- **Detection**: Camera offline frequency significantly higher than normal
- **Method**: Z-score analysis (default threshold: 3.0 standard deviations)
- **Example**: Camera normally offline 0.5 times/week, now 3 times/week

### 2. Gradual Degradation
- **Detection**: Camera uptime declining over time
- **Method**: Trend analysis over last 3 months
- **Example**: Uptime: 99.5% → 98% → 96% → 94%

### 3. Unusual Time Pattern
- **Detection**: Camera offline during business hours (unusual times)
- **Method**: Time-based pattern analysis
- **Example**: Camera offline at 3 PM (normally only offline 2-4 AM)

### 4. Geographic Cluster
- **Detection**: Multiple cameras in same area offline simultaneously
- **Method**: Geographic grouping and rate comparison
- **Example**: 25 cameras in Building A offline (10x normal rate)

## Configuration

All configuration via `recipe.yaml` or environment variables:

```bash
# Detection Configuration
CHECK_INTERVAL=300              # Check every 5 minutes (seconds)
ANALYSIS_WINDOW_DAYS=30         # Analyze last 30 days of data
Z_SCORE_THRESHOLD=3.0           # Standard deviations from mean
MIN_ANOMALY_CONFIDENCE=0.6      # Minimum confidence to report (0.0-1.0)
PREDICTION_WINDOW_DAYS=7        # Predict failures in next 7 days

# Database Configuration
DB_PATH=/greengrass/v2/work/com.vsf.device-sync/device_sync.db

# MQTT Configuration
MQTT_TOPIC_PREFIX=vsf/aiops

# Logging
LOG_LEVEL=INFO
STATS_INTERVAL=10               # Log stats every N iterations
```

## MQTT Topics

### Published Topics

**vsf/aiops/{site_id}/anomalies** - Detected anomalies

```json
{
  "anomaly_id": "ANOM-20260122-103000-CAM192168",
  "timestamp": "2026-01-22T10:30:00Z",
  "site_id": "TMDM",
  "camera_id": "CAM-192-168-1-100",
  "camera_name": "Building A - Entrance",
  "anomaly_type": "unusual_offline_pattern",
  "severity": "medium",
  "failure_probability": 0.75,
  "confidence": 0.85,
  "description": "Camera offline 3 times this week (normal: 0.5 times/week)",
  "details": {
    "normal_offline_frequency": 0.5,
    "current_offline_frequency": 3.0,
    "increase_percentage": 500,
    "z_score": 4.2
  },
  "recommended_action": "inspect_network_connection",
  "area_name": "Building A",
  "block_name": "Block 1",
  "floor_name": "Floor 3",
  "restricted_area_status": "ENABLE"
}
```

## Database Schema

Uses shared SQLite database with Device Sync and Incident Forwarder components:

**Required Tables**:
- `cameras` - Camera metadata and current status
- `camera_state_tracking` - Historical state and incident tracking
- `sync_history` - Sync operation history (optional, for API health analysis)

## Installation

### 1. Build Component

```bash
cd anomaly-detector
./build.sh 1.0.0
```

### 2. Upload to S3

```bash
aws s3 cp artifacts/com.vsf.AnomalyDetector/1.0.0/artifacts.zip \
  s3://greengrass-component-dev/com.vsf.AnomalyDetector/1.0.0/artifacts.zip
```

### 3. Create Component Version

```bash
aws greengrassv2 create-component-version \
  --inline-recipe fileb://recipe-1.0.0.yaml
```

### 4. Deploy to Greengrass

Deploy via AWS Console or CLI to your Greengrass Core device.

## Local Testing

Test without Greengrass:

```bash
# Set environment variables
export DB_PATH=/tmp/device_sync.db
export CHECK_INTERVAL=60
export LOG_LEVEL=DEBUG

# Run
cd src
python3 anomaly_detector.py
```

## Integration with QuickSight

See `QUICKSIGHT_DASHBOARD_DESIGN.md` for dashboard setup:

1. **IoT Rule**: Route anomalies from MQTT to S3/TimeStream
2. **Athena Table**: Create table for querying anomalies
3. **QuickSight**: Connect to Athena and create dashboards

## Dependencies

- **awsiotsdk==1.21.5** - AWS IoT SDK for Greengrass IPC
- **python-dotenv==1.0.0** - Environment variable management

## Performance

- **Check Interval**: Default 5 minutes (configurable)
- **Analysis Window**: Last 30 days (configurable)
- **Resource Usage**: Lightweight, runs on edge devices
- **Database**: Reads from shared SQLite database (WAL mode for concurrency)

## Troubleshooting

### Component Not Starting

1. Check logs: `/greengrass/v2/logs/com.vsf.AnomalyDetector.log`
2. Verify database path exists and is accessible
3. Check virtual environment was created successfully

### No Anomalies Detected

1. Verify `camera_state_tracking` table has data
2. Check `MIN_ANOMALY_CONFIDENCE` threshold (may be too high)
3. Ensure cameras have enough historical data (minimum 2 incidents)

### MQTT Publish Failures

1. Check Greengrass IPC connection
2. Verify MQTT topic permissions in recipe.yaml
3. Check AWS IoT Core connectivity

## Development

### Adding New Anomaly Types

1. Add detection method to `anomaly_analyzer.py`
2. Call method from `anomaly_detector.py` `detect_anomalies()`
3. Update documentation

### Adjusting Detection Sensitivity

- **Lower Z_SCORE_THRESHOLD** (e.g., 2.0): More sensitive, more anomalies
- **Higher Z_SCORE_THRESHOLD** (e.g., 4.0): Less sensitive, fewer anomalies
- **Lower MIN_ANOMALY_CONFIDENCE** (e.g., 0.5): Report lower-confidence anomalies
- **Higher MIN_ANOMALY_CONFIDENCE** (e.g., 0.8): Only high-confidence anomalies

## License

Internal use only - VSF
