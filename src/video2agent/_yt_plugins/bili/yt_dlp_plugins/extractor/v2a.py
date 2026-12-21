"""Carry alternate URLs alongside their exact DASH format, without selecting a host."""

from yt_dlp.extractor import bilibili
from yt_dlp.utils import traverse_obj


def _annotate(formats, play_info):
    # Format IDs and quality levels can be shared across codecs. Use the
    # original URL as the join key so audio and video cannot be interchanged.
    urls = {}
    for stream in traverse_obj(play_info, ("dash", (
        (("video", "audio"), ...), ("dolby", "audio", ...), ("flac", "audio"),
    ), {dict})):
        primary = traverse_obj(stream, "baseUrl", "base_url", "url")
        alternates = stream.get("backupUrl") or stream.get("backup_url")
        if isinstance(primary, str) and isinstance(alternates, list):
            urls[primary] = [url for url in alternates if isinstance(url, str)]
    for fmt in formats:
        if matches := urls.get(fmt.get("url")):
            fmt["_v2a_mirrors"] = matches
    return formats


# Match yt-dlp's extractor keys so platform detection is unchanged.
class BiliBiliIE(bilibili.BiliBiliIE):
    def extract_formats(self, play_info):
        return _annotate(super().extract_formats(play_info), play_info)


class BiliBiliBangumiIE(bilibili.BiliBiliBangumiIE):
    def extract_formats(self, play_info):
        return _annotate(super().extract_formats(play_info), play_info)
