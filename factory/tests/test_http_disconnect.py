from io import BytesIO
from unittest.mock import Mock

import pytest

from factory.cli.board_server import BoardRequestHandler
from factory.cli.launcher import LauncherRequestHandler


@pytest.fixture(params=[LauncherRequestHandler, BoardRequestHandler])
def handler(request):
    instance = request.param.__new__(request.param)
    instance.close_connection = False
    instance.rfile = Mock()
    instance.wfile = BytesIO()
    return instance


@pytest.mark.parametrize("error", [ConnectionAbortedError(10053, "aborted"), ConnectionResetError()])
def test_disconnect_before_request_line(handler, error):
    handler.rfile.readline.side_effect = error
    handler.handle_one_request()
    assert handler.close_connection
    assert handler.wfile.getvalue() == b""


def test_disconnect_during_response(handler):
    handler.rfile = BytesIO(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
    handler.do_GET = lambda: handler._send_json(200, {})
    handler.wfile = Mock()
    handler.wfile.write.side_effect = BrokenPipeError()
    handler.handle_one_request()
    handler.wfile.write.assert_called_once()
    assert handler.close_connection


def test_unrelated_io_failure_is_visible(handler):
    handler.rfile.readline.side_effect = OSError("unexpected I/O failure")
    with pytest.raises(OSError, match="unexpected I/O failure"):
        handler.handle_one_request()
