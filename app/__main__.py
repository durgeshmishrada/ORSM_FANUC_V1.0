"""Start the twin: python -m app"""
import logging

import uvicorn

from app.config import settings

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
uvicorn.run('app.main:app', host=settings.host, port=settings.port, log_level='info', ws_ping_interval=20)
