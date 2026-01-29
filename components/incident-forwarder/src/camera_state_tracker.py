"""Track camera state to prevent duplicate incidents."""
import sqlite3
import logging
from typing import Dict, Optional, Set, Tuple
from datetime import datetime, timezone, timedelta
from config import config

logger = logging.getLogger(__name__)


class CameraStateTracker:
    """Track camera states to detect changes and prevent duplicate incidents."""
    
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.DB_PATH
        self.conn: Optional[sqlite3.Connection] = None
        self._init_database()
    
    def _init_database(self):
        """Initialize database connection."""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._create_state_table_if_not_exists()
            logger.info("CameraStateTracker initialized")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize CameraStateTracker: {e}")
            raise
    
    def _create_state_table_if_not_exists(self):
        """Create camera_state_tracking table if it doesn't exist."""
        cursor = self.conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS camera_state_tracking (
                camera_id TEXT PRIMARY KEY,
                last_status TEXT,
                last_online_status TEXT,
                last_state_check_at DATETIME,
                last_incident_created_at DATETIME,
                first_seen_offline_at DATETIME,
                incident_resolved_at DATETIME,
                recovery_time_minutes REAL,
                incident_count INTEGER DEFAULT 0
            )
        ''')
        
        # Create index for cleanup queries
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_state_check_at 
            ON camera_state_tracking(last_state_check_at)
        ''')
        
        # Add first_seen_offline_at if missing (migration for existing DBs)
        try:
            cursor.execute('ALTER TABLE camera_state_tracking ADD COLUMN first_seen_offline_at DATETIME')
            self.conn.commit()
        except sqlite3.OperationalError:
            pass  # Column already exists
        
        # Add incident_resolved_at if missing (migration for existing DBs)
        try:
            cursor.execute('ALTER TABLE camera_state_tracking ADD COLUMN incident_resolved_at DATETIME')
            self.conn.commit()
        except sqlite3.OperationalError:
            pass  # Column already exists
        
        # Add recovery_time_minutes if missing (migration for existing DBs)
        try:
            cursor.execute('ALTER TABLE camera_state_tracking ADD COLUMN recovery_time_minutes REAL')
            self.conn.commit()
        except sqlite3.OperationalError:
            pass  # Column already exists
        
        self.conn.commit()
    
    def get_last_state(self, camera_id: str) -> Optional[Dict[str, str]]:
        """
        Get last known state for a camera.
        
        Args:
            camera_id: Camera identifier
            
        Returns:
            Dictionary with last_status, last_online_status, last_incident_created_at
            or None if camera not tracked yet
        """
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT last_status, last_online_status, last_incident_created_at, 
                   first_seen_offline_at, incident_resolved_at, recovery_time_minutes
            FROM camera_state_tracking
            WHERE camera_id = ?
        ''', (camera_id,))
        
        row = cursor.fetchone()
        if row:
            return {
                'last_status': row['last_status'],
                'last_online_status': row['last_online_status'],
                'last_incident_created_at': row['last_incident_created_at'],
                'first_seen_offline_at': row['first_seen_offline_at'] if row['first_seen_offline_at'] else None,
                'incident_resolved_at': row['incident_resolved_at'] if row['incident_resolved_at'] else None,
                'recovery_time_minutes': row['recovery_time_minutes'] if row['recovery_time_minutes'] else None
            }
        return None
    
    def has_state_changed(self, camera_id: str, current_status: str, 
                         current_online_status: str) -> bool:
        """
        Check if camera state has changed since last check.
        
        Args:
            camera_id: Camera identifier
            current_status: Current status value
            current_online_status: Current online_status value
            
        Returns:
            True if state changed (or first time tracking), False otherwise
        """
        last_state = self.get_last_state(camera_id)
        
        # First time tracking this camera - treat as changed
        if not last_state:
            return True
        
        # Check if status or online_status changed
        status_changed = (
            last_state['last_status'] != current_status or
            last_state['last_online_status'] != current_online_status
        )
        
        return status_changed
    
    def _is_online(self, status: str, online_status: str) -> bool:
        """Return True if camera is considered online."""
        offline_vals = ('OFFLINE', 'offline')
        return not (online_status in offline_vals or status in offline_vals)

    def is_incident_eligible(self, camera_id: str, current_status: str,
                            current_online_status: str,
                            min_offline_minutes: int = 5) -> Tuple[bool, str]:
        """
        Check if incident should be created for this camera.
        
        Rules:
        - 5 min threshold: create only after camera has been offline >= min_offline_minutes.
        - One incident per offline period: after creating, do not create again while still offline.
        - Cycle resets when camera goes back online: next offline→online→offline restarts (wait 5 min, create one, then stop).
        """
        is_offline = not self._is_online(current_status, current_online_status)
        if not is_offline:
            return False, "Camera is online"

        last_state = self.get_last_state(camera_id)
        now = datetime.now(timezone.utc)

        if not last_state:
            return False, "First time tracking - waiting for online->offline transition"

        was_online = self._is_online(
            last_state.get('last_status') or '',
            last_state.get('last_online_status') or ''
        )
        first_offline = last_state.get('first_seen_offline_at')

        # Just transitioned to offline: wait for min_offline_minutes
        if was_online and not first_offline:
            return False, "Just went offline - waiting for min_offline_minutes"

        if not first_offline:
            return False, "Missing first_seen_offline_at"

        try:
            first_dt = datetime.fromisoformat((first_offline or "").replace('Z', '+00:00'))
            elapsed_min = (now - first_dt).total_seconds() / 60
            if elapsed_min < min_offline_minutes:
                return False, f"Offline {elapsed_min:.0f} min < {min_offline_minutes} min"
        except Exception:
            return False, "Invalid first_seen_offline_at"

        # Still offline (was_offline): already created one for this period — don't create anymore until back online
        if not was_online:
            return False, "Still offline; no more incidents until back online (cycle restarts then)"

        # Online->offline, sustained >= min_offline_minutes: create exactly one incident for this period
        return True, f"Offline >= {min_offline_minutes} min (one per period; cycle restarts when online)"
    
    def update_state(self, camera_id: str, status: str, online_status: str,
                    incident_created: bool = False):
        """
        Update tracked state for a camera.
        Manages first_seen_offline_at: set when transitioning to offline, clear when online.
        
        Args:
            camera_id: Camera identifier
            status: Current status
            online_status: Current online_status
            incident_created: Whether an incident was created this check
        """
        cursor = self.conn.cursor()
        now = datetime.now(timezone.utc).isoformat()
        is_offline = not self._is_online(status, online_status)
        
        # Get previous state to detect transitions
        last_state = self.get_last_state(camera_id)
        was_offline = False
        if last_state:
            was_offline = not self._is_online(
                last_state.get('last_status') or '',
                last_state.get('last_online_status') or ''
            )
        
        # Determine first_seen_offline_at and incident_resolved_at:
        # - Transition to offline (was online, now offline): set first_seen_offline_at, clear resolved_at
        # - Transition to online (was offline, now online): clear first_seen_offline_at, set resolved_at
        # - Still offline: keep existing first_seen_offline_at, keep resolved_at NULL
        # - Still online: keep NULL for both
        
        incident_resolved_at = None
        if is_offline and not was_offline:
            # Just went offline - set first_seen_offline_at, clear resolved_at
            first_seen_offline_at = now
            incident_resolved_at = None
        elif not is_offline and was_offline:
            # Just came online - clear first_seen_offline_at, set resolved_at if incident exists
            first_seen_offline_at = None
            # Only set resolved_at if there was an incident for this offline period
            if last_state and last_state.get('last_incident_created_at'):
                incident_resolved_at = now
            else:
                incident_resolved_at = None
        elif is_offline and was_offline:
            # Still offline - keep existing first_seen_offline_at, keep resolved_at NULL
            first_seen_offline_at = last_state.get('first_seen_offline_at') if last_state else now
            incident_resolved_at = None
        else:
            # Still online - keep NULL for both
            first_seen_offline_at = None
            incident_resolved_at = last_state.get('incident_resolved_at') if last_state else None
        
        # Calculate recovery_time_minutes if incident was resolved
        recovery_time_minutes = None
        if incident_resolved_at and last_state and last_state.get('last_incident_created_at'):
            try:
                created_dt = datetime.fromisoformat(last_state['last_incident_created_at'].replace('Z', '+00:00'))
                resolved_dt = datetime.fromisoformat(incident_resolved_at.replace('Z', '+00:00'))
                recovery_time_minutes = (resolved_dt - created_dt).total_seconds() / 60
            except Exception as e:
                logger.debug(f"Error calculating recovery time: {e}")
                recovery_time_minutes = None
        
        if incident_created:
            cursor.execute('''
                INSERT INTO camera_state_tracking 
                    (camera_id, last_status, last_online_status, 
                     last_state_check_at, last_incident_created_at, first_seen_offline_at, 
                     incident_resolved_at, recovery_time_minutes, incident_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(camera_id) DO UPDATE SET
                    last_status = excluded.last_status,
                    last_online_status = excluded.last_online_status,
                    last_state_check_at = excluded.last_state_check_at,
                    last_incident_created_at = excluded.last_incident_created_at,
                    first_seen_offline_at = excluded.first_seen_offline_at,
                    incident_resolved_at = excluded.incident_resolved_at,
                    recovery_time_minutes = excluded.recovery_time_minutes,
                    incident_count = incident_count + 1
            ''', (camera_id, status, online_status, now, now, first_seen_offline_at, incident_resolved_at, recovery_time_minutes))
        else:
            cursor.execute('''
                INSERT INTO camera_state_tracking 
                    (camera_id, last_status, last_online_status, last_state_check_at, 
                     first_seen_offline_at, incident_resolved_at, recovery_time_minutes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(camera_id) DO UPDATE SET
                    last_status = excluded.last_status,
                    last_online_status = excluded.last_online_status,
                    last_state_check_at = excluded.last_state_check_at,
                    first_seen_offline_at = excluded.first_seen_offline_at,
                    incident_resolved_at = excluded.incident_resolved_at,
                    recovery_time_minutes = excluded.recovery_time_minutes
            ''', (camera_id, status, online_status, now, first_seen_offline_at, incident_resolved_at, recovery_time_minutes))
        
        self.conn.commit()
    
    def cleanup_old_entries(self, days_to_keep: int = 30):
        """
        Clean up old state tracking entries for cameras that no longer exist.
        
        Args:
            days_to_keep: Number of days to keep entries
        """
        cursor = self.conn.cursor()
        cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days_to_keep)).isoformat()
        
        # Note: This is a basic cleanup. In production, you might want to
        # cross-reference with cameras table to remove non-existent cameras
        cursor.execute('''
            DELETE FROM camera_state_tracking
            WHERE last_state_check_at < ?
              AND last_incident_created_at IS NULL
        ''', (cutoff_date,))
        
        deleted = cursor.rowcount
        if deleted > 0:
            logger.info(f"Cleaned up {deleted} old state tracking entries")
        
        self.conn.commit()
        return deleted
    
    def get_resolution_time(self, camera_id: str) -> Optional[float]:
        """
        Get resolution time for the last incident (in minutes).
        
        Args:
            camera_id: Camera identifier
            
        Returns:
            Resolution time in minutes, or None if not resolved or no incident
        """
        last_state = self.get_last_state(camera_id)
        if not last_state:
            return None
        
        # Return stored recovery_time_minutes if available
        if last_state.get('recovery_time_minutes') is not None:
            return last_state['recovery_time_minutes']
        
        # Fallback: calculate from timestamps if recovery_time_minutes not set
        incident_created_at = last_state.get('last_incident_created_at')
        incident_resolved_at = last_state.get('incident_resolved_at')
        
        if not incident_created_at or not incident_resolved_at:
            return None
        
        try:
            created_dt = datetime.fromisoformat(incident_created_at.replace('Z', '+00:00'))
            resolved_dt = datetime.fromisoformat(incident_resolved_at.replace('Z', '+00:00'))
            resolution_minutes = (resolved_dt - created_dt).total_seconds() / 60
            return resolution_minutes
        except Exception as e:
            logger.warning(f"Error calculating resolution time for {camera_id}: {e}")
            return None
    
    def get_statistics(self) -> Dict[str, int]:
        """Get statistics about tracked cameras."""
        cursor = self.conn.cursor()
        
        cursor.execute('SELECT COUNT(*) as total FROM camera_state_tracking')
        total = cursor.fetchone()['total']
        
        cursor.execute('''
            SELECT COUNT(*) as with_incidents 
            FROM camera_state_tracking 
            WHERE last_incident_created_at IS NOT NULL
        ''')
        with_incidents = cursor.fetchone()['with_incidents']
        
        cursor.execute('SELECT SUM(incident_count) as total_incidents FROM camera_state_tracking')
        row = cursor.fetchone()
        total_incidents = row['total_incidents'] if row['total_incidents'] else 0
        
        # Get resolution statistics
        cursor.execute('''
            SELECT COUNT(*) as resolved_count,
                   AVG(recovery_time_minutes) as avg_resolution_minutes
            FROM camera_state_tracking
            WHERE last_incident_created_at IS NOT NULL
              AND incident_resolved_at IS NOT NULL
              AND recovery_time_minutes IS NOT NULL
        ''')
        resolution_row = cursor.fetchone()
        resolved_count = resolution_row['resolved_count'] if resolution_row else 0
        avg_resolution_minutes = resolution_row['avg_resolution_minutes'] if resolution_row and resolution_row['avg_resolution_minutes'] else None
        
        stats = {
            'total_cameras_tracked': total,
            'cameras_with_incidents': with_incidents,
            'total_incidents_created': total_incidents,
            'resolved_incidents': resolved_count,
            'avg_resolution_minutes': round(avg_resolution_minutes, 2) if avg_resolution_minutes else None
        }
        
        return stats
    
    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
            logger.info("CameraStateTracker closed")


# Singleton instance
_state_tracker = None


def get_state_tracker() -> CameraStateTracker:
    """Get singleton CameraStateTracker instance."""
    global _state_tracker
    if _state_tracker is None:
        _state_tracker = CameraStateTracker()
    return _state_tracker
