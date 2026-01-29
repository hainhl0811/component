"""
Device Sync Component for AWS IoT Greengrass V2.

This component syncs camera data from a third-party API to a local SQLite database
and publishes updates via MQTT.

Version: 1.0.1 (with IoT Core publishing support)
"""
import sys
import time
import json
import logging
import traceback
import signal
from datetime import datetime, timezone
from typing import Optional

# Greengrass IPC imports
try:
    import awsiot.greengrasscoreipc
    from awsiot.greengrasscoreipc.model import (
        PublishToTopicRequest,
        PublishToIoTCoreRequest,
        PublishMessage,
        BinaryMessage,
        SubscribeToTopicRequest,
        SubscriptionResponseMessage
    )
    GREENGRASS_AVAILABLE = True
except ImportError:
    GREENGRASS_AVAILABLE = False
    logging.warning("Greengrass IPC not available - running in standalone mode")

from api_client import APIClient
from db_manager import DatabaseManager
from config import config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# MQTT Topics (will be set dynamically based on site ID)
def get_topics(site_id: str) -> tuple:
    """Get MQTT topics with site ID prefix."""
    prefix = f"vsf/device-sync/{site_id}"
    return (
        f"{prefix}/status",
        f"{prefix}/cameras/update",
        f"{prefix}/command"
    )


class DeviceSyncComponent:
    """Main component class for device synchronization."""

    def __init__(self):
        self.api_client = APIClient()
        self.db_manager = DatabaseManager()
        self.ipc_client = None
        self.running = True
        
        # Get site ID and initialize topics
        self.site_id = config.get_site_id()
        self.topic_sync_status, self.topic_camera_update, self.topic_command = get_topics(self.site_id)
        logger.info(f"Site ID: {self.site_id}, Topics: {self.topic_sync_status}")

        if GREENGRASS_AVAILABLE:
            try:
                self.ipc_client = awsiot.greengrasscoreipc.connect()
                logger.info("Connected to Greengrass IPC")
                self._subscribe_to_commands()
            except Exception as e:
                logger.warning(f"Failed to connect to Greengrass IPC: {e}")

        # Validate configuration
        config.validate()

    def _subscribe_to_commands(self):
        """Subscribe to command topic."""
        if not self.ipc_client:
            return

        try:
            request = SubscribeToTopicRequest()
            request.topic = self.topic_command

            handler = CommandStreamHandler(self)
            operation = self.ipc_client.new_subscribe_to_topic(handler)
            operation.activate(request)

            logger.info(f"Subscribed to command topic: {self.topic_command}")
        except Exception as e:
            logger.error(f"Failed to subscribe to commands: {e}")

    def publish_mqtt(self, topic: str, payload: dict):
        """Publish message to MQTT topic (both local and AWS IoT Core)."""
        if not self.ipc_client:
            return

        message_json = json.dumps(payload).encode()
        
        # Publish to AWS IoT Core (so it appears in AWS Console)
        try:
            request_iot = PublishToIoTCoreRequest()
            request_iot.topic_name = topic
            request_iot.payload = message_json
            request_iot.qos = 0

            operation_iot = self.ipc_client.new_publish_to_iot_core()
            operation_iot.activate(request_iot)
            future_iot = operation_iot.get_response()
            future_iot.result(timeout=5)
        except Exception as e:
            error_type = type(e).__name__
            logger.warning(f"Failed to publish to IoT Core {topic}: {error_type}")
            # Continue to publish locally even if IoT Core fails
        
        # Also publish locally for backward compatibility
        try:
            message = PublishMessage()
            message.binary_message = BinaryMessage()
            message.binary_message.message = message_json

            request = PublishToTopicRequest()
            request.topic = topic
            request.publish_message = message

            operation = self.ipc_client.new_publish_to_topic()
            operation.activate(request)
            future = operation.get_response()
            future.result(timeout=5)
        except Exception as e:
            logger.debug(f"Failed to publish to local topic {topic}: {e}")

    def sync_cameras(self):
        """Sync cameras from API to database."""
        started_at = datetime.now(timezone.utc).isoformat()
        logger.info("Starting camera sync...")

        # Publish sync started status
        self.publish_mqtt(self.topic_sync_status, {
            "status": "STARTED",
            "timestamp": started_at
        })

        try:
            # Fetch all cameras from API with progress updates
            all_cameras = []
            page = 1
            total_pages = None

            while True:
                response = self.api_client.get_cameras(page=page)
                data = response.get('data', {})
                rows = data.get('rows', [])
                
                if total_pages is None:
                    total_pages = data.get('totalPage', 1)
                    # Publish initial progress
                    self.publish_mqtt(self.topic_sync_status, {
                        "status": "IN_PROGRESS",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "current_page": page,
                        "total_pages": total_pages,
                        "cameras_fetched": len(all_cameras)
                    })

                if not rows:
                    break

                all_cameras.extend(rows)
                logger.info(f"Fetched page {page}/{total_pages}, total cameras so far: {len(all_cameras)}")

                # Publish progress update every page
                self.publish_mqtt(self.topic_sync_status, {
                    "status": "IN_PROGRESS",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "current_page": page,
                    "total_pages": total_pages,
                    "cameras_fetched": len(all_cameras)
                })

                if page >= total_pages:
                    break

                page += 1

            cameras = all_cameras
            logger.info(f"Completed fetching all cameras: {len(cameras)} total")

            # Save to database
            new_count, updated_count = self.db_manager.save_cameras(cameras)
            
            # Verify cameras were actually saved
            actual_db_count = self.db_manager.get_camera_count()
            if actual_db_count == 0 and len(cameras) > 0:
                logger.error(f"ERROR: Cameras were not saved to database! Attempted to save {len(cameras)} cameras but database is empty.")

            # Log sync history
            self.db_manager.log_sync(
                total=len(cameras),
                new=new_count,
                updated=updated_count,
                status='SUCCESS',
                started_at=started_at
            )

            # Publish success status
            status_payload = {
                "status": "SUCCESS",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "total_cameras": len(cameras),
                "new_cameras": new_count,
                "updated_cameras": updated_count
            }
            self.publish_mqtt(self.topic_sync_status, status_payload)

            # Publish camera updates
            if new_count > 0 or updated_count > 0:
                update_payload = {
                    "new_count": new_count,
                    "updated_count": updated_count,
                    "total_count": self.db_manager.get_camera_count(),
                    "timestamp": datetime.now(timezone.utc).isoformat()
                }
                self.publish_mqtt(self.topic_camera_update, update_payload)

            logger.info(f"Sync completed: {len(cameras)} total, {new_count} new, {updated_count} updated")

        except Exception as e:
            error_msg = str(e)
            logger.error(f"Sync failed: {error_msg}")
            logger.error(traceback.format_exc())

            # Log failed sync
            self.db_manager.log_sync(
                total=0,
                new=0,
                updated=0,
                status='FAILED',
                error_message=error_msg,
                started_at=started_at
            )

            # Publish failure status
            self.publish_mqtt(self.topic_sync_status, {
                "status": "FAILED",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "error": error_msg
            })

    def handle_command(self, command: str, params: Optional[dict] = None):
        """Handle incoming commands."""
        logger.info(f"Received command: {command}")

        if command == "sync_now":
            logger.info("Manual sync triggered")
            self.sync_cameras()
        elif command == "get_status":
            camera_count = self.db_manager.get_camera_count()
            self.publish_mqtt(TOPIC_SYNC_STATUS, {
                "status": "RUNNING",
                "camera_count": camera_count,
                "timestamp": datetime.now(timezone.utc).isoformat()
            })
        else:
            logger.warning(f"Unknown command: {command}")

    def run(self):
        """Main run loop."""
        logger.info("Device Sync Component started")
        logger.info(f"Sync interval: {config.SYNC_INTERVAL} seconds")

        # Initial sync
        self.sync_cameras()

        # Periodic sync loop
        last_sync = time.time()

        while self.running:
            try:
                current_time = time.time()

                # Check if it's time to sync
                if current_time - last_sync >= config.SYNC_INTERVAL:
                    self.sync_cameras()
                    last_sync = current_time

                # Sleep for a short interval
                time.sleep(10)

            except KeyboardInterrupt:
                logger.info("Received interrupt signal")
                break
            except Exception as e:
                logger.error(f"Error in main loop: {e}")
                logger.error(traceback.format_exc())
                time.sleep(60)

        self.shutdown()

    def shutdown(self):
        """Cleanup and shutdown."""
        logger.info("Shutting down Device Sync Component...")
        self.running = False

        # Publish shutdown status
        self.publish_mqtt(self.topic_sync_status, {
            "status": "STOPPED",
            "timestamp": datetime.now(timezone.utc).isoformat()
        })

        # Close database connection
        self.db_manager.close()

        logger.info("Shutdown complete")


