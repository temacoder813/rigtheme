"""HTTPS that works on a PC fresh out of the box.

Python checks a website's certificate against the root certificates ALREADY in the Windows store. A new Windows
holds only a handful: it fetches each of the others from Microsoft the first time Windows itself meets a site
that needs it. A program that only ever asks through Python therefore fails on a new PC with
CERTIFICATE_VERIFY_FAILED, and keeps failing (2026-12-14, the Cougar bench PC fresh from the image: no weather
for 80 minutes; the same would have stopped the update check, whose host needs a different root).

So, on that one error, `learn_root` hands the site's certificates to Windows and asks it to build the chain,
which is what makes Windows fetch a missing root, and the request is tried once more. Nothing is trusted that
Windows does not trust: the second try is checked exactly like the first.

Every request also reads the store anew. urllib's own default opener reads it once per process, so a root that
arrives later was never seen by the always-on agent.
"""
from __future__ import annotations

import http.client
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request

LEARNED: list[str] = []          # hosts Windows was asked about, for the log and the tests


def _trace(msg: str) -> None:
    if os.environ.get("RIGTHEME_NET_TRACE"):
        print("net: " + msg, file=sys.stderr, flush=True)


def _served(host: str, port: int, timeout: float) -> list[bytes]:
    """The certificates the site sends (its own first), unchecked: they are only handed to Windows to judge."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout) as raw, ctx.wrap_socket(raw, server_hostname=host) as tls:
        out = [tls.getpeercert(True)]
        try:                                      # the rest of what it sent; Windows can also fetch these itself
            obj = getattr(tls, "_sslobj", None)
            for c in (obj.get_unverified_chain() if obj is not None else [])[1:]:
                der = c.public_bytes(2)           # 2 = DER (_ssl.ENCODING_DER)
                if isinstance(der, bytes):
                    out.append(der)
        except Exception:
            pass
        return [c for c in out if c]


def _windows_accepts(certs: list[bytes]) -> bool:
    """Ask Windows to build the chain for certs[0]. Building it is what installs a missing root."""
    import ctypes
    from ctypes import wintypes
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    enc = 0x1 | 0x10000                           # X509_ASN_ENCODING | PKCS_7_ASN_ENCODING

    class Para(ctypes.Structure):                 # CERT_CHAIN_PARA, the part every Windows knows
        _fields_ = [("cbSize", wintypes.DWORD), ("dwType", wintypes.DWORD),
                    ("cUsageIdentifier", wintypes.DWORD), ("rgpszUsageIdentifier", ctypes.c_void_p)]

    crypt32.CertOpenStore.restype = ctypes.c_void_p
    crypt32.CertOpenStore.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    crypt32.CertAddEncodedCertificateToStore.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_char_p,
                                                         wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    crypt32.CertGetCertificateChain.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                ctypes.POINTER(Para), wintypes.DWORD, ctypes.c_void_p,
                                                ctypes.POINTER(ctypes.c_void_p)]
    crypt32.CertFreeCertificateChain.argtypes = [ctypes.c_void_p]
    crypt32.CertFreeCertificateContext.argtypes = [ctypes.c_void_p]
    crypt32.CertCloseStore.argtypes = [ctypes.c_void_p, wintypes.DWORD]

    store = crypt32.CertOpenStore(ctypes.c_void_p(2), 0, None, 0, None)     # 2 = a store in memory
    if not store:
        return False
    leaf = ctypes.c_void_p()
    chain = ctypes.c_void_p()
    try:
        for i, der in enumerate(certs):
            got = ctypes.c_void_p()
            if crypt32.CertAddEncodedCertificateToStore(store, enc, der, len(der), 4, ctypes.byref(got)):   # 4 = always
                if i == 0:
                    leaf = got
                else:
                    crypt32.CertFreeCertificateContext(got)
        if not leaf:
            return False
        para = Para(cbSize=ctypes.sizeof(Para))
        if not crypt32.CertGetCertificateChain(None, leaf, None, store, ctypes.byref(para), 0, None, ctypes.byref(chain)):
            return False
        # CERT_CHAIN_CONTEXT begins: cbSize, TrustStatus.dwErrorStatus, TrustStatus.dwInfoStatus
        error = (wintypes.DWORD * 3).from_address(chain.value)[1]
        return error == 0
    finally:
        if chain:
            crypt32.CertFreeCertificateChain(chain)
        if leaf:
            crypt32.CertFreeCertificateContext(leaf)
        crypt32.CertCloseStore(store, 0)


def learn_root(host: str, timeout: float = 10.0) -> bool:
    """Have Windows fetch the root certificate `host` needs. True when Windows now trusts the site's chain."""
    if sys.platform != "win32":
        return False
    name, _, port = host.partition(":")
    try:
        ok = _windows_accepts(_served(name, int(port or 443), timeout))
    except Exception as e:
        _trace(f"could not ask Windows about {name} ({type(e).__name__})")
        return False
    LEARNED.append(name)
    _trace(f"asked Windows to build the certificate chain of {name}: {'trusted' if ok else 'not trusted'}")
    return ok


class Https(urllib.request.HTTPSHandler):
    """Checks every site against the Windows store as it is now, and lets Windows fetch a missing root once."""

    def https_open(self, req):
        try:
            return self.do_open(http.client.HTTPSConnection, req, context=ssl.create_default_context())
        except urllib.error.URLError as e:
            if not isinstance(e.reason, ssl.SSLCertVerificationError) or not learn_root(req.host):
                raise
        return self.do_open(http.client.HTTPSConnection, req, context=ssl.create_default_context())


def opener(*handlers) -> urllib.request.OpenerDirector:
    """An opener to use in place of urllib.request.urlopen / build_opener."""
    return urllib.request.build_opener(Https(), *handlers)
