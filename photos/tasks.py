from celery import shared_task

from .models import Photo
from .utils import get_image_embedding


@shared_task
def generate_embedding(photo_id):
    """Compute the CLIP embedding of a photo and store it."""
    try:
        photo = Photo.objects.get(id=photo_id)
    except Photo.DoesNotExist:
        return {"status": "skipped", "photo_id": photo_id, "reason": "photo deleted"}

    embedding = get_image_embedding(photo.original_file.path)
    if embedding is None:
        return {"status": "error", "photo_id": photo_id}

    photo.embedding = embedding
    photo.save(update_fields=["embedding"])
    # Don't return the 512 floats: they would be stored in Redis for nothing
    return {"status": "success", "photo_id": photo_id}
