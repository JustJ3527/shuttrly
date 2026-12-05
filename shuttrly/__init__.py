# This will make sure the app is always imported when
# Django starts so that shared_task will use this app.
from .celery import app

# Export as both 'app' and 'celery' for Celery compatibility
celery = app

__all__ = ('app', 'celery')

