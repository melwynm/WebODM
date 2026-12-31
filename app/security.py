from django.core.exceptions import SuspiciousFileOperation
from django.utils.crypto import constant_time_compare, salted_hmac
from shlex import _find_unsafe
from urllib.parse import urljoin, urlparse
import ipaddress
import os
import socket

import requests

def get_setup_code():
    """
    Proves that whoever creates the first administrator can also see the server's
    output. Derived from the secret key, so that all processes agree on it.
    """
    code = salted_hmac('app.security.setup_code', 'setup').hexdigest()[:12]
    return '-'.join([code[:4], code[4:8], code[8:]])

def check_setup_code(code):
    normalize = lambda c: c.replace('-', '').replace(' ', '').lower()
    return constant_time_compare(normalize(code), normalize(get_setup_code()))

def check_import_url(url):
    """
    Refuses addresses that never host files to import, such as the metadata service of
    cloud providers (link-local), which hands out credentials. Private addresses are
    allowed, as people import from other servers of their network.
    """
    parts = urlparse(url)
    if parts.scheme not in ['http', 'https'] or not parts.hostname:
        raise SuspiciousFileOperation("{} is not a valid address".format(url))

    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, parts.port or parts.scheme, proto=socket.IPPROTO_TCP)}
    except (socket.gaierror, UnicodeError):
        return # Let the request report that the host cannot be found

    for address in addresses:
        ip = ipaddress.ip_address(address.split('%')[0])
        ip = getattr(ip, 'ipv4_mapped', None) or ip
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise SuspiciousFileOperation("{} is not allowed".format(parts.hostname))

def get_import_stream(url, max_redirects=5):
    """
    Like requests.get(url, stream=True), but checks the address of each redirect
    """
    for _ in range(max_redirects + 1):
        check_import_url(url)
        res = requests.get(url, stream=True, timeout=10, allow_redirects=False)
        if not res.is_redirect:
            return res
        url = urljoin(url, res.headers['location'])
        res.close()
    raise requests.exceptions.TooManyRedirects("Too many redirects")

def get_client_ip(request):
    """
    Address of the client. nginx overwrites X-Real-IP, so clients cannot forge it
    (they can add values to X-Forwarded-For).
    """
    if request is None:
        return ''
    return request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR') or ''

def path_traversal_check(unsafe_path, known_safe_path):
    known_safe_path = os.path.abspath(known_safe_path)
    unsafe_path = os.path.abspath(unsafe_path)

    if (os.path.commonpath([known_safe_path, unsafe_path]) != known_safe_path):
        raise SuspiciousFileOperation("{} is not safe".format(unsafe_path))

    # Passes the check
    return unsafe_path


def double_quote(s):
    """Return a shell-escaped version of the string *s*."""
    if not s:
        return '""'
    if _find_unsafe(s) is None:
        return s

    # use double quotes, and prefix double quotes with a \
    # the string $"b is then quoted as "$\"b"
    return '"' + s.replace('"', '\\\"') + '"'