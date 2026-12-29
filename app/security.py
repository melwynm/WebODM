from django.core.exceptions import SuspiciousFileOperation
from shlex import _find_unsafe
import os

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