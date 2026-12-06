import uvicorn

from .api import create_app
from .config import get_settings

s = get_settings()
uvicorn.run(create_app(s), host=s.api_host, port=s.api_port)
