"""One place for how study-kit talks to the internet.

Python programs packaged as an app (the macOS .app, the Windows .exe) carry their own copy
of OpenSSL and, on a Mac, no list of trusted certificate authorities, so every https address
can fail with "certificate verify failed" even though a browser opens it fine. The `certifi`
package ships that list; it is used here when present.
"""

import socket
import ssl
import urllib.error
import urllib.request


def ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 - fall back to the system list
        return ssl.create_default_context()


def urlopen(request, timeout):
    return urllib.request.urlopen(request, timeout=timeout, context=ssl_context())


def build_opener(*handlers):
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl_context()), *handlers)


def reason(error: BaseException) -> str:
    """Why a request failed, in a few plain words (to show next to 'Could not reach')."""
    cause = getattr(error, "reason", error)
    text = str(cause)
    if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in text:
        return "the site's security certificate was not accepted on this computer"
    if isinstance(cause, socket.gaierror):
        return "the address was not found (check the spelling and your internet)"
    if isinstance(cause, (TimeoutError, socket.timeout)):
        return "the site did not answer in time"
    if isinstance(cause, ConnectionRefusedError):
        return "the site refused the connection"
    return text[:120] or type(cause).__name__
