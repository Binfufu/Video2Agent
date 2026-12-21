"""Use the next Bilibili host on yt-dlp's own HTTP retry, never add retries."""

from urllib.parse import urlsplit

from yt_dlp.networking.common import Request
from yt_dlp.networking.exceptions import CertificateVerifyError, HTTPError, ProxyError, TransportError
from yt_dlp.postprocessor.common import PostProcessor


def _media_host(url, *, primary=False):
    if not isinstance(url, str) or not url.startswith("https://") or any(c in url for c in "\r\n\t\\"):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.username is not None or parts.fragment or parts.port == 0:
            return None
    except ValueError:
        return None
    if host.endswith((".bilivideo.com", ".bilivideo.cn")) or (primary and host.endswith(".edge.mountaintoys.cn")):
        return host
    return None


def _routes(fmt):
    url = fmt.get("url")
    backups = fmt.get("_v2a_mirrors")
    host = _media_host(url, primary=True)
    if not host or not isinstance(backups, list):
        return ()
    filename = urlsplit(url).path.rsplit("/", 1)[-1]
    if not filename:
        return ()
    hosts = {}
    for backup in backups:
        other = _media_host(backup)
        if other and other != host and urlsplit(backup).path.rsplit("/", 1)[-1] == filename:
            hosts.setdefault(other, backup)
    # Up to two different backups, then give the original a final chance.
    order = sorted(hosts, key=lambda name: not name.startswith("upos-"))
    return (url, *(hosts[key] for key in order[:2])) if order else ()


class _Response:
    """Preserve the native downloader's partial file and Range handling."""

    def __init__(self, response, advance):
        self._response = response
        self._advance = advance

    def __getattr__(self, name):
        return getattr(self._response, name)

    def read(self, *args, **kwargs):
        try:
            return self._response.read(*args, **kwargs)
        except (CertificateVerifyError, ProxyError):
            raise
        except TransportError:
            self._advance()
            raise


class V2ABiliPP(PostProcessor):
    """One routing table per download process. No module or global patches."""

    _original_open = None

    def run(self, info):
        routes = {}
        for fmt in info.get("requested_formats") or [info]:
            if choices := _routes(fmt):
                routes[Request(choices[0]).url] = choices
        if self._original_open is None:
            self._original_open = self._downloader.urlopen
        self._downloader.urlopen = _with_failover(self._original_open, routes) if routes else self._original_open
        return [], info


def _with_failover(open_request, routes):
    positions = dict.fromkeys(routes, 0)

    def open_media(request):
        if not isinstance(request, Request) or request.method != "GET" or request.url not in routes:
            return open_request(request)
        key = request.url
        choices = routes[key]
        index = positions[key]

        def advance():
            positions[key] = (index + 1) % len(choices)

        if index:
            request = request.copy()
            request.url = choices[index]
            for header in ("Host", "Authorization", "Cookie"):
                request.headers.pop(header, None)
        try:
            return _Response(open_request(request), advance)
        except (CertificateVerifyError, ProxyError):
            raise
        except HTTPError as exc:
            if 500 <= exc.status < 600:
                advance()
            raise
        except TransportError:
            advance()
            raise

    return open_media
