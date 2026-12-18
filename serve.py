"""Bind only loopback and the operator's configured LAN address."""

import socket

import uvicorn

from app import LAN, PORT, app

if __name__ == "__main__":
    if not LAN.ip.is_private or LAN.network.prefixlen < 24 or LAN.version != 4:
        raise ValueError(
            "Choose a private IPv4 interface with a /24 or narrower subnet"
        )
    sockets = []
    for host in dict.fromkeys(["127.0.0.1", str(LAN.ip)]):
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, PORT))
        sockets.append(sock)
    uvicorn.Server(
        uvicorn.Config(app, proxy_headers=False, access_log=False, workers=1)
    ).run(sockets=sockets)
