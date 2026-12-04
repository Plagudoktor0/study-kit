import socket
import ssl
import urllib.error

from studykit import net


def test_context_trusts_something():
    assert isinstance(net.ssl_context(), ssl.SSLContext)


def test_reasons_are_plain_words():
    cert = urllib.error.URLError(ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED"))
    assert "certificate" in net.reason(cert)
    assert "not found" in net.reason(urllib.error.URLError(socket.gaierror(8, "nodename")))
    assert "in time" in net.reason(TimeoutError())
    assert "refused" in net.reason(ConnectionRefusedError())
