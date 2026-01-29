"""Statistical analysis for anomaly detection."""
import sqlite3
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timezone, timedelta
from collections import defaultdict
import math

logger = logging.getLogger(__name__)


class AnomalyAnalyzer:
    """Analyze camera behavior patterns and detect anomalies."""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.conn: Optional[sqlite3.Connection] = None
        self._init_database()
    
    def _init_database(self):
        """Initialize database connection."""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            logger.info(f"AnomalyAnalyzer initialized with database: {self.db_path}")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize database: {e}")
            raise
    
    def calculate_offline_frequency(self, camera_id: str, window_days: int = 30) -> Dict[str, float]:
        """
        Calculate offline frequency statistics for a camera.
        
        Returns:
            Dictionary with: mean, std_dev, current_frequency, z_score
        """
        cursor = self.conn.cursor()
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=window_days)
        
        # Get all offline incidents for this camera
        cursor.execute('''
            SELECT 
                first_seen_offline_at,
                last_incident_created_at
            FROM camera_state_tracking
            WHERE camera_id = ?
              AND first_seen_offline_at IS NOT NULL
              AND last_incident_created_at IS NOT NULL
        ''', (camera_id,))
        
        incidents = []
        for row in cursor.fetchall():
            try:
                incident_date = datetime.fromisoformat(row['last_incident_created_at'].replace('Z', '+00:00'))
                if start_date <= incident_date <= end_date:
                    incidents.append(incident_date)
            except Exception as e:
                logger.debug(f"Error parsing incident date: {e}")
                continue
        
        if len(incidents) < 2:
            # Not enough data for statistical analysis
            return {
                'mean': 0.0,
                'std_dev': 0.0,
                'current_frequency': len(incidents) / (window_days / 7),  # incidents per week
                'z_score': 0.0,
                'sample_size': len(incidents)
            }
        
        # Calculate weekly frequencies
        weekly_frequencies = []
        current_week_start = start_date
        while current_week_start < end_date:
            week_end = current_week_start + timedelta(days=7)
            week_count = sum(1 for d in incidents if current_week_start <= d < week_end)
            weekly_frequencies.append(week_count)
            current_week_start = week_end
        
        if len(weekly_frequencies) < 2:
            return {
                'mean': 0.0,
                'std_dev': 0.0,
                'current_frequency': len(incidents) / (window_days / 7),
                'z_score': 0.0,
                'sample_size': len(incidents)
            }
        
        # Calculate mean and standard deviation
        mean = sum(weekly_frequencies) / len(weekly_frequencies)
        variance = sum((x - mean) ** 2 for x in weekly_frequencies) / len(weekly_frequencies)
        std_dev = math.sqrt(variance) if variance > 0 else 0.1  # Avoid division by zero
        
        # Current frequency (last week)
        current_frequency = weekly_frequencies[-1] if weekly_frequencies else 0
        
        # Calculate Z-score
        z_score = (current_frequency - mean) / std_dev if std_dev > 0 else 0
        
        return {
            'mean': mean,
            'std_dev': std_dev,
            'current_frequency': current_frequency,
            'z_score': z_score,
            'sample_size': len(incidents),
            'weekly_frequencies': weekly_frequencies
        }
    
    def detect_unusual_offline_pattern(self, camera_id: str, z_threshold: float = 3.0) -> Optional[Dict]:
        """
        Detect unusual offline patterns.
        
        Returns:
            Anomaly dictionary if detected, None otherwise
        """
        stats = self.calculate_offline_frequency(camera_id)
        
        if stats['sample_size'] < 2:
            return None  # Not enough data
        
        if abs(stats['z_score']) < z_threshold:
            return None  # Not unusual enough
        
        # Get camera details
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT name, area_name, block_name, floor_name, restricted_area_status
            FROM cameras
            WHERE id = ?
        ''', (camera_id,))
        
        camera = cursor.fetchone()
        if not camera:
            return None
        
        # Determine severity based on z_score and restricted area
        severity = 'low'
        if abs(stats['z_score']) >= 5.0:
            severity = 'critical'
        elif abs(stats['z_score']) >= 4.0:
            severity = 'high'
        elif abs(stats['z_score']) >= 3.0:
            severity = 'medium'
        
        # Increase severity if restricted area
        if camera['restricted_area_status'] == 'ENABLE' and severity in ['low', 'medium']:
            severity = 'high' if severity == 'medium' else 'medium'
        
        # Calculate failure probability
        failure_probability = min(0.95, 0.3 + (abs(stats['z_score']) - z_threshold) * 0.15)
        
        return {
            'camera_id': camera_id,
            'camera_name': camera['name'] or camera_id,
            'anomaly_type': 'unusual_offline_pattern',
            'severity': severity,
            'failure_probability': failure_probability,
            'confidence': min(0.95, 0.6 + (stats['sample_size'] / 20) * 0.35),
            'description': f"Camera offline {stats['current_frequency']:.1f} times/week (normal: {stats['mean']:.1f} times/week)",
            'details': {
                'normal_offline_frequency': stats['mean'],
                'current_offline_frequency': stats['current_frequency'],
                'increase_percentage': ((stats['current_frequency'] - stats['mean']) / stats['mean'] * 100) if stats['mean'] > 0 else 0,
                'z_score': stats['z_score'],
                'sample_size': stats['sample_size']
            },
            'area_name': camera['area_name'],
            'block_name': camera['block_name'],
            'floor_name': camera['floor_name'],
            'restricted_area_status': camera['restricted_area_status'],
            'recommended_action': 'inspect_network_connection' if stats['z_score'] > 0 else 'investigate_improvement'
        }
    
    def detect_gradual_degradation(self, camera_id: str, window_days: int = 90) -> Optional[Dict]:
        """
        Detect gradual degradation in camera uptime.
        
        Returns:
            Anomaly dictionary if degradation detected, None otherwise
        """
        cursor = self.conn.cursor()
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=window_days)
        
        # Calculate monthly uptime percentages
        monthly_uptimes = []
        current_month_start = start_date
        
        for month_idx in range(3):  # Last 3 months
            month_end = current_month_start + timedelta(days=30)
            
            # Count offline incidents in this month
            cursor.execute('''
                SELECT COUNT(*) as incident_count
                FROM camera_state_tracking
                WHERE camera_id = ?
                  AND first_seen_offline_at IS NOT NULL
                  AND last_incident_created_at IS NOT NULL
                  AND datetime(last_incident_created_at) >= datetime(?)
                  AND datetime(last_incident_created_at) < datetime(?)
            ''', (camera_id, current_month_start.isoformat(), month_end.isoformat()))
            
            row = cursor.fetchone()
            incident_count = row['incident_count'] if row else 0
            
            # Estimate uptime (assuming each incident = 1 hour downtime)
            # This is simplified - in reality, you'd track actual downtime duration
            estimated_downtime_hours = incident_count * 1.0
            total_hours = 30 * 24
            uptime_percent = max(0, (total_hours - estimated_downtime_hours) / total_hours * 100)
            
            monthly_uptimes.append({
                'month': current_month_start.strftime('%Y-%m'),
                'uptime': uptime_percent,
                'incidents': incident_count
            })
            
            current_month_start = month_end
        
        if len(monthly_uptimes) < 3:
            return None
        
        # Check for declining trend
        uptimes = [m['uptime'] for m in monthly_uptimes]
        if uptimes[0] <= uptimes[1] <= uptimes[2]:
            # Declining trend detected
            decline_rate = (uptimes[0] - uptimes[2]) / uptimes[2] * 100 if uptimes[2] > 0 else 0
            
            if decline_rate < 5:  # Less than 5% decline, not significant
                return None
            
            # Get camera details
            cursor.execute('''
                SELECT name, area_name, block_name, floor_name, restricted_area_status
                FROM cameras
                WHERE id = ?
            ''', (camera_id,))
            
            camera = cursor.fetchone()
            if not camera:
                return None
            
            # Calculate failure probability based on decline rate
            failure_probability = min(0.95, 0.5 + (decline_rate / 20) * 0.45)
            
            # Predict failure date (simple linear projection)
            if decline_rate > 0:
                months_until_failure = (uptimes[2] - 50) / (decline_rate / 100 * uptimes[2]) if uptimes[2] > 0 else 3
                predicted_failure_date = (end_date + timedelta(days=months_until_failure * 30)).isoformat()
            else:
                predicted_failure_date = None
            
            severity = 'medium'
            if decline_rate > 20:
                severity = 'critical'
            elif decline_rate > 10:
                severity = 'high'
            
            return {
                'camera_id': camera_id,
                'camera_name': camera['name'] or camera_id,
                'anomaly_type': 'gradual_degradation',
                'severity': severity,
                'failure_probability': failure_probability,
                'confidence': 0.75,
                'description': f"Uptime declining: {uptimes[2]:.1f}% → {uptimes[1]:.1f}% → {uptimes[0]:.1f}%",
                'details': {
                    'current_uptime': uptimes[0],
                    'previous_uptime': uptimes[1],
                    'baseline_uptime': uptimes[2],
                    'decline_rate_percent': decline_rate,
                    'monthly_uptimes': monthly_uptimes
                },
                'predicted_failure_date': predicted_failure_date,
                'area_name': camera['area_name'],
                'block_name': camera['block_name'],
                'floor_name': camera['floor_name'],
                'restricted_area_status': camera['restricted_area_status'],
                'recommended_action': 'schedule_preventive_maintenance'
            }
        
        return None
    
    def detect_unusual_time_pattern(self, camera_id: str) -> Optional[Dict]:
        """
        Detect cameras going offline at unusual times.
        
        Returns:
            Anomaly dictionary if unusual pattern detected, None otherwise
        """
        cursor = self.conn.cursor()
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=7)  # Last week
        
        # Get offline incidents with timestamps
        cursor.execute('''
            SELECT 
                first_seen_offline_at,
                last_incident_created_at
            FROM camera_state_tracking
            WHERE camera_id = ?
              AND first_seen_offline_at IS NOT NULL
              AND last_incident_created_at IS NOT NULL
              AND datetime(last_incident_created_at) >= datetime(?)
        ''', (camera_id, start_date.isoformat()))
        
        incidents = []
        for row in cursor.fetchall():
            try:
                incident_time = datetime.fromisoformat(row['last_incident_created_at'].replace('Z', '+00:00'))
                incidents.append(incident_time)
            except Exception:
                continue
        
        if len(incidents) < 2:
            return None
        
        # Check if incidents occurred during business hours (8 AM - 6 PM)
        business_hour_incidents = [t for t in incidents if 8 <= t.hour < 18]
        
        if len(business_hour_incidents) == 0:
            return None  # No business hour incidents
        
        # Get historical pattern (normal offline times)
        # For simplicity, assume normal offline times are 2-4 AM (maintenance window)
        normal_offline_hours = set(range(2, 5))  # 2-4 AM
        
        unusual_incidents = [t for t in incidents if t.hour not in normal_offline_hours]
        
        if len(unusual_incidents) < 2:
            return None  # Not enough unusual incidents
        
        # Get camera details
        cursor.execute('''
            SELECT name, area_name, block_name, floor_name, restricted_area_status
            FROM cameras
            WHERE id = ?
        ''', (camera_id,))
        
        camera = cursor.fetchone()
        if not camera:
            return None
        
        severity = 'high' if len(business_hour_incidents) >= 2 else 'medium'
        if camera['restricted_area_status'] == 'ENABLE':
            severity = 'critical' if severity == 'high' else 'high'
        
        failure_probability = min(0.85, 0.5 + (len(unusual_incidents) / 10) * 0.35)
        
        return {
            'camera_id': camera_id,
            'camera_name': camera['name'] or camera_id,
            'anomaly_type': 'unusual_time_pattern',
            'severity': severity,
            'failure_probability': failure_probability,
            'confidence': 0.90,
            'description': f"Camera offline during business hours ({len(business_hour_incidents)} times this week)",
            'details': {
                'normal_offline_times': '02:00-04:00 (maintenance window)',
                'anomalous_offline_times': [t.strftime('%H:%M') for t in unusual_incidents],
                'business_hours_impact': len(business_hour_incidents) > 0,
                'occurrences_this_week': len(unusual_incidents)
            },
            'area_name': camera['area_name'],
            'block_name': camera['block_name'],
            'floor_name': camera['floor_name'],
            'restricted_area_status': camera['restricted_area_status'],
            'recommended_action': 'immediate_investigation'
        }
    
    def detect_geographic_cluster(self, window_hours: int = 24) -> Optional[List[Dict]]:
        """
        Detect geographic clusters of anomalies (e.g., multiple cameras in same area offline).
        
        Returns:
            List of anomaly dictionaries for clustered cameras
        """
        cursor = self.conn.cursor()
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(hours=window_hours)
        
        # Get recent offline incidents grouped by area
        cursor.execute('''
            SELECT 
                c.area_name,
                c.block_name,
                c.floor_name,
                COUNT(DISTINCT cst.camera_id) as camera_count,
                GROUP_CONCAT(DISTINCT cst.camera_id) as camera_ids
            FROM camera_state_tracking cst
            JOIN cameras c ON cst.camera_id = c.id
            WHERE cst.first_seen_offline_at IS NOT NULL
              AND cst.last_incident_created_at IS NOT NULL
              AND datetime(cst.last_incident_created_at) >= datetime(?)
              AND c.area_name IS NOT NULL
            GROUP BY c.area_name, c.block_name, c.floor_name
            HAVING camera_count >= 5
            ORDER BY camera_count DESC
        ''', (start_date.isoformat(),))
        
        clusters = []
        for row in cursor.fetchall():
            camera_ids = row['camera_ids'].split(',')
            
            # Calculate normal incident rate for this area
            cursor.execute('''
                SELECT AVG(weekly_count) as avg_weekly_incidents
                FROM (
                    SELECT 
                        COUNT(DISTINCT camera_id) as weekly_count
                    FROM camera_state_tracking cst2
                    JOIN cameras c2 ON cst2.camera_id = c2.id
                    WHERE c2.area_name = ?
                      AND cst2.last_incident_created_at IS NOT NULL
                      AND datetime(cst2.last_incident_created_at) >= datetime('now', '-30 days')
                    GROUP BY strftime('%Y-%W', cst2.last_incident_created_at)
                )
            ''', (row['area_name'],))
            
            avg_row = cursor.fetchone()
            normal_rate = avg_row['avg_weekly_incidents'] if avg_row and avg_row['avg_weekly_incidents'] else 1.0
            
            if row['camera_count'] > normal_rate * 3:  # 3x normal rate
                clusters.append({
                    'area_name': row['area_name'],
                    'block_name': row['block_name'],
                    'floor_name': row['floor_name'],
                    'affected_cameras': row['camera_count'],
                    'camera_ids': camera_ids,
                    'normal_incident_rate': normal_rate,
                    'current_incident_rate': row['camera_count'],
                    'increase_percentage': ((row['camera_count'] - normal_rate) / normal_rate * 100) if normal_rate > 0 else 0
                })
        
        if not clusters:
            return None
        
        # Create anomaly for each cluster
        anomalies = []
        for cluster in clusters:
            anomalies.append({
                'anomaly_type': 'geographic_cluster',
                'severity': 'critical' if cluster['affected_cameras'] >= 10 else 'high',
                'failure_probability': min(0.95, 0.7 + (cluster['affected_cameras'] / 20) * 0.25),
                'confidence': 0.92,
                'description': f"{cluster['area_name']}: {cluster['affected_cameras']} cameras offline ({cluster['increase_percentage']:.0f}% above normal)",
                'details': cluster,
                'recommended_action': f"check_{cluster['area_name'].lower().replace(' ', '_')}_network_infrastructure"
            })
        
        return anomalies
    
    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
