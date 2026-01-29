"""Configuration management for Device Sync Component."""
import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# Load environment variables from .env file
# Look for .env in the project root (parent directory of src/)
env_path = Path(__file__).parent.parent / '.env'
load_dotenv(dotenv_path=env_path)


class Config:
    """Application configuration."""

    # API Configuration
    API_HOST: str = os.getenv('API_HOST', 'https://your-api-host.example.com')
    CLIENT_ID: str = os.getenv('CLIENT_ID', '')
    CLIENT_SECRET: str = os.getenv('CLIENT_SECRET', '')
    PAGING_LIMIT: int = int(os.getenv('PAGING_LIMIT', '20'))

    # Database Configuration
    DB_PATH: str = os.getenv('DB_PATH', '/tmp/device_sync.db')

    # Sync Configuration
    SYNC_INTERVAL: int = int(os.getenv('SYNC_INTERVAL', '300'))  # seconds
    
    # Site Configuration (for multi-site deployments)
    # Auto-detected from Greengrass thing name (not configurable per deployment)

    # OAuth endpoints
    @property
    def token_url(self) -> str:
        """Get OAuth token URL."""
        return f"{self.API_HOST}/api/iam/v0/oauth/token"

    @property
    def cameras_url(self) -> str:
        """Get cameras API URL."""
        return f"{self.API_HOST}/api/cmsai-portal/v0/cameras/filter"

    def get_site_id(self) -> str:
        """Get site ID by auto-detecting from Greengrass thing name.
        
        Extracts site ID from thing name. Assumes thing name format:
        - GreengrassCore-TMDM-HN -> extracts "TMDM"
        - GreengrassCore-TMDM-DN -> extracts "TMDM"
        - GreengrassCore-ABC-XYZ -> extracts "ABC"
        
        Format: GreengrassCore-{site-id}-{location-code}
        Returns the second part (index 1) as site ID.
        
        Tries multiple methods:
        1. Read from config.yaml (usually has read permissions)
        2. Read from effectiveConfig.yaml (may require permissions)
        3. Read from environment variable AWS_IOT_THING_NAME (if set)
        
        Returns:
            Site ID extracted from thing name, or 'default' if not found
        """
        import logging
        logger = logging.getLogger(__name__)
        
        def extract_site_id_from_thing_name(thing_name: str) -> str:
            """Extract site ID from thing name."""
            if not thing_name:
                return None
            parts = thing_name.split('-')
            if len(parts) >= 2 and parts[1]:
                site_id = parts[1]
                logger.info(f"Extracted site ID '{site_id}' from thing name '{thing_name}'")
                return site_id
            else:
                logger.warning(f"Thing name '{thing_name}' doesn't have enough parts (need at least 2 parts separated by '-')")
                return None
        
        # Method 1: Try environment variable (if Greengrass sets it)
        thing_name = os.getenv('AWS_IOT_THING_NAME') or os.getenv('GG_THING_NAME')
        if thing_name:
            logger.info(f"Found thing name from environment variable: {thing_name}")
            site_id = extract_site_id_from_thing_name(thing_name)
            if site_id:
                return site_id
        
        # Method 2: Try reading from config.yaml (usually readable)
        config_paths = [
            '/greengrass/v2/config/config.yaml',  # Usually readable
            '/greengrass/v2/config/effectiveConfig.yaml',  # May require permissions
        ]
        
        for config_path in config_paths:
            try:
                if os.path.exists(config_path):
                    # Try with PyYAML first
                    try:
                        import yaml
                        with open(config_path, 'r') as f:
                            gg_config = yaml.safe_load(f)
                            system_config = gg_config.get('system', {})
                            thing_name = system_config.get('thingName', '')
                            if thing_name:
                                site_id = extract_site_id_from_thing_name(thing_name)
                                if site_id:
                                    return site_id
                    except ImportError:
                        logger.info("PyYAML not available, trying regex method")
                    except PermissionError as e:
                        logger.debug(f"Permission denied reading {config_path}: {e}")
                        continue
                    except Exception as e:
                        logger.warning(f"Could not read config with PyYAML: {e}")
                    
                    # Try regex method (no PyYAML needed)
                    try:
                        with open(config_path, 'r') as f:
                            content = f.read()
                            import re
                            # Try YAML format: thingName: "value" or thingName: 'value'
                            match = re.search(r'thingName:\s*["\']([^"\']+)["\']', content)
                            if match:
                                thing_name = match.group(1)
                                site_id = extract_site_id_from_thing_name(thing_name)
                                if site_id:
                                    return site_id
                    except PermissionError as e:
                        logger.debug(f"Permission denied reading {config_path}: {e}")
                        continue
                    except Exception as e:
                        logger.warning(f"Could not extract thing name from {config_path}: {e}")
                else:
                    logger.debug(f"Config file not found: {config_path}")
            except Exception as e:
                logger.warning(f"Error accessing {config_path}: {e}")
                continue
        
        # Fallback: Use 'default' if nothing found
        logger.warning("Could not detect site ID from thing name, using 'default' as fallback")
        return 'default'
    
    def validate(self) -> bool:
        """Validate required configuration."""
        if not self.CLIENT_ID or not self.CLIENT_SECRET:
            raise ValueError("CLIENT_ID and CLIENT_SECRET must be set in environment variables")
        return True


config = Config()
