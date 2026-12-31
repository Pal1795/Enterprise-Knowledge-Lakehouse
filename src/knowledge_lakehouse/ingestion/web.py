"""Downloads public GOV.UK guidance and saves it to disk.

The text is available under the Open Government Licence v3.0. Saved pages are reused, so normal runs
do not contact the site.
"""

import logging
import time
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

GUIDANCE_URLS = {
    "returns-and-refunds": "https://www.gov.uk/accepting-returns-and-giving-refunds",
    "distance-selling": "https://www.gov.uk/online-and-distance-selling-for-businesses",
    "online-selling": "https://www.gov.uk/online-and-distance-selling-for-businesses/online-selling",
}
SECONDS_BETWEEN_REQUESTS = 2.0
TIMEOUT_SECONDS = (10, 30)  # connect, read
RETRIES = Retry(
    total=4,
    backoff_factor=1,  # waits about 0, 2, 4 and 8 seconds
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=("GET",),
)

logger = logging.getLogger(__name__)


def create_session(retries: Retry = RETRIES) -> requests.Session:
    session = requests.Session()
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def download_pages(
    folder: Path,
    urls: dict[str, str] = GUIDANCE_URLS,
    *,
    refresh: bool = False,
    pause: float = SECONDS_BETWEEN_REQUESTS,
    session: requests.Session | None = None,
) -> int:
    """Download missing pages, or all of them with `refresh`. Returns how many were downloaded."""
    folder.mkdir(parents=True, exist_ok=True)
    wanted = {name: url for name, url in urls.items() if refresh or not (folder / f"{name}.html").exists()}
    session = session or create_session()
    for number, (name, url) in enumerate(wanted.items()):
        if number:
            time.sleep(pause)
        response = session.get(url, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        partial = folder / f"{name}.partial"
        partial.write_bytes(response.content)
        partial.rename(folder / f"{name}.html")
        logger.info("Downloaded %s", url)
    return len(wanted)
