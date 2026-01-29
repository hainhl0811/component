"""Configuration management for Incident Message Forwarder."""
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
    
    # Polling Configuration
    POLL_INTERVAL: int = int(os.getenv('POLL_INTERVAL', '10'))  # seconds
    BATCH_SIZE: int = int(os.getenv('BATCH_SIZE', '10'))
    
    # Retry Configuration
    MAX_RETRIES: int = int(os.getenv('MAX_RETRIES', '5'))
    RETRY_DELAY: int = int(os.getenv('RETRY_DELAY', '10'))  # seconds
    
    # Incident Creation Rules
    MIN_OFFLINE_MINUTES: int = int(os.getenv('MIN_OFFLINE_MINUTES', '5'))  # Min minutes offline before creating incident; one per period, then stop until online
    
    # Database Configuration
    # DB_PATH must be set via environment variable or recipe.yaml
    DB_PATH: str = os.getenv('DB_PATH', '')
    
    # MQTT Configuration
    MQTT_TOPIC_PREFIX: str = os.getenv('MQTT_TOPIC_PREFIX', 'vsf/incidents')
    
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
            if not thing_name:
                return None
            parts = thing_name.split('-')
            if len(parts) >= 2 and parts[1]:
                # Extract second part: GreengrassCore-TMDM-HN -> TMDM
                site_id = parts[1]
                return site_id
            return None
        
        # Method 1: Try environment variable (if Greengrass sets it)
        thing_name = os.getenv('AWS_IOT_THING_NAME') or os.getenv('GG_THING_NAME')
        if thing_name:
            site_id = extract_site_id_from_thing_name(thing_name)
            if site_id:
                return site_id
        
        # Method 2: Try reading from config files
        config_paths = [
            '/greengrass/v2/config/config.yaml',
            '/greengrass/v2/config/effectiveConfig.yaml',
        ]
        
        for config_path in config_paths:
            try:
                if os.path.exists(config_path):
                    import re
                    with open(config_path, 'r') as f:
                        content = f.read()
                        # Try YAML format: thingName: "value" or thingName: 'value'
                        match = re.search(r'thingName:\s*["\']([^"\']+)["\']', content)
                        if match:
                            thing_name = match.group(1)
                            site_id = extract_site_id_from_thing_name(thing_name)
                            if site_id:
                                return site_id
            except Exception:
                continue
        
        # Fallback to configured SITE_ID (default: site-001)
        return self.SITE_ID
    
    def validate(self) -> bool:
        """Validate required configuration."""
        if not self.SITE_ID:
            raise ValueError("SITE_ID must be set")
        if not self.DB_PATH:
            raise ValueError("DB_PATH must be set via environment variable or recipe configuration")
        return True


config = Config()
