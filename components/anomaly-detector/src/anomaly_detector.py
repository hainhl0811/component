"""Main anomaly detection service."""
import sys
import os
import time
import json
import logging
import traceback
import signal
from datetime import datetime, timezone
from typing import List, Dict, Optional

# Greengrass IPC imports
try:
    import awsiot.greengrasscoreipc
    from awsiot.greengrasscoreipc.model import (
        PublishToIoTCoreRequest,
        PublishMessage,
        BinaryMessage
    )
    GREENGRASS_AVAILABLE = True
except ImportError:
    GREENGRASS_AVAILABLE = False
    logging.warning("Greengrass IPC not available - running in standalone mode")

from config import config
from anomaly_analyzer import AnomalyAnalyzer

# Configure logging
logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL.upper()),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


class AnomalyDetector:
    """Main anomaly detection service."""
    
    def __init__(self):
        self.running = True
        self.site_id = config.get_site_id()
        self.mqtt_topic = f"{config.MQTT_TOPIC_PREFIX}/{self.site_id}/anomalies"
        
        # Initialize analyzer
        self.analyzer = AnomalyAnalyzer(config.DB_PATH)
        self.ipc_client = None
        
        if GREENGRASS_AVAILABLE:
            try:
                self.ipc_client = awsiot.greengrasscoreipc.connect()
                logger.info("Connected to Greengrass IPC")
            except Exception as e:
                logger.warning(f"Failed to connect to Greengrass IPC: {e}")
        
        # Statistics
        self.stats = {
            'iterations': 0,
            'anomalies_detected': 0,
            'anomalies_published': 0,
            'publish_failures': 0
        }
        
        logger.info("=" * 80)
        logger.info("Anomaly Detection Component v1.0.0")
        logger.info(f"Site ID: {self.site_id}")
        logger.info(f"MQTT Topic: {self.mqtt_topic}")
        logger.info(f"Check Interval: {config.CHECK_INTERVAL}s")
        logger.info(f"Database: {config.DB_PATH}")
        logger.info("=" * 80)
    
    def publish_anomaly(self, anomaly: Dict) -> bool:
        """Publish anomaly to MQTT."""
        if not self.ipc_client:
            logger.warning("IPC client not available, skipping publish")
            return False
        
        try:
            # Add metadata
            anomaly_payload = {
                **anomaly,
                'anomaly_id': f"ANOM-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{anomaly['camera_id'][:8]}",
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'site_id': self.site_id
            }
            
            message_json = json.dumps(anomaly_payload).encode()
            
            request = PublishToIoTCoreRequest()
            request.topic_name = self.mqtt_topic
            request.payload = message_json
            request.qos = 1  # At least once delivery
            
            operation = self.ipc_client.new_publish_to_iot_core()
            operation.activate(request)
            operation.get_response().result(timeout=5.0)
            
            logger.info(f"Published anomaly: {anomaly_payload['anomaly_id']} - {anomaly['anomaly_type']} for {anomaly['camera_id']}")
            self.stats['anomalies_published'] += 1
            return True
            
        except Exception as e:
            logger.error(f"Failed to publish anomaly: {e}")
            logger.error(traceback.format_exc())
            self.stats['publish_failures'] += 1
            return False
    
    def detect_anomalies(self) -> List[Dict]:
        """Run anomaly detection on all cameras."""
        anomalies = []
        
        try:
            cursor = self.analyzer.conn.cursor()
            
            # Get all cameras that have state tracking
            cursor.execute('''
                SELECT DISTINCT camera_id
                FROM camera_state_tracking
                WHERE last_incident_created_at IS NOT NULL
            ''')
            
            camera_ids = [row['camera_id'] for row in cursor.fetchall()]
            logger.debug(f"Checking {len(camera_ids)} cameras for anomalies")
            
            # Detect different types of anomalies
            for camera_id in camera_ids:
                # 1. Unusual offline pattern
                anomaly = self.analyzer.detect_unusual_offline_pattern(
                    camera_id, 
                    z_threshold=config.Z_SCORE_THRESHOLD
                )
                if anomaly and anomaly['confidence'] >= config.MIN_ANOMALY_CONFIDENCE:
                    anomalies.append(anomaly)
                
                # 2. Gradual degradation
                anomaly = self.analyzer.detect_gradual_degradation(camera_id)
                if anomaly and anomaly['confidence'] >= config.MIN_ANOMALY_CONFIDENCE:
                    anomalies.append(anomaly)
                
                # 3. Unusual time pattern
                anomaly = self.analyzer.detect_unusual_time_pattern(camera_id)
                if anomaly and anomaly['confidence'] >= config.MIN_ANOMALY_CONFIDENCE:
                    anomalies.append(anomaly)
            
            # 4. Geographic clusters
            cluster_anomalies = self.analyzer.detect_geographic_cluster()
            if cluster_anomalies:
                anomalies.extend(cluster_anomalies)
            
            logger.info(f"Detected {len(anomalies)} anomalies")
            self.stats['anomalies_detected'] += len(anomalies)
            
        except Exception as e:
            logger.error(f"Error detecting anomalies: {e}")
            logger.error(traceback.format_exc())
        
        return anomalies
    
    def run_check(self):
        """Run a single anomaly detection check."""
        try:
            logger.info("Running anomaly detection check...")
            
            anomalies = self.detect_anomalies()
            
            # Publish anomalies
            published_count = 0
            for anomaly in anomalies:
                if self.publish_anomaly(anomaly):
                    published_count += 1
            
            if published_count > 0:
                logger.info(f"Published {published_count} anomaly/anomalies")
            else:
                logger.debug("No anomalies detected or published")
            
            return len(anomalies)
        
        except Exception as e:
            logger.error(f"Error in check cycle: {e}")
            logger.error(traceback.format_exc())
            return 0
    
    def run(self):
        """Main run loop."""
        logger.info("Anomaly Detection Component started")
        
        try:
            while self.running:
                start_time = time.time()
                
                # Run check
                self.run_check()
                
                # Sleep until next check
                elapsed = time.time() - start_time
                sleep_time = max(0, config.CHECK_INTERVAL - elapsed)
                
                self.stats['iterations'] += 1
                
                # Log stats periodically
                if self.stats['iterations'] % config.STATS_INTERVAL == 0:
                    logger.info(f"Stats: {self.stats['iterations']} iterations, "
                              f"{self.stats['anomalies_detected']} anomalies detected, "
                              f"{self.stats['anomalies_published']} published, "
                              f"{self.stats['publish_failures']} publish failures")
                
                if sleep_time > 0:
                    time.sleep(sleep_time)
        
        except KeyboardInterrupt:
            logger.info("Received interrupt signal")
        except Exception as e:
            logger.error(f"Fatal error in main loop: {e}")
            logger.error(traceback.format_exc())
        finally:
            self.shutdown()
    
    def shutdown(self):
        """Cleanup and shutdown."""
        logger.info("Shutting down Anomaly Detection Component...")
        self.running = False
        self.analyzer.close()
        logger.info("Shutdown complete")


def signal_handler(signum, frame):
    """Handle shutdown signals."""
    logger.info(f"Received signal {signum}")
    sys.exit(0)


def main():
    """Entry point."""
    # Register signal handlers
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    # Validate configuration
    try:
        config.validate()
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        sys.exit(1)
    
    try:
        detector = AnomalyDetector()
        detector.run()
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        logger.error(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()
