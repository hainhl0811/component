"""API client for interacting with camera management API."""
import time
import logging
from typing import Optional, Dict, List, Any
import requests
from config import config

logger = logging.getLogger(__name__)


class APIClient:
    """Client for camera management API with OAuth authentication."""

    def __init__(self):
        self.access_token: Optional[str] = None
        self.token_expires_at: float = 0
        self.session = requests.Session()

    def _get_access_token(self) -> str:
        """Get OAuth access token, refreshing if necessary."""
        current_time = time.time()

        # Check if token is still valid (with 60 second buffer)
        if self.access_token and current_time < (self.token_expires_at - 60):
            return self.access_token

        # Request new token
        logger.info("Requesting new OAuth token...")
        try:
            response = self.session.post(
                config.token_url,
                headers={
                    'Content-Type': 'application/x-www-form-urlencoded'
                },
                data={
                    'client_id': config.CLIENT_ID,
                    'client_secret': config.CLIENT_SECRET,
                    'grant_type': 'client_credentials'
                }
            )
            response.raise_for_status()

            token_data = response.json()
            self.access_token = token_data['access_token']
            expires_in = token_data.get('expires_in', 3600)
            self.token_expires_at = current_time + expires_in

            logger.info(f"Successfully obtained access token (expires in {expires_in}s)")
            return self.access_token

        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to obtain access token: {e}")
            raise

    def get_cameras(self, page: int = 1, limit: Optional[int] = None) -> Dict[str, Any]:
        """
        Fetch cameras with pagination.

        Args:
            page: Page number (starting from 1)
            limit: Number of items per page (defaults to config.PAGING_LIMIT)

        Returns:
            API response containing camera data
        """
        if limit is None:
            limit = config.PAGING_LIMIT

        token = self._get_access_token()
        url = f"{config.cameras_url}?page={page}&limit={limit}"

        headers = {
            'Accept': '*/*',
            'Accept-Language': 'en',
            'Authorization': f'bearer {token}',
            'Content-Type': 'application/json',
        }

        body = {
            "aiFeatureStatuses": [None]
        }

        try:
            logger.info(f"Fetching cameras: page={page}, limit={limit}")
            response = self.session.post(url, headers=headers, json=body)
            response.raise_for_status()

            data = response.json()
            logger.info(f"Successfully fetched {len(data.get('data', {}).get('rows', []))} cameras")
            return data

        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch cameras: {e}")
            raise

    def get_all_cameras(self) -> List[Dict[str, Any]]:
        """
        Fetch all cameras across all pages.

        Returns:
            List of all camera records
        """
        all_cameras = []
        page = 1

        while True:
            response = self.get_cameras(page=page)
            data = response.get('data', {})
            rows = data.get('rows', [])

            if not rows:
                break

            all_cameras.extend(rows)

            total_pages = data.get('totalPage', 1)
            logger.info(f"Fetched page {page}/{total_pages}, total cameras so far: {len(all_cameras)}")

            if page >= total_pages:
                break

            page += 1

        logger.info(f"Completed fetching all cameras: {len(all_cameras)} total")
        return all_cameras
