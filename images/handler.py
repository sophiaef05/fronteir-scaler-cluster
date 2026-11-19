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
    with Image.open(io.BytesIO(image_bytes)) as image:
        # thumbnail() shrinks in place, keeps the aspect ratio
        # and never enlarges a smaller image.
        image.thumbnail(THUMBNAIL_SIZE)
        if image.mode == "CMYK":
            # PNG cannot store CMYK (some JPEGs use it).
            image = image.convert("RGB")
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


def handler(event, context):
    # Work through every record in event["Records"].
    # Decode each input key, skip thumbnail events, then read the image.
    # Resize it and save thumbnails/<original-key>.png with image/png.
    # Return SCALE_OK only after saving. Invalid images must not be written.
    output_keys = []
    skipped = []
    store = None

    for record in event["Records"]:
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])

        # Prefix guard: our own output must not trigger another resize.
        if key.startswith("thumbnails/"):
            skipped.append(key)
            continue

        if store is None:
            store = storage.client()

        response = store.get_object(Bucket=bucket, Key=key)
        image_bytes = response["Body"].read()

        try:
            png_bytes = resize_image(image_bytes)
        except (UnidentifiedImageError, OSError) as error:
            # Invalid or damaged image: report it and write nothing.
            return {
                "statusCode": 422,
                "body": json.dumps(
                    {"error": "Invalid image", "key": key, "detail": str(error)}
                ),
            }

        # Same source key always maps to the same output key,
        # so a duplicate event overwrites instead of adding a second file.
        output_key = "thumbnails/" + key + ".png"
        store.put_object(
            Bucket=bucket, Key=output_key, Body=png_bytes, ContentType="image/png"
        )
        output_keys.append(output_key)

    if not output_keys:
        # Only thumbnail events (or no records): nothing was written.
        return {
            "statusCode": 200,
            "body": json.dumps({"status": "IGNORED", "skipped": skipped}),
        }

    return {
        "statusCode": 200,
        "body": json.dumps(
            {"token": "SCALE_OK", "key": output_keys[0], "keys": output_keys}
        ),
    }
