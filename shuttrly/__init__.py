import os

# faiss-cpu and torch each ship their own OpenMP runtime (libomp). On macOS,
# running both multi-threaded in one process segfaults (CLIP embedding in the
# Celery worker). Must be set before torch/faiss are imported.
os.environ.setdefault("OMP_NUM_THREADS", "1")

# This will make sure the app is always imported when
# Django starts so that shared_task will use this app.
from .celery import app

# Export as both 'app' and 'celery' for Celery compatibility
celery = app

__all__ = ('app', 'celery')

