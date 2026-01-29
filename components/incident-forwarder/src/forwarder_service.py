"""Main forwarder service for processing incident messages."""
import sys
import os
import time
import json
import logging
import traceback
import signal
import argparse
from datetime import datetime, timezone
from typing import Optional

# Greengrass IPC imports
try:
    import awsiot.greengrasscoreipc
    from awsiot.greengrasscoreipc.model import (
        PublishToIoTCoreRequest,
        SubscribeToTopicRequest,
        SubscriptionResponseMessage
    )
    GREENGRASS_AVAILABLE = True
except ImportError:
    GREENGRASS_AVAILABLE = False
    logging.warning("Greengrass IPC not available - running in standalone mode")

from config import config
from message_queue_dao import get_message_queue_dao
from camera_monitor import CameraMonitor

# Configure logging
logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL.upper()),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


class IncidentMessageForwarder:
    """Main forwarder service class."""
    
    def __init__(self):
        self.running = True
        self.site_id = config.get_site_id()
        self.mqtt_topic = f"{config.MQTT_TOPIC_PREFIX}/{self.site_id}"
        
        # Initialize components
        self.dao = get_message_queue_dao()
        self.ipc_client = None
        
        # Detector configuration
        self.detector_enabled = os.getenv('ENABLE_DETECTOR', 'true').lower() == 'true'
        self.detector_check_interval = int(os.getenv('DETECTOR_CHECK_INTERVAL', '60'))  # Check every 60 seconds
        self.monitor = None
        self.last_detector_check = 0
        self.pending_detector_check = False  # Flag for immediate check triggered by MQTT
        
        if self.detector_enabled:
            try:
                self.monitor = CameraMonitor()
                logger.info(f"✓ Camera incident detector enabled (check interval: {self.detector_check_interval}s)")
            except Exception as e:
                logger.warning(f"Failed to initialize camera monitor: {e}")
                self.detector_enabled = False
        else:
            logger.info("Camera incident detector disabled")
        
        # Statistics
        self.stats = {
            'iterations': 0,
            'messages_processed': 0,
            'messages_failed': 0,
            'messages_succeeded': 0,
            'incidents_created': 0
        }
        
        logger.info("=" * 80)
        logger.info("IncidentMessageForwarder Component v1.0.0")
        logger.info(f"Site ID: {self.site_id}")
        logger.info(f"MQTT Topic: {self.mqtt_topic}")
        logger.info(f"Poll Interval: {config.POLL_INTERVAL}s")
        logger.info(f"Batch Size: {config.BATCH_SIZE}")
        logger.info(f"Max Retries: {config.MAX_RETRIES}")
        if self.detector_enabled:
            logger.info(f"Detector Check Interval: {self.detector_check_interval}s")
        logger.info("=" * 80)
        
        if GREENGRASS_AVAILABLE:
            try:
                self.ipc_client = awsiot.greengrasscoreipc.connect()
                logger.info("✓ Connected to Greengrass IPC")
                # Subscribe to device-sync camera updates for immediate detection
                self._subscribe_to_camera_updates()
            except Exception as e:
                logger.warning(f"Failed to connect to Greengrass IPC: {e}")
        
        # Validate configuration
        config.validate()
    
    def process_message(self, message: dict) -> bool:
        """
        Process a single message: publish to MQTT.
        
        Args:
            message: Message dictionary from database
            
        Returns:
            True if successful, False otherwise
        """
        message_id = message['message_id']
        topic = message['topic']
        
        try:
            # Parse payload
            try:
                payload = json.loads(message['payload']) if isinstance(message['payload'], str) else message['payload']
            except json.JSONDecodeError as e:
                logger.error(f"Invalid JSON payload for message {message_id}: {e}")
                self.dao.mark_failed(message_id, f"Invalid JSON: {str(e)}", increment_attempts=False)
                return False
            
            # Publish to MQTT
            if not self.publish_to_mqtt(topic, payload):
                error_msg = "MQTT publish failed"
                logger.error(f"{error_msg} for message {message_id}")
                self.dao.mark_failed(message_id, error_msg)
                return False
            
            # Mark as successful
            self.dao.mark_success(message_id)
            self.stats['messages_succeeded'] += 1
            logger.info(f"Successfully processed message {message_id}")
            return True
            
        except Exception as e:
            error_msg = f"Processing error: {str(e)}"
            logger.error(f"{error_msg} for message {message_id}: {traceback.format_exc()}")
            self.dao.mark_failed(message_id, error_msg)
            self.stats['messages_failed'] += 1
            return False
    
    def publish_to_mqtt(self, topic: str, payload: dict) -> bool:
        """
        Publish message to AWS IoT Core via MQTT.
        
        Args:
            topic: MQTT topic (or use configured topic)
            payload: Message payload
            
        Returns:
            True if successful, False otherwise
        """
        if not self.ipc_client:
            logger.debug("IPC client not available, skipping MQTT publish")
            return False
        
        try:
            # Use configured topic, but allow override from message
            mqtt_topic = self.mqtt_topic
            if topic and topic.startswith('vsf/'):
                mqtt_topic = topic
            
            # Ensure payload is a dict and valid JSON
            if not isinstance(payload, dict):
                logger.error(f"Invalid payload type: {type(payload)}, expected dict")
                return False
            
            # Serialize to JSON string, then encode to bytes (UTF-8)
            try:
                json_string = json.dumps(payload, ensure_ascii=False)
                message_json = json_string.encode('utf-8')
            except (TypeError, ValueError) as e:
                logger.error(f"Failed to serialize payload to JSON: {e}")
                logger.debug(f"Payload: {payload}")
                return False
            
            request = PublishToIoTCoreRequest()
            request.topic_name = mqtt_topic
            request.payload = message_json
            request.qos = 1  # At least once delivery
            
            operation = self.ipc_client.new_publish_to_iot_core()
            operation.activate(request)
            future = operation.get_response()
            future.result(timeout=5)
            
            logger.debug(f"Published to MQTT topic: {mqtt_topic}")
            return True
            
        except Exception as e:
            logger.error(f"MQTT publish failed: {e}")
            return False
    
    def _subscribe_to_camera_updates(self):
        """
        Subscribe to device-sync camera update topic for immediate detection.
        
        When device-sync publishes camera updates (vsf/device-sync/{SITE_ID}/cameras/update),
        this triggers an immediate incident detector check instead of waiting for the next
        polling interval. This enables near real-time incident detection.
        
        Falls back to polling-based detection if subscription fails.
        """
        if not self.ipc_client or not GREENGRASS_AVAILABLE:
            return
        
        try:
            # Subscribe to device-sync camera update topic
            device_sync_topic = f"vsf/device-sync/{self.site_id}/cameras/update"
            request = SubscribeToTopicRequest()
            request.topic = device_sync_topic
            
            handler = CameraUpdateStreamHandler(self)
            operation = self.ipc_client.new_subscribe_to_topic(handler)
            operation.activate(request)
            
            logger.info(f"✓ Subscribed to camera updates: {device_sync_topic} (immediate detection enabled)")
        except Exception as e:
            logger.warning(f"Failed to subscribe to camera updates: {e}")
            logger.warning("Falling back to polling-based detection")
    
    def run_detector_check(self):
        """Run camera incident detector check."""
        if not self.detector_enabled or not self.monitor:
            return
        
        try:
            incidents_created = self.monitor.check_and_create_incidents()
            if incidents_created > 0:
                self.stats['incidents_created'] += incidents_created
                logger.info(f"Detector created {incidents_created} incident(s)")
        except Exception as e:
            logger.error(f"Detector error: {e}")
            logger.error(traceback.format_exc())
    
    def run_iteration(self):
        """Run a single processing iteration."""
        try:
            # Run detector check if interval has passed OR if immediate check was triggered
            current_time = time.time()
            should_check = False
            
            if self.pending_detector_check:
                # Immediate check triggered by MQTT subscription
                should_check = True
                self.pending_detector_check = False
                logger.debug("Running immediate detector check (triggered by camera update)")
            elif self.detector_enabled and (current_time - self.last_detector_check >= self.detector_check_interval):
                # Regular interval check
                should_check = True
            
            if should_check:
                self.run_detector_check()
                self.last_detector_check = current_time
            
            # Reset stuck messages
            self.dao.reset_stuck_messages()
            
            # Get pending messages
            messages = self.dao.get_pending_messages(limit=config.BATCH_SIZE)
            
            if not messages:
                logger.debug("No pending messages")
                return
            
            logger.info(f"Processing {len(messages)} message(s)")
            
            # Process each message
            for message in messages:
                self.dao.mark_processing(message['message_id'])
                if self.process_message(message):
                    self.stats['messages_processed'] += 1
                
                # Small delay between messages
                time.sleep(0.1)
        
        except Exception as e:
            logger.error(f"Error in processing iteration: {e}")
            logger.error(traceback.format_exc())
    
    def log_statistics(self):
        """Log component statistics."""
        queue_stats = self.dao.get_statistics()
        
        stats = {
            "site_id": self.site_id,
            "iterations": self.stats['iterations'],
            "messages_processed": self.stats['messages_processed'],
            "messages_succeeded": self.stats['messages_succeeded'],
            "messages_failed": self.stats['messages_failed'],
            "incidents_created": self.stats['incidents_created'],
            "queue_pending": queue_stats['pending'],
            "queue_processing": queue_stats['processing'],
            "queue_completed": queue_stats['completed'],
            "queue_failed": queue_stats['failed'],
            "max_retries": config.MAX_RETRIES,
            "poll_interval": config.POLL_INTERVAL,
            "detector_enabled": self.detector_enabled,
            "detector_check_interval": self.detector_check_interval,
            "ipc_connected": self.ipc_client is not None
        }
        
        logger.info(f"Statistics: {json.dumps(stats)}")
    
    def run(self):
        """Main run loop."""
        logger.info("IncidentMessageForwarder started")
        
        try:
            while self.running:
                start_time = time.time()
                
                # Run processing iteration
                self.run_iteration()
                
                # Update statistics
                self.stats['iterations'] += 1
                
                # Log statistics periodically
                if self.stats['iterations'] % config.STATS_INTERVAL == 0:
                    self.log_statistics()
                
                # Sleep until next iteration
                elapsed = time.time() - start_time
                sleep_time = max(0, config.POLL_INTERVAL - elapsed)
                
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
        logger.info("Shutting down IncidentMessageForwarder...")
        self.running = False
        
        # Close monitor if initialized
        if self.monitor:
            try:
                self.monitor.close()
            except Exception as e:
                logger.warning(f"Error closing camera monitor: {e}")
        
        # Log final statistics
        self.log_statistics()
        
        # Close database connection
        self.dao.close()
        
        logger.info("Shutdown complete")


