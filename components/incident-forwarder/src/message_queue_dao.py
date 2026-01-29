"""DAO for message_queue table operations."""
import sqlite3
import json
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from config import config

logger = logging.getLogger(__name__)


class MessageQueueDAO:
    """Data Access Object for message_queue table."""
    
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or config.DB_PATH
        self.conn: Optional[sqlite3.Connection] = None
        self._init_database()
    
    def _init_database(self):
        """Initialize database connection."""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._create_table_if_not_exists()
            logger.info(f"Database initialized at {self.db_path}")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize database: {e}")
            raise
    
    def _create_table_if_not_exists(self):
        """Create message_queue table if it doesn't exist."""
        cursor = self.conn.cursor()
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
        
        # Create indexes for efficient querying
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_status_priority 
            ON message_queue(status, priority DESC, scheduled_at)
        ''')
        
        # Index for deduplication
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_device_id 
            ON message_queue(device_id, created_at)
        ''')
        
        # Index for topic queries
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_topic_created 
            ON message_queue(topic, created_at)
        ''')
        
        self.conn.commit()
        logger.debug("message_queue table verified/created")
    
    def get_pending_messages(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get pending messages ordered by priority (high first) and scheduled_at.
        
        Args:
            limit: Maximum number of messages to return
            
        Returns:
            List of message dictionaries
        """
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT 
                message_id, topic, payload, status, priority,
                attempts, max_attempts, scheduled_at, created_at,
                last_attempt_at, last_error
            FROM message_queue
            WHERE status = 'pending'
              AND (scheduled_at IS NULL OR scheduled_at <= datetime('now'))
            ORDER BY priority DESC, scheduled_at ASC
            LIMIT ?
        ''', (limit,))
        
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    
    def mark_processing(self, message_id: str):
        """Mark message as processing."""
        cursor = self.conn.cursor()
        cursor.execute('''
            UPDATE message_queue
            SET status = 'processing',
                last_attempt_at = datetime('now')
            WHERE message_id = ?
        ''', (message_id,))
        self.conn.commit()
    
    def mark_success(self, message_id: str):
        """Mark message as successfully processed."""
        cursor = self.conn.cursor()
        cursor.execute('''
            UPDATE message_queue
            SET status = 'completed',
                last_attempt_at = datetime('now')
            WHERE message_id = ?
        ''', (message_id,))
        self.conn.commit()
    
    def mark_failed(self, message_id: str, error: str, increment_attempts: bool = True):
        """
        Mark message as failed and increment attempts.
        
        Args:
            message_id: Message ID
            error: Error message
            increment_attempts: Whether to increment attempt counter
        """
        cursor = self.conn.cursor()
        
        if increment_attempts:
            cursor.execute('''
                UPDATE message_queue
                SET attempts = attempts + 1,
                    last_attempt_at = datetime('now'),
                    last_error = ?
                WHERE message_id = ?
            ''', (error[:500], message_id))  # Truncate error to 500 chars
            
            # Check if max attempts reached
            cursor.execute('''
                SELECT attempts, max_attempts
                FROM message_queue
                WHERE message_id = ?
            ''', (message_id,))
            
            row = cursor.fetchone()
            if row and row['attempts'] >= row['max_attempts']:
                cursor.execute('''
                    UPDATE message_queue
                    SET status = 'failed'
                    WHERE message_id = ?
                ''', (message_id,))
            else:
                # Schedule retry
                cursor.execute('''
                    UPDATE message_queue
                    SET status = 'pending',
                        scheduled_at = datetime('now', '+' || ? || ' seconds')
                    WHERE message_id = ?
                ''', (config.RETRY_DELAY, message_id))
        else:
            cursor.execute('''
                UPDATE message_queue
                SET status = 'failed',
                    last_attempt_at = datetime('now'),
                    last_error = ?
                WHERE message_id = ?
            ''', (error[:500], message_id))
        
        self.conn.commit()
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get queue statistics."""
        cursor = self.conn.cursor()
        
        stats = {}
        
        # Count by status
        cursor.execute('''
            SELECT status, COUNT(*) as count
            FROM message_queue
            GROUP BY status
        ''')
        status_counts = {row['status']: row['count'] for row in cursor.fetchall()}
        stats['pending'] = status_counts.get('pending', 0)
        stats['processing'] = status_counts.get('processing', 0)
        stats['completed'] = status_counts.get('completed', 0)
        stats['failed'] = status_counts.get('failed', 0)
        
        # Total messages
        cursor.execute('SELECT COUNT(*) as total FROM message_queue')
        stats['total'] = cursor.fetchone()['total']
        
        return stats
    
    def reset_stuck_messages(self, timeout_seconds: int = 300):
        """
        Reset messages stuck in 'processing' status for too long.
        
        Args:
            timeout_seconds: Seconds after which processing messages are considered stuck
        """
        cursor = self.conn.cursor()
        cursor.execute('''
            UPDATE message_queue
            SET status = 'pending'
            WHERE status = 'processing'
              AND datetime('now') > datetime(last_attempt_at, '+' || ? || ' seconds')
        ''', (timeout_seconds,))
        
        count = cursor.rowcount
        if count > 0:
            logger.warning(f"Reset {count} stuck messages from processing to pending")
        
        self.conn.commit()
        return count
    
    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
            logger.info("Database connection closed")


# Singleton instance
_message_queue_dao = None


def get_message_queue_dao() -> MessageQueueDAO:
    """Get singleton MessageQueueDAO instance."""
    global _message_queue_dao
    if _message_queue_dao is None:
        _message_queue_dao = MessageQueueDAO()
    return _message_queue_dao
