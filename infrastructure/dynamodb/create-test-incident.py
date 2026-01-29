#!/usr/bin/env python3
"""
Create a test incident by inserting directly into the message_queue table.
This uses the same code path as real incidents, so it will be processed correctly
by the @incident-forwarder component using Greengrass IPC.

Usage:
    python create-test-incident.py [SITE_ID] [TYPE]
    
    SITE_ID: Site identifier (default: VHGP)
    TYPE: "new" for active incident, "resolved" for resolved incident (default: new)
    
Examples:
    # Create a new active incident
    python create-test-incident.py VHGP new
    
    # Create a resolved incident with recovery time
    python create-test-incident.py VHGP resolved
"""

import json
import sys
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

def get_db_path():
    """Get the database path (same as component uses)."""
    # Try Greengrass work directory first
    gg_db_path = "/greengrass/v2/work/com.vsf.device-sync/device_sync.db"
    if Path(gg_db_path).exists():
        return gg_db_path
    
    # Fallback to default
    return "/tmp/device_sync.db"

def create_incident_payload(incident_type: str = "new", recovery_minutes: float = None):
    """Create NGSI-LD formatted incident payload (same format as component)."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    incident_id = f"INC-{timestamp}-TEST1234"
    detected_at = datetime.now(timezone.utc).isoformat()
    
    payload = {
        "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
        "id": f"urn:ngsi-ld:Incident:{incident_id}",
        "type": "Incident",
        "device_id": {
            "type": "Property",
            "value": "CAM-TEST-001"
        },
        "device_name": {
            "type": "Property",
            "value": "Test Camera 001"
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
            "value": detected_at,
            "observedAt": detected_at
        },
        "camera_info": {
            "type": "Property",
            "value": {
                "ip_address": "192.168.1.100",
                "area_name": "Test Area",
                "area_id": "AREA-001",
                "floc_name": "Test FLOC",
                "floc_code": "FLOC-001",
                "status": "OFFLINE" if incident_type == "new" else "ONLINE",
                "online_status": "OFFLINE" if incident_type == "new" else "ONLINE",
                "last_synced": detected_at
            }
        },
        # Always include resolution_status (same as component code)
        "resolution_status": {
            "type": "Property",
            "value": "resolved" if recovery_minutes is not None else "active"
        }
    }
    
    # Add recovery fields for resolved incidents
    if recovery_minutes is not None:
        payload["recovery_time_minutes"] = {
            "type": "Property",
            "value": recovery_minutes
        }
        payload["resolved_at"] = {
            "type": "Property",
            "value": datetime.now(timezone.utc).isoformat()
        }
    
    return payload, incident_id

def insert_into_message_queue(site_id: str, incident_type: str = "new"):
    """Insert test incident into message_queue table."""
    recovery_minutes = 45.5 if incident_type == "resolved" else None
    payload, incident_id = create_incident_payload(incident_type, recovery_minutes)
    
    db_path = get_db_path()
    topic = f"vsf/incidents/{site_id}"
    
    print(f"Creating test incident: {incident_id}")
    print(f"Type: {'Resolved' if recovery_minutes else 'Active'} incident")
    print(f"Database: {db_path}")
    print(f"Topic: {topic}")
    print(f"\nPayload preview:")
    print(json.dumps({
        "id": payload["id"],
        "device_id": payload["device_id"]["value"],
        "resolution_status": payload["resolution_status"]["value"],
        "recovery_time_minutes": payload.get("recovery_time_minutes", {}).get("value")
    }, indent=2))
    print()
    
    try:
        # Connect to database
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Ensure message_queue table exists
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS message_queue (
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
            )
        ''')
        
        # Generate message ID
        now = datetime.now(timezone.utc)
        timestamp_str = now.strftime('%Y%m%d%H%M%S')
        message_id = f"MSG-{timestamp_str}-{incident_id[:8]}-0000"
        
        # Extract device_id for deduplication
        device_id = payload["device_id"]["value"]
        
        # Insert into message_queue
        cursor.execute('''
            INSERT INTO message_queue (
                message_id, topic, payload, status, priority,
                max_attempts, created_at, device_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            message_id,
            topic,
            json.dumps(payload),
            'pending',
            1,  # High priority
            5,  # max_attempts
            now.isoformat(),
            device_id
        ))
        
        conn.commit()
        conn.close()
        
        print("✅ Successfully inserted test incident into message_queue!")
        print(f"   Message ID: {message_id}")
        print(f"   Incident ID: {incident_id}")
        print(f"\nThe @incident-forwarder component will pick up this message")
        print(f"and publish it using the same method as real incidents.")
        print(f"\nCheck component logs to see it being processed:")
        print(f"  sudo tail -f /greengrass/v2/logs/com.vsf.IncidentMessageForwarder.log")
        print(f"\nThen verify in DynamoDB:")
        print(f"  aws dynamodb scan --table-name vsf-incidents --max-items 5 | jq '.Items[] | {{incident_id: .incident_id.S, resolution_status: .resolution_status.S}}'")
        
        return True
        
    except sqlite3.Error as e:
        print(f"❌ Database error: {e}")
        return False
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    site_id = sys.argv[1] if len(sys.argv) > 1 else "VHGP"
    incident_type = sys.argv[2] if len(sys.argv) > 2 else "new"
    
    if incident_type not in ["new", "resolved"]:
        print(f"Error: TYPE must be 'new' or 'resolved', got '{incident_type}'")
        sys.exit(1)
    
    success = insert_into_message_queue(site_id, incident_type)
    sys.exit(0 if success else 1)
