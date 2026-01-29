"""Monitor cameras table and generate incident messages."""
import sqlite3
import json
import logging
import traceback
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
import os
from config import config
from camera_state_tracker import get_state_tracker

logger = logging.getLogger(__name__)


class CameraMonitor:
    """Monitor cameras table and detect incidents."""
    
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.DB_PATH
        self.conn: Optional[sqlite3.Connection] = None
        self.state_tracker = get_state_tracker()
        self.min_offline_minutes = int(os.getenv('MIN_OFFLINE_MINUTES', '5'))
        self._init_database()
    
    def _init_database(self):
        """Initialize database connection."""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            logger.info(f"Database initialized at {self.db_path}")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize database: {e}")
            raise
    
    def get_offline_cameras(self) -> List[Dict[str, Any]]:
        """
        Get cameras that are offline.
        
        Returns:
            List of camera dictionaries with status='OFFLINE' or online_status='OFFLINE'
        """
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT * FROM cameras
            WHERE online_status = 'OFFLINE' 
               OR status = 'OFFLINE'
               OR online_status = 'offline'
               OR status = 'offline'
        ''')
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    
    def get_camera_by_id(self, camera_id: str) -> Optional[Dict[str, Any]]:
        """Get camera by ID."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM cameras WHERE id = ?', (camera_id,))
        row = cursor.fetchone()
        return dict(row) if row else None
    
    def create_incident_payload(self, camera: Dict[str, Any], incident_type: str = "camera_offline", 
                                recovery_time_minutes: Optional[float] = None) -> Dict[str, Any]:
        """
        Create NGSI-LD formatted incident payload from camera data.
        
        Args:
            camera: Camera dictionary from database
            incident_type: Type of incident (camera_offline, camera_error, etc.)
            recovery_time_minutes: Recovery time in minutes (if incident was resolved)
            
        Returns:
            NGSI-LD formatted incident payload
        """
        camera_id = camera.get('id', '')
        camera_name = camera.get('name', 'Unknown')
        
        # Determine severity based on camera status
        severity = "high"
        if camera.get('online_status') == 'OFFLINE' or camera.get('status') == 'OFFLINE':
            severity = "high"
        elif camera.get('restricted_area_status') == 'ENABLE':
            severity = "critical"  # Restricted area cameras are critical
        
        # Create incident ID
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        incident_id = f"INC-{timestamp}-{camera_id[:8]}"
        
        payload = {
            "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
            "id": f"urn:ngsi-ld:Incident:{incident_id}",
            "type": "Incident",
            "device_id": {
                "type": "Property",
                "value": camera_id
            },
            "device_name": {
                "type": "Property",
                "value": camera_name
            },
            "incident_type": {
                "type": "Property",
                "value": incident_type
            },
            "severity": {
                "type": "Property",
                "value": severity
            },
            "detected_at": {
                "type": "Property",
                "value": datetime.now(timezone.utc).isoformat(),
                "observedAt": datetime.now(timezone.utc).isoformat()
            },
            "camera_info": {
                "type": "Property",
                "value": {
                    "ip_address": camera.get('ip_address'),
                    "area_name": camera.get('area_name'),
                    "area_id": camera.get('area_id'),
                    "floc_name": camera.get('floc_name'),
                    "floc_code": camera.get('floc_code'),
                    "status": camera.get('status'),
                    "online_status": camera.get('online_status'),
                    "last_synced": camera.get('synced_at')
                }
            },
            # Always include resolution_status: "active" for new incidents, "resolved" for resolved incidents
            "resolution_status": {
                "type": "Property",
                "value": "resolved" if recovery_time_minutes is not None else "active"
            }
        }
        
        # Add recovery_time_minutes and resolved_at only for resolved incidents
        if recovery_time_minutes is not None:
            payload["recovery_time_minutes"] = {
                "type": "Property",
                "value": recovery_time_minutes
            }
            payload["resolved_at"] = {
                "type": "Property",
                "value": datetime.now(timezone.utc).isoformat()
            }
        # For new incidents: recovery_time_minutes and resolved_at are omitted (will be NULL in DynamoDB/Athena)
        
        return payload
    
    def insert_incident_to_queue(self, incident_payload: Dict[str, Any], priority: int = 1, topic: Optional[str] = None) -> bool:
        """
        Insert single incident into message_queue table.
        For batch operations, use insert_incidents_batch() instead.
        
        Args:
            incident_payload: NGSI-LD formatted incident payload
            priority: Message priority (1=high, 2=medium, 3=low)
            topic: MQTT topic (optional, will use default)
            
        Returns:
            True if successful, False otherwise
        """
        incidents = [{
            'payload': incident_payload,
            'priority': priority,
            'topic': topic
        }]
        return self.insert_incidents_batch(incidents) == 1
    
    def insert_incidents_batch(self, incidents: List[Dict[str, Any]]) -> int:
        """
        Batch insert multiple incidents into message_queue table with deduplication.
        
        Args:
            incidents: List of incident dictionaries with keys:
                - payload: NGSI-LD formatted incident payload
                - priority: Message priority (1=high, 2=medium, 3=low)
                - topic: MQTT topic (optional)
                - camera_id: Camera ID for deduplication (optional)
        
        Returns:
            Number of incidents successfully inserted
        """
        try:
            # Ensure message_queue table exists
            self._ensure_message_queue_table()
            
            if not incidents:
                return 0
            
            cursor = self.conn.cursor()
            now = datetime.now(timezone.utc)
            timestamp_str = now.strftime('%Y%m%d%H%M%S')
            site_id = config.get_site_id()
            default_topic = f"{config.MQTT_TOPIC_PREFIX}/{site_id}"
            
            duplicate_count = 0
            
            # Prepare batch data (with duplicate filtering)
            batch_data = []
            batch_counter = 0
            for incident in incidents:
                payload = incident['payload']
                priority = incident.get('priority', 1)
                topic = incident.get('topic') or default_topic
                
                # Extract device_id for deduplication
                device_id = None
                try:
                    device_id_prop = payload.get('device_id', {})
                    if isinstance(device_id_prop, dict):
                        device_id = device_id_prop.get('value')
                    elif isinstance(device_id_prop, str):
                        device_id = device_id_prop
                except Exception:
                    pass
                
                # Generate unique message_id (ensure uniqueness with microseconds and counter)
                incident_id = payload.get('id', '').split(':')[-1]
                # Use microseconds + batch counter for uniqueness in batch
                unique_suffix = f"{now.microsecond:06d}-{batch_counter:04d}"
                message_id = f"MSG-{timestamp_str}-{incident_id[:8]}-{unique_suffix}"
                batch_counter += 1
                
                # Check for duplicates (same device_id and similar timestamp within window)
                if device_id and self._is_duplicate_message(cursor, device_id, topic):
                    duplicate_count += 1
                    logger.debug(f"Skipped duplicate incident for device: {device_id}")
                    continue
                
                batch_data.append((
                    message_id,
                    topic,
                    json.dumps(payload),
                    'pending',
                    priority,
                    5,  # max_attempts
                    now.isoformat(),
                    device_id  # Store device_id for deduplication
                ))
            
            # Batch insert using executemany
            if batch_data:
                # Add device_id column if it doesn't exist (for deduplication)
                try:
                    cursor.execute('ALTER TABLE message_queue ADD COLUMN device_id TEXT')
                    cursor.execute('CREATE INDEX IF NOT EXISTS idx_device_id ON message_queue(device_id, created_at)')
                    self.conn.commit()
                except sqlite3.OperationalError:
                    # Column already exists or index already exists
                    pass
                
                # Batch insert using executemany (duplicates already filtered before adding to batch_data)
                # Use INSERT OR IGNORE as final safety check (handles race conditions)
                cursor.executemany('''
                    INSERT OR IGNORE INTO message_queue (
                        message_id, topic, payload, status, priority,
                        max_attempts, created_at, device_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', batch_data)
                
                inserted_count = cursor.rowcount
                self.conn.commit()
                
                if inserted_count > 0:
                    logger.debug(f"Batch inserted {inserted_count} incident(s) into message_queue")
                
                if duplicate_count > 0:
                    logger.debug(f"Skipped {duplicate_count} duplicate incident(s)")
            
            return inserted_count
            
        except sqlite3.Error as e:
            logger.error(f"Failed to batch insert incidents: {e}")
            logger.error(traceback.format_exc())
            self.conn.rollback()
            return 0
    
    def _is_duplicate_message(self, cursor: sqlite3.Cursor, device_id: str, topic: str, 
                              time_window_minutes: int = 60) -> bool:
        """
        Check if a message for this device already exists within time window.
        
        Args:
            cursor: Database cursor
            device_id: Device/Camera ID
            topic: MQTT topic
            time_window_minutes: Time window to check for duplicates (default: 60 minutes)
            
        Returns:
            True if duplicate found, False otherwise
        """
        if not device_id:
            return False
        
        try:
            # Check if device_id column exists
            cursor.execute('''
                SELECT COUNT(*) FROM message_queue
                WHERE device_id = ?
                  AND topic = ?
                  AND status IN ('pending', 'processing')
                  AND created_at > datetime('now', '-' || ? || ' minutes')
            ''', (device_id, topic, time_window_minutes))
            
            count = cursor.fetchone()[0]
            return count > 0
        except sqlite3.OperationalError:
            # device_id column doesn't exist yet, not a duplicate
            return False
    
    def _ensure_message_queue_table(self):
        """Ensure message_queue table exists."""
        # Use MessageQueueDAO to ensure table exists with all indexes
        from message_queue_dao import get_message_queue_dao
        dao = get_message_queue_dao()
        # Table creation is handled by DAO initialization
    
    def check_and_create_incidents(self) -> int:
        """
        Check cameras table for offline cameras and create incidents.
        Creates one incident per camera per offline period (after 5 min threshold).
        Uses batch processing for better performance.
        
        Returns:
            Number of incidents created
        """
        offline_cameras = self.get_offline_cameras()
        incidents_to_create = []
        skipped_reasons = {}
        cameras_to_update_state = []
        
        # Collect eligible incidents
        for camera in offline_cameras:
            camera_id = camera.get('id')
            status = camera.get('status', '')
            online_status = camera.get('online_status', '')
            
            # Check if incident should be created (one per offline period, after 5 min threshold)
            should_create, reason = self.state_tracker.is_incident_eligible(
                camera_id,
                status,
                online_status,
                min_offline_minutes=self.min_offline_minutes
            )
            
            if not should_create:
                # Track state even if not creating incident
                cameras_to_update_state.append((camera_id, status, online_status, False, camera))
                skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
                logger.debug(f"Skipped incident for camera {camera_id}: {reason}")
                continue
            
            # Prepare incident for batch insertion
            incident_payload = self.create_incident_payload(camera, "camera_offline")
            
            # Determine priority
            priority = 1  # High priority for offline cameras
            if camera.get('restricted_area_status') == 'ENABLE':
                priority = 1  # Critical for restricted areas
            
            incidents_to_create.append({
                'payload': incident_payload,
                'priority': priority,
                'camera_id': camera_id,
                'camera_name': camera.get('name', 'Unknown'),
                'status': status,
                'online_status': online_status,
                'reason': reason
            })
            cameras_to_update_state.append((camera_id, status, online_status, True, camera))
        
        # Batch insert incidents
        incidents_created = 0
        if incidents_to_create:
            incidents_created = self.insert_incidents_batch(incidents_to_create)
            
            # Log created incidents
            for incident in incidents_to_create:
                logger.info(f"Created incident for offline camera: {incident['camera_id']} ({incident['camera_name']}) - {incident['reason']}")
        
        # Batch update states and track resolutions
        resolutions_detected = []
        for state_update in cameras_to_update_state:
            camera_id, status, online_status, incident_created_flag, camera = state_update
            
            # Get previous state to detect resolution
            last_state = self.state_tracker.get_last_state(camera_id)
            was_offline = False
            if last_state:
                was_offline = not self.state_tracker._is_online(
                    last_state.get('last_status') or '',
                    last_state.get('last_online_status') or ''
                )
            
            # Update state
            self.state_tracker.update_state(camera_id, status, online_status, incident_created=incident_created_flag)
            
            # Check if incident was resolved (offline → online transition with existing incident)
            is_online = status not in ('OFFLINE', 'offline') and online_status not in ('OFFLINE', 'offline')
            if was_offline and is_online and last_state and last_state.get('last_incident_created_at'):
                # Camera came back online and had an incident - calculate resolution time
                resolution_time = self.state_tracker.get_resolution_time(camera_id)
                if resolution_time is not None:
                    resolutions_detected.append({
                        'camera_id': camera_id,
                        'resolution_time_minutes': resolution_time,
                        'camera': camera  # Pass camera data for resolution payload
                    })
                    logger.info(f"Incident resolved for camera {camera_id}: {resolution_time:.1f} minutes")
        
        # Log summary
        if skipped_reasons:
            summary = ", ".join([f"{reason}: {count}" for reason, count in skipped_reasons.items()])
            logger.debug(f"Skipped incidents summary: {summary}")
        
        if incidents_created > 0:
            logger.info(f"Created {incidents_created} incident(s) from {len(offline_cameras)} offline cameras (batch processed)")
        
        if resolutions_detected:
            avg_resolution = sum(r['resolution_time_minutes'] for r in resolutions_detected) / len(resolutions_detected)
            logger.info(f"Resolved {len(resolutions_detected)} incident(s), average resolution time: {avg_resolution:.1f} minutes")
            
            # Publish resolution updates with recovery_time_minutes
            for resolution in resolutions_detected:
                camera = resolution.get('camera')
                if camera:
                    # Create resolution payload with recovery_time_minutes
                    # create_incident_payload will automatically set resolution_status="resolved" 
                    # and include resolved_at when recovery_time_minutes is provided
                    resolution_payload = self.create_incident_payload(
                        camera, 
                        "camera_offline", 
                        recovery_time_minutes=resolution['resolution_time_minutes']
                    )
                    
                    # Insert resolution update into queue
                    self.insert_incident_to_queue(resolution_payload, priority=1)
        
        return incidents_created
    
    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
            logger.info("Database connection closed")
        
        # State tracker uses singleton, don't close here