class CameraUpdateStreamHandler:
    """Handler for device-sync camera update topic subscription."""
    
    def __init__(self, forwarder: 'IncidentMessageForwarder'):
        self.forwarder = forwarder
    
    def on_stream_event(self, event: SubscriptionResponseMessage) -> None:
        """Handle incoming camera update messages."""
        try:
            message = event.binary_message.message.decode()
            data = json.loads(message)
            
            # When device-sync publishes camera updates, trigger immediate detector check
            updated_count = data.get('updated_count', 0)
            new_count = data.get('new_count', 0)
            
            if updated_count > 0 or new_count > 0:
                logger.info(f"Camera update received: {new_count} new, {updated_count} updated - triggering immediate check")
                self.forwarder.pending_detector_check = True
        except Exception as e:
            logger.error(f"Error handling camera update message: {e}")
            logger.debug(traceback.format_exc())
    
    def on_stream_error(self, error: Exception) -> bool:
        """Handle stream errors."""
        logger.error(f"Camera update stream error: {error}")
        return False  # Keep stream open, fallback to polling
    
    def on_stream_closed(self) -> None:
        """Handle stream closure."""
        logger.warning("Camera update stream closed - falling back to polling-based detection")


def signal_handler(signum, frame):
    """Handle shutdown signals."""
    logger.info(f"Received signal {signum}")
    sys.exit(0)


def main():
    """Entry point."""
    parser = argparse.ArgumentParser(description='Incident Message Forwarder')
    parser.add_argument('--site-id', help='Site ID override')
    parser.add_argument('--poll-interval', type=int, help='Poll interval in seconds')
    parser.add_argument('--batch-size', type=int, help='Batch size')
    parser.add_argument('--log-level', choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'], help='Log level')
    
    args = parser.parse_args()
    
    # Override config from command line args
    if args.site_id:
        config.SITE_ID = args.site_id
    if args.poll_interval:
        config.POLL_INTERVAL = args.poll_interval
    if args.batch_size:
        config.BATCH_SIZE = args.batch_size
    if args.log_level:
        config.LOG_LEVEL = args.log_level
        logging.getLogger().setLevel(getattr(logging, args.log_level))
    
    # Register signal handlers
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    try:
        forwarder = IncidentMessageForwarder()
        forwarder.run()
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        logger.error(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()