class CommandStreamHandler:
    """Handler for command topic subscription."""

    def __init__(self, component: DeviceSyncComponent):
        self.component = component

    def on_stream_event(self, event: SubscriptionResponseMessage) -> None:
        """Handle incoming messages."""
        try:
            message = event.binary_message.message.decode()
            data = json.loads(message)

            command = data.get('command')
            params = data.get('params', {})

            if command:
                self.component.handle_command(command, params)
        except Exception as e:
            logger.error(f"Error handling command: {e}")

    def on_stream_error(self, error: Exception) -> bool:
        """Handle stream errors."""
        logger.error(f"Stream error: {error}")
        return True  # Return True to close stream, False to keep it open

    def on_stream_closed(self) -> None:
        """Handle stream closure."""
        logger.info("Command stream closed")


def signal_handler(signum, frame):
    """Handle shutdown signals."""
    logger.info(f"Received signal {signum}")
    sys.exit(0)


def main():
    """Entry point."""
    # Read VERSION.txt if it exists
    VERSION = "1.0.2"
    BUILD_TIME = "2026-01-13T10:45:00Z"
    
    try:
        import os
        version_file = os.path.join(os.path.dirname(__file__), 'VERSION.txt')
        if os.path.exists(version_file):
            with open(version_file, 'r') as f:
                version_lines = f.read().strip().split('\n')
                if version_lines:
                    VERSION = version_lines[0]
                    if len(version_lines) > 1:
                        BUILD_TIME = version_lines[1]
    except Exception as e:
        logger.warning(f"Could not read VERSION.txt: {e}")
    
    logger.info(f"DeviceSyncComponent v{VERSION} starting")
    
    # Register signal handlers
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    try:
        component = DeviceSyncComponent()
        component.run()
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        logger.error(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()
