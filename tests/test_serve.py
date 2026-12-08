"""Tests for the serve command's check for a server that is already running."""
import socket
import unittest
from argparse import Namespace
from unittest import mock

from otm import cli


class ServePortTests(unittest.TestCase):
    def test_port_in_use_is_detected(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            self.assertTrue(cli._is_port_in_use("127.0.0.1", port))

    def test_free_port_is_not_in_use(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.assertFalse(cli._is_port_in_use("127.0.0.1", port))

    def test_serve_refuses_to_start_when_port_in_use(self) -> None:
        with mock.patch.object(cli, "_is_port_in_use", return_value=True):
            with self.assertLogs(cli.logger, level="ERROR"):
                self.assertEqual(cli._run_serve(Namespace()), 1)


if __name__ == "__main__":
    unittest.main()
