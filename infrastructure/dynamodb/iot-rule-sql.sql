-- IoT Core Rule SQL Statement for DynamoDB Routing
-- Extracts fields from NGSI-LD payload and routes to DynamoDB

SELECT 
  -- Extract site_id from topic: vsf/incidents/TMDM -> TMDM
  -- Note: AWS IoT SQL doesn't support split(), so we use replace()
  replace(topic(), 'vsf/incidents/', '') as site_id,
  
  -- Extract incident_id from payload.id: urn:ngsi-ld:Incident:INC-... -> INC-...
  replace(payload.id, 'urn:ngsi-ld:Incident:', '') as incident_id,
  
  -- Extract key fields from NGSI-LD payload
  payload.device_id.value as device_id,
  payload.device_name.value as device_name,
  payload.incident_type.value as incident_type,
  payload.severity.value as severity,
  payload.detected_at.value as detected_at,
  payload.camera_info.value as camera_info,
  
  -- Extract recovery_time_minutes if present (for resolved incidents)
  payload.recovery_time_minutes.value as recovery_time_minutes,
  payload.resolution_status.value as resolution_status,
  payload.resolved_at.value as resolved_at,
  
  -- Timestamp when message was received by IoT Core
  timestamp() as created_at

FROM 'vsf/incidents/+'
