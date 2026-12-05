"""
File cleanup for photos.

A post_delete signal (rather than Photo.delete()) also runs for queryset
deletes and cascades: bulk delete, deleting a user, etc.
"""

import os

from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Photo


@receiver(post_delete, sender=Photo)
def delete_photo_files(sender, instance, **kwargs):
    for field_file in (instance.original_file, instance.thumbnail):
        if field_file and field_file.name:
            try:
                if os.path.isfile(field_file.path):
                    os.remove(field_file.path)
            except (OSError, ValueError):
                pass
