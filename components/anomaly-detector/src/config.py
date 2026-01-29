"""Configuration management for Anomaly Detection Component."""
import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# Load environment variables from .env file
env_path = Path(__file__).parent.parent / '.env'
if env_path.exists():
    load_dotenv(dotenv_path=env_path)


class Config:
    """Application configuration."""
    
    # Site Configuration
    SITE_ID: str = os.getenv('SITE_ID', 'site-001')
    
    # Detection Configuration
    CHECK_INTERVAL: int = int(os.getenv('CHECK_INTERVAL', '300'))  # Check every 5 minutes (300 seconds)
    ANALYSIS_WINDOW_DAYS: int = int(os.getenv('ANALYSIS_WINDOW_DAYS', '30'))  # Analyze last 30 days of data
    
    # Anomaly Detection Thresholds
    Z_SCORE_THRESHOLD: float = float(os.getenv('Z_SCORE_THRESHOLD', '3.0'))  # Standard deviations from mean
    MIN_ANOMALY_CONFIDENCE: float = float(os.getenv('MIN_ANOMALY_CONFIDENCE', '0.6'))  # Minimum confidence to report
    
    # Failure Prediction
    PREDICTION_WINDOW_DAYS: int = int(os.getenv('PREDICTION_WINDOW_DAYS', '7'))  # Predict failures in next 7 days
    
    # Database Configuration
    # DB_PATH must be set via environment variable or recipe.yaml
    DB_PATH: str = os.getenv('DB_PATH', '')
    
    # MQTT Configuration
    MQTT_TOPIC_PREFIX: str = os.getenv('MQTT_TOPIC_PREFIX', 'vsf/aiops')
    
    # Logging
    LOG_LEVEL: str = os.getenv('LOG_LEVEL', 'INFO')
    STATS_INTERVAL: int = int(os.getenv('STATS_INTERVAL', '10'))  # log stats every N iterations
    
    def get_site_id(self) -> str:
        """Get site ID, auto-detecting from Greengrass thing name if not set."""
        if self.SITE_ID and self.SITE_ID != 'site-001':  # If explicitly set, use it
            return self.SITE_ID
        
        # Try to auto-detect from thing name
        # Thing name format: GreengrassCore-{site-id}-{location}
        # Example: "GreengrassCore-TMDM-HN" -> site ID = "TMDM"
        def extract_site_id_from_thing_name(thing_name: str) -> str:
            """Extract site ID from thing name."""
            parts = thing_name.split('-')
            if len(parts) >= 2:
                return parts[1]  # Second part is site ID
            return 'UNKNOWN'
        
        # Try to get from environment (set by Greengrass)
        thing_name = os.getenv('AWS_IOT_THING_NAME', '')
        if thing_name:
            site_id = extract_site_id_from_thing_name(thing_name)
            if site_id != 'UNKNOWN':
                return site_id
        
        # Fallback to default
        return 'site-001'
    
    def validate(self):
        """Validate configuration."""
        if not self.DB_PATH:
            raise ValueError("DB_PATH must be set via environment variable or recipe.yaml")
        
        if self.CHECK_INTERVAL < 60:
            raise ValueError("CHECK_INTERVAL must be at least 60 seconds")
        
        if self.Z_SCORE_THRESHOLD < 1.0:
            raise ValueError("Z_SCORE_THRESHOLD must be at least 1.0")


# Global config instance
config = Config()
