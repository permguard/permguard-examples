# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""Mutual TLS between workloads, with the X.509 SVIDs the SPIRE Agent hands out.

A workload asks the Workload API for its SVID and the trust domain's bundle, and keeps both current
as SPIRE rotates them. Its TLS contexts present the SVID and accept a peer whose certificate chains
to the bundle; who the peer is, is its SPIFFE ID, read from the URI SAN of its certificate.
"""

from __future__ import annotations

import logging
import os
import ssl
import tempfile
import threading
import time
import warnings
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

# The `spiffe` package imports cryptography's DSA type, which cryptography flags as deprecated on
# import. Nothing here uses DSA; the warning is noise in the example's logs.
warnings.filterwarnings("ignore", message="DSA is deprecated")

from spiffe import X509Source  # noqa: E402

log = logging.getLogger("spiffe")

DEFAULT_SOCKET = "unix:///run/spire/sockets/agent.sock"


def spiffe_id_of(certificate_der: bytes | None) -> str | None:
    """The SPIFFE ID a certificate carries: its one `spiffe://` URI SAN."""
    if not certificate_der:
        return None
    certificate = x509.load_der_x509_certificate(certificate_der)
    try:
        names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return None
    uris = [uri for uri in names.get_values_for_type(x509.UniformResourceIdentifier) if uri.startswith("spiffe://")]
    return uris[0] if len(uris) == 1 else None


def peer_spiffe_id(connection: ssl.SSLSocket) -> str | None:
    return spiffe_id_of(connection.getpeercert(binary_form=True))


class Workload:
    """This workload's SPIFFE identity, and the TLS contexts built on it."""

    def __init__(self, socket_path: str | None = None, timeout_seconds: float = 120.0) -> None:
        self._socket = socket_path or os.environ.get("SPIFFE_ENDPOINT_SOCKET", DEFAULT_SOCKET)
        self._source = self._connect(timeout_seconds)
        self._lock = threading.Lock()
        self._contexts: list[ssl.SSLContext] = []
        # The SVID and the bundle as files: Python's ssl module loads key material from files only.
        # A directory only this process's user can read.
        self._dir = Path(tempfile.mkdtemp(prefix="svid-"))
        os.chmod(self._dir, 0o700)
        self._write()
        self._source.subscribe_for_updates(self._rotated)

    def _connect(self, timeout_seconds: float) -> X509Source:
        """Waits for the Workload API to hand this workload an SVID: the agent answers once it has
        attested itself and received this workload's registration entry."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                return X509Source(socket_path=self._socket, timeout_in_seconds=10)
            except Exception as error:  # the library raises several types while the agent warms up
                if time.monotonic() >= deadline:
                    raise
                log.info("waiting for an SVID from %s: %s", self._socket, error)
                time.sleep(2)

    @property
    def spiffe_id(self) -> str:
        return str(self._source.get_x509_context().default_svid.spiffe_id)

    @property
    def trust_domain(self) -> str:
        return str(self._source.get_x509_context().default_svid.spiffe_id.trust_domain)

    @property
    def expires_at(self) -> str:
        return self._source.get_x509_context().default_svid.leaf.not_valid_after_utc.isoformat()

    def _paths(self) -> tuple[Path, Path, Path]:
        return self._dir / "svid.pem", self._dir / "svid.key", self._dir / "bundle.pem"

    def _write(self) -> None:
        context = self._source.get_x509_context()
        svid = context.default_svid
        chain, key, bundle = self._paths()
        svid.save(chain, key, Encoding.PEM)
        trust_bundle = context.x509_bundle_set.get_bundle_for_trust_domain(svid.spiffe_id.trust_domain)
        trust_bundle.save(bundle, Encoding.PEM)
        os.chmod(key, 0o600)

    def _load(self, context: ssl.SSLContext) -> None:
        chain, key, bundle = self._paths()
        context.load_cert_chain(chain, key)
        context.load_verify_locations(cafile=bundle)

    def _rotated(self) -> None:
        """SPIRE rotated the SVID or the bundle: every context takes the new one for its next
        handshake."""
        with self._lock:
            self._write()
            for context in self._contexts:
                self._load(context)
        log.info("SVID rotated: %s until %s", self.spiffe_id, self.expires_at)

    def _context(self, purpose: int) -> ssl.SSLContext:
        context = ssl.SSLContext(purpose)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.verify_mode = ssl.CERT_REQUIRED
        # An SVID names a workload by its SPIFFE ID, not by a host name: the peer is checked by the
        # ID it presents, after the handshake.
        context.check_hostname = False
        with self._lock:
            self._load(context)
            self._contexts.append(context)
        return context

    def server_context(self) -> ssl.SSLContext:
        """A server that asks every client for its SVID."""
        return self._context(ssl.PROTOCOL_TLS_SERVER)

    def client_context(self) -> ssl.SSLContext:
        """A client that presents its SVID and checks the server's."""
        return self._context(ssl.PROTOCOL_TLS_CLIENT)

    def close(self) -> None:
        self._source.close()
