-- ========================================
-- Manual Athena Table Creation for DynamoDB Exports
-- ========================================
-- This SQL creates tables manually instead of using Glue crawlers
-- Replace the bucket name if different: vsf-dynamodb-export-037776138283
-- ========================================

-- ========================================
-- Step 1: Create Database (if not exists)
-- ========================================
CREATE DATABASE IF NOT EXISTS vsf_dynamodb_s3;

-- ========================================
-- Step 2: Create Device Sync Table (Raw)
-- ========================================
CREATE EXTERNAL TABLE IF NOT EXISTS vsf_dynamodb_s3.device_sync_raw (
  Item string
)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
WITH SERDEPROPERTIES (
  'ignore.malformed.json' = 'true'
)
STORED AS TEXTFILE
LOCATION 's3://vsf-dynamodb-export-037776138283/device-sync/'
TBLPROPERTIES (
  'compressionType' = 'gzip',
  'projection.enabled' = 'true',
  'projection.export_date.type' = 'date',
  'projection.export_date.format' = 'yyyyMMdd',
  'projection.export_date.range' = '20260101,20300101',
  'projection.export_date.interval' = '1',
  'projection.export_date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://vsf-dynamodb-export-037776138283/device-sync/export-${export_date}/AWSDynamoDB/*/data/'
);

-- ========================================
-- Step 3: Create View to Flatten DynamoDB JSON
-- ========================================
-- Extract values from DynamoDB JSON format using JSON functions
CREATE OR REPLACE VIEW vsf_dynamodb_s3.device_sync AS
SELECT
  json_extract_scalar(Item, '$.site_id.s') as site_id,
  json_extract_scalar(Item, '$.message_id.s') as message_id,
  json_extract_scalar(Item, '$.message_type.s') as message_type,
  json_extract_scalar(Item, '$.topic.s') as topic,
  json_extract_scalar(Item, '$.status.s') as status,
  -- Convert ISO timestamp string to readable datetime
  CAST(from_iso8601_timestamp(json_extract_scalar(Item, '$.msg_timestamp.s')) AS timestamp) as msg_timestamp,
  CAST(json_extract_scalar(Item, '$.total_cameras.n') AS bigint) as total_cameras,
  CAST(json_extract_scalar(Item, '$.new_cameras.n') AS bigint) as new_cameras,
  CAST(json_extract_scalar(Item, '$.updated_cameras.n') AS bigint) as updated_cameras,
  CAST(json_extract_scalar(Item, '$.new_count.n') AS bigint) as new_count,
  CAST(json_extract_scalar(Item, '$.updated_count.n') AS bigint) as updated_count,
  CAST(json_extract_scalar(Item, '$.total_count.n') AS bigint) as total_count,
  CAST(json_extract_scalar(Item, '$.current_page.n') AS bigint) as current_page,
  CAST(json_extract_scalar(Item, '$.total_pages.n') AS bigint) as total_pages,
  CAST(json_extract_scalar(Item, '$.cameras_fetched.n') AS bigint) as cameras_fetched,
  json_extract_scalar(Item, '$.error.s') as error,
  -- Convert Unix timestamp (milliseconds) to readable datetime
  from_unixtime(CAST(json_extract_scalar(Item, '$.created_at.n') AS bigint) / 1000) as created_at
FROM vsf_dynamodb_s3.device_sync_raw;

-- ========================================
-- Step 4: Create Incidents Table (Raw)
-- ========================================
CREATE EXTERNAL TABLE IF NOT EXISTS vsf_dynamodb_s3.incidents_raw (
  Item string
)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
WITH SERDEPROPERTIES (
  'ignore.malformed.json' = 'true'
)
STORED AS TEXTFILE
LOCATION 's3://vsf-dynamodb-export-037776138283/incidents/'
TBLPROPERTIES (
  'compressionType' = 'gzip',
  'projection.enabled' = 'true',
  'projection.export_date.type' = 'date',
  'projection.export_date.format' = 'yyyyMMdd',
  'projection.export_date.range' = '20260101,20300101',
  'projection.export_date.interval' = '1',
  'projection.export_date.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://vsf-dynamodb-export-037776138283/incidents/export-${export_date}/AWSDynamoDB/*/data/'
);

-- ========================================
-- Step 5: Create View to Flatten Incidents
-- ========================================
CREATE OR REPLACE VIEW vsf_dynamodb_s3.incidents AS
SELECT
  json_extract_scalar(Item, '$.site_id.s') as site_id,
  json_extract_scalar(Item, '$.incident_id.s') as incident_id,
  json_extract_scalar(Item, '$.device_id.s') as device_id,
  json_extract_scalar(Item, '$.device_name.s') as device_name,
  json_extract_scalar(Item, '$.incident_type.s') as incident_type,
  json_extract_scalar(Item, '$.severity.s') as severity,
  -- Convert ISO timestamp string to readable datetime
  CAST(from_iso8601_timestamp(json_extract_scalar(Item, '$.detected_at.s')) AS timestamp) as detected_at,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.ip_address.s') as camera_ip_address,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.area_name.s') as camera_area_name,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.area_id.s') as camera_area_id,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.floc_name.s') as camera_floc_name,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.floc_code.s') as camera_floc_code,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.status.s') as camera_status,
  json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.online_status.s') as camera_online_status,
  -- Convert ISO timestamp string to readable datetime
  CAST(from_iso8601_timestamp(json_extract_scalar(json_extract(Item, '$.camera_info.m'), '$.last_synced.s')) AS timestamp) as camera_last_synced,
  -- Recovery time in minutes (for resolved incidents) - may be NULL for older incidents
  CAST(json_extract_scalar(Item, '$.recovery_time_minutes.n') AS double) as recovery_time_minutes,
  -- Resolution status - may be NULL for older incidents (defaults to NULL)
  json_extract_scalar(Item, '$.resolution_status.s') as resolution_status,
  -- Convert ISO timestamp string to readable datetime - may be NULL for older incidents
  CAST(from_iso8601_timestamp(json_extract_scalar(Item, '$.resolved_at.s')) AS timestamp) as resolved_at,
  -- Convert Unix timestamp (milliseconds) to readable datetime
  from_unixtime(CAST(json_extract_scalar(Item, '$.created_at.n') AS bigint) / 1000) as created_at
FROM vsf_dynamodb_s3.incidents_raw;

-- ========================================
-- Query Examples
-- ========================================

-- Query device sync messages
-- SELECT * FROM vsf_dynamodb_s3.device_sync 
-- WHERE site_id = 'TMDM'
-- ORDER BY created_at DESC 
-- LIMIT 10;

-- Query incidents
-- SELECT * FROM vsf_dynamodb_s3.incidents 
-- WHERE site_id = 'TMDM'
-- ORDER BY created_at DESC 
-- LIMIT 10;

-- Get sync statistics by site
-- SELECT 
--   site_id,
--   COUNT(*) as total_messages,
--   SUM(total_cameras) as total_cameras,
--   MAX(msg_timestamp) as last_sync
-- FROM vsf_dynamodb_s3.device_sync
-- GROUP BY site_id;
