"""SQLite database manager for camera data."""
import sqlite3
import json
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime
from config import config

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manager for SQLite database operations."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.DB_PATH
        self.conn: Optional[sqlite3.Connection] = None
        self._init_database()

    def _init_database(self):
        """Initialize database connection and create tables."""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._create_tables()
            logger.info(f"Database initialized at {self.db_path}")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize database: {e}")
            raise

    def _create_tables(self):
        """Create database tables if they don't exist."""
        cursor = self.conn.cursor()

        # Cameras table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS cameras (
                id TEXT PRIMARY KEY,
                name TEXT,
                ip_address TEXT,
                mac_address TEXT,
                status TEXT,
                online_status TEXT,
                type TEXT,
                model TEXT,
                area_name TEXT,
                area_id TEXT,
                block_name TEXT,
                floor_name TEXT,
                unit_name TEXT,
                floc_name TEXT,
                floc_code TEXT,
                device_source TEXT,
                dmp_device_id TEXT,
                dmp_device_code TEXT,
                lat_long TEXT,
                layer TEXT,
                restricted_area_status TEXT,
                max_streams INTEGER,
                server_port INTEGER,
                rtsp_port INTEGER,
                http_port INTEGER,
                created_at TEXT,
                updated_at TEXT,
                created_by TEXT,
                updated_by TEXT,
                synced_at TEXT,
                raw_data TEXT
            )
        ''')

        # Sync history table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS sync_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sync_started_at TEXT,
                sync_completed_at TEXT,
                total_cameras INTEGER,
                new_cameras INTEGER,
                updated_cameras INTEGER,
                status TEXT,
                error_message TEXT
            )
        ''')

        self.conn.commit()
        logger.info("Database tables created/verified")

    def save_cameras(self, cameras: List[Dict[str, Any]]) -> tuple[int, int]:
        """
        Save or update cameras in database.

        Args:
            cameras: List of camera data dictionaries

        Returns:
            Tuple of (new_count, updated_count)
        """
        cursor = self.conn.cursor()
        new_count = 0
        updated_count = 0
        synced_at = datetime.utcnow().isoformat()

        for camera in cameras:
            try:
                # Check if camera exists
                cursor.execute('SELECT id FROM cameras WHERE id = ?', (camera['id'],))
                exists = cursor.fetchone()

                camera_data = (
                    camera['id'],
                    camera.get('name'),
                    camera.get('ipAddress'),
                    camera.get('macAddress'),
                    camera.get('status'),
                    camera.get('onlineStatus'),
                    camera.get('type'),
                    camera.get('model'),
                    camera.get('areaName'),
                    camera.get('areaId'),
                    camera.get('blockName'),
                    camera.get('floorName'),
                    camera.get('unitName'),
                    camera.get('flocName'),
                    camera.get('flocCode'),
                    camera.get('deviceSource'),
                    camera.get('dmpDeviceId'),
                    camera.get('dmpDeviceCode'),
                    json.dumps(camera.get('latLong')),
                    camera.get('layer'),
                    camera.get('restrictedAreaStatus'),
                    camera.get('maxStreams'),
                    camera.get('serverPort'),
                    camera.get('rtspPort'),
                    camera.get('httpPort'),
                    camera.get('createdAt'),
                    camera.get('updatedAt'),
                    camera.get('createdBy'),
                    camera.get('updatedBy'),
                    synced_at,
                    json.dumps(camera)  # Store full raw data
                )

                if exists:
                    # Update existing camera
                    cursor.execute('''
                        UPDATE cameras SET
                            name = ?, ip_address = ?, mac_address = ?, status = ?,
                            online_status = ?, type = ?, model = ?, area_name = ?,
                            area_id = ?, block_name = ?, floor_name = ?, unit_name = ?,
                            floc_name = ?, floc_code = ?, device_source = ?,
                            dmp_device_id = ?, dmp_device_code = ?, lat_long = ?,
                            layer = ?, restricted_area_status = ?, max_streams = ?,
                            server_port = ?, rtsp_port = ?, http_port = ?,
                            created_at = ?, updated_at = ?, created_by = ?,
                            updated_by = ?, synced_at = ?, raw_data = ?
                        WHERE id = ?
                    ''', camera_data[1:] + (camera['id'],))
                    rows_affected = cursor.rowcount
                    updated_count += 1
                    # Log warning if UPDATE didn't actually affect any rows
                    if rows_affected == 0:
                        logger.warning(f"UPDATE for camera {camera.get('id')} affected 0 rows (camera may not exist in DB)")
                else:
                    # Insert new camera
                    cursor.execute('''
                        INSERT INTO cameras VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', camera_data)
                    new_count += 1

            except sqlite3.Error as e:
                logger.error(f"Failed to save camera {camera.get('id')}: {e}")
                import traceback
                logger.error(f"Traceback: {traceback.format_exc()}")
                continue

        try:
            self.conn.commit()
            # Verify the commit worked by checking the count
            cursor.execute('SELECT COUNT(*) FROM cameras')
            actual_count = cursor.fetchone()[0]
            logger.info(f"Saved cameras: {new_count} new, {updated_count} updated. Database now has {actual_count} total cameras.")
            
            if actual_count == 0 and (new_count > 0 or updated_count > 0):
                logger.error(f"WARNING: Expected to save cameras but database count is 0! new_count={new_count}, updated_count={updated_count}")
        except sqlite3.Error as e:
            logger.error(f"Failed to commit camera data: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            self.conn.rollback()
            raise
        
        return new_count, updated_count

    def log_sync(self, total: int, new: int, updated: int, status: str = 'SUCCESS',
                 error_message: Optional[str] = None, started_at: Optional[str] = None):
        """Log sync operation to history."""
        cursor = self.conn.cursor()
        completed_at = datetime.utcnow().isoformat()

        cursor.execute('''
            INSERT INTO sync_history
            (sync_started_at, sync_completed_at, total_cameras, new_cameras,
             updated_cameras, status, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (started_at or completed_at, completed_at, total, new, updated, status, error_message))

        self.conn.commit()
        logger.info(f"Logged sync: {status}, total={total}, new={new}, updated={updated}")

    def get_camera_count(self) -> int:
        """Get total number of cameras in database."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT COUNT(*) FROM cameras')
        return cursor.fetchone()[0]

    def get_cameras(self, limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
        """Get cameras from database with optional pagination."""
        cursor = self.conn.cursor()

        query = 'SELECT * FROM cameras ORDER BY synced_at DESC'
        if limit:
            query += f' LIMIT {limit} OFFSET {offset}'

        cursor.execute(query)
        rows = cursor.fetchall()

        return [dict(row) for row in rows]

    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
            logger.info("Database connection closed")
