"""Complete these two functions for Lab 12."""

import io
import json
from urllib.parse import unquote_plus

import storage
from PIL import Image, UnidentifiedImageError

THUMBNAIL_SIZE = (128, 128)


def resize_image(image_bytes):
    # Open the image, keep its proportions and return PNG bytes.
    # The result must fit inside THUMBNAIL_SIZE.
    raise NotImplementedError("Implement resize_image")


def handler(event, context):
    # Work through every record in event["Records"].
    # Decode each input key, skip thumbnail events, then read the image.
    # Resize it and save thumbnails/<original-key>.png with image/png.
    # Return SCALE_OK only after saving. Invalid images must not be written.
    encoded = "uploads%2FUSI+fair.png"
    key = unquote_plus(encoded)
    print(key)
    raise NotImplementedError("Implement handler")
