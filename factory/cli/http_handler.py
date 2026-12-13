"""Shared HTTP connection handling for the Hub and standalone board."""

from http.server import BaseHTTPRequestHandler


class FactoryRequestHandler(BaseHTTPRequestHandler):
    def handle_one_request(self) -> None:
        # A browser can drop even an idle connection before sending a request line.
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True
