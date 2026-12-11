import hashlib

from django.core.files import File


def sha256_of(django_file: File[bytes]) -> str:
    """Return the SHA-256 of a Django File (an upload or a stored FieldFile) as hex.

    Reads in chunks, so large files never have to fit in memory. Used at upload
    time to record the checksum, and by anything that later re-hashes stored
    files to check they haven't been corrupted or tampered with.
    """
    digest = hashlib.sha256()
    for chunk in django_file.chunks():  # chunks() starts from the beginning of the file
        digest.update(chunk)
    return digest.hexdigest()
