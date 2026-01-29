"""DAO for incident-related operations."""
import json
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class IncidentDAO:
    """Data Access Object for incident operations."""
    
    def extract_device_id_from_payload(self, payload: Dict[str, Any]) -> Optional[str]:
        """
        Extract device_id from NGSI-LD formatted payload.
        
        Args:
            payload: NGSI-LD formatted incident payload
            
        Returns:
            Device ID or None if not found
        """
        try:
            # Try NGSI-LD format
            if 'device_id' in payload:
                device_id_prop = payload['device_id']
                if isinstance(device_id_prop, dict) and 'value' in device_id_prop:
                    return device_id_prop['value']
                elif isinstance(device_id_prop, str):
                    return device_id_prop
            
            # Try alternative formats
            if 'deviceId' in payload:
                return payload['deviceId']
            if 'device' in payload:
                device = payload['device']
                if isinstance(device, dict) and 'id' in device:
                    return device['id']
                elif isinstance(device, str):
                    return device
            
            return None
        except Exception as e:
            logger.warning(f"Failed to extract device_id from payload: {e}")
            return None
    
    def extract_incident_info(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract incident information from payload.
        
        Args:
            payload: Incident payload
            
        Returns:
            Dictionary with incident_id, incident_type, severity, detected_at
        """
        info = {}
        
        try:
            # Extract incident ID
            if 'id' in payload:
                info['incident_id'] = payload['id'].split(':')[-1] if ':' in str(payload['id']) else payload['id']
            elif 'incident_id' in payload:
                info['incident_id'] = payload['incident_id']
            
            # Extract incident type
            if 'incident_type' in payload:
                incident_type = payload['incident_type']
                if isinstance(incident_type, dict) and 'value' in incident_type:
                    info['incident_type'] = incident_type['value']
                else:
                    info['incident_type'] = incident_type
            elif 'type' in payload:
                info['incident_type'] = payload['type']
            
            # Extract severity
            if 'severity' in payload:
                severity = payload['severity']
                if isinstance(severity, dict) and 'value' in severity:
                    info['severity'] = severity['value']
                else:
                    info['severity'] = severity
            
            # Extract detected_at / timestamp
            if 'detected_at' in payload:
                detected_at = payload['detected_at']
                if isinstance(detected_at, dict) and 'value' in detected_at:
                    info['detected_at'] = detected_at['value']
                else:
                    info['detected_at'] = detected_at
            elif 'timestamp' in payload:
                info['detected_at'] = payload['timestamp']
            elif 'observedAt' in payload:
                info['detected_at'] = payload['observedAt']
            
            return info
        except Exception as e:
            logger.warning(f"Failed to extract incident info: {e}")
            return info
