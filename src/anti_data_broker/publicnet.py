"""Fetching only from the public internet: a page a broker names (or a broker added by hand) could point at this
computer, your home network or a cloud metadata address. Every connection goes to an address checked just before."""

import http.client
import ipaddress
import socket
import urllib.request


def public_addresses(host, port):
    """Where a name points, if every address it gives is on the public internet. A website chooses its own
    answer, and it could name this computer, your home network or a cloud's metadata address (169.254.169.254)."""
    found = [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not found or not all(ipaddress.ip_address(ip.split('%')[0]).is_global for ip in found):
        raise OSError(host + ' points to this computer, your own network or another address that is not a public website.')
    return found


class PublicOnly(http.client.HTTPSConnection):
    """A connection made only to an address that was just checked, so a name cannot give one answer to the check
    and another to the connection."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = self.connect_public

    def connect_public(self, address, *rest):
        if self._tunnel_host:  # through your own proxy, which looks the name up itself: the name must still be public
            public_addresses(self._tunnel_host, self._tunnel_port)
            return socket.create_connection(address, *rest)
        problem = OSError('No address for ' + str(address[0]))
        for ip in public_addresses(*address):
            try:
                return socket.create_connection((ip, address[1]), *rest)
            except OSError as failed:
                problem = failed
        raise problem


class PublicHTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(PublicOnly, req, context=self._context)
