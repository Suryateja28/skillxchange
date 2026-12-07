from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError


MAX_CHAT_ATTACHMENT_SIZE = 10 * 1024 * 1024
MAX_PROFILE_PHOTO_SIZE = 5 * 1024 * 1024
BLOCKED_CHAT_EXTENSIONS = {
    ".apk",
    ".app",
    ".bat",
    ".bin",
    ".cgi",
    ".cmd",
    ".com",
    ".cpl",
    ".dll",
    ".dmg",
    ".exe",
    ".hta",
    ".htm",
    ".html",
    ".jar",
    ".js",
    ".jse",
    ".lnk",
    ".msi",
    ".mjs",
    ".php",
    ".pif",
    ".ps1",
    ".py",
    ".pyc",
    ".pyw",
    ".reg",
    ".scr",
    ".sh",
    ".svg",
    ".vbe",
    ".vbs",
    ".wsf",
    ".wsh",
}


def validate_profile_photo(uploaded_file):
    if uploaded_file.size > MAX_PROFILE_PHOTO_SIZE:
        raise ValidationError("Profile photos must be 5 MB or smaller.")


def validate_chat_attachment(uploaded_file):
    if uploaded_file.size > MAX_CHAT_ATTACHMENT_SIZE:
        raise ValidationError("Attachments must be 10 MB or smaller.")
    extension = Path(uploaded_file.name).suffix.lower()
    if extension in BLOCKED_CHAT_EXTENSIONS:
        raise ValidationError("This file type cannot be shared in chat.")


def validate_timezone(value):
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValidationError("Choose a valid IANA timezone.") from error
