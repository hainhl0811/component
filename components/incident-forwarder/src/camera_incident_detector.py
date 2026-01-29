"""Service to detect incidents from cameras table and queue them."""
import sys
import os
import time
import logging
import traceback
import signal
import argparse
from config import config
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


class CameraIncidentDetector:
    """Service to detect incidents from cameras and queue them."""
    
    def __init__(self):
        self.running = True
        self.monitor = CameraMonitor()
        self.check_interval = int(os.getenv('CHECK_INTERVAL', '60'))  # Check every 60 seconds
        
        logger.info("=" * 80)
        logger.info("Camera Incident Detector v1.0.0")
        logger.info(f"Check Interval: {self.check_interval}s")
        logger.info(f"Database: {config.DB_PATH}")
        logger.info("=" * 80)
    
    def run_check(self):
        """Run a single check cycle."""
        try:
            logger.info("Checking cameras for incidents...")
            incidents_created = self.monitor.check_and_create_incidents()
            
            if incidents_created > 0:
                logger.info(f"Created {incidents_created} incident(s)")
            else:
                logger.debug("No new incidents detected")
            
            return incidents_created
        
        except Exception as e:
            logger.error(f"Error in check cycle: {e}")
            logger.error(traceback.format_exc())
            return 0
    
    def run(self):
        """Main run loop."""
        logger.info("Camera Incident Detector started")
        
        try:
            while self.running:
                start_time = time.time()
                
                # Run check
                self.run_check()
                
                # Sleep until next check
                elapsed = time.time() - start_time
                sleep_time = max(0, self.check_interval - elapsed)
                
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
        logger.info("Shutting down Camera Incident Detector...")
        self.running = False
        self.monitor.close()
        logger.info("Shutdown complete")


def signal_handler(signum, frame):
    """Handle shutdown signals."""
    logger.info(f"Received signal {signum}")
    sys.exit(0)


def main():
    """Entry point."""
    parser = argparse.ArgumentParser(description='Camera Incident Detector')
    parser.add_argument('--check-interval', type=int, help='Check interval in seconds')
    parser.add_argument('--log-level', choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'], help='Log level')
    
    args = parser.parse_args()
    
    # Override config from command line args
    if args.check_interval:
        os.environ['CHECK_INTERVAL'] = str(args.check_interval)
    if args.log_level:
        config.LOG_LEVEL = args.log_level
        logging.getLogger().setLevel(getattr(logging, args.log_level))
    
    # Register signal handlers
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    try:
        detector = CameraIncidentDetector()
        detector.run()
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        logger.error(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()
