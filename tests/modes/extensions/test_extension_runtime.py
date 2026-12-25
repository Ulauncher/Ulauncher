import logging
import signal
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest
from _pytest.logging import LogCaptureFixture
from pytest_mock import MockerFixture

from ulauncher.internals import log_wire
from ulauncher.modes.extensions.extension_runtime import ExtensionRuntime


class TestExtensionRuntime:
    @pytest.fixture(autouse=True)
    def subprocess_launcher(self, mocker: MockerFixture) -> MagicMock:
        return mocker.patch("ulauncher.modes.extensions.extension_runtime.Gio.SubprocessLauncher")

    @pytest.fixture(autouse=True)
    def data_input_stream(self, mocker: MockerFixture) -> MagicMock:
        stream_class = mocker.patch("ulauncher.modes.extensions.extension_runtime.Gio.DataInputStream")
        stream_class.new.side_effect = lambda _pipe: Mock()
        return stream_class

    @pytest.fixture(autouse=True)
    def message_socket(self, mocker: MockerFixture) -> MagicMock:
        mock_parent_sock = Mock()
        mock_child_sock = Mock()
        mock_child_sock.fileno.return_value = 1
        mock_parent_sock.fileno.return_value = 2
        return mocker.patch(
            "ulauncher.modes.extensions.extension_runtime.socket.socketpair",
            return_value=(mock_parent_sock, mock_child_sock),
        )

    @pytest.fixture(autouse=True)
    def message_socket_class(self, mocker: MockerFixture) -> MagicMock:
        return mocker.patch("ulauncher.modes.extensions.extension_runtime.SocketMsgController")

    @pytest.fixture
    def time(self, mocker: MockerFixture) -> MagicMock:
        return mocker.patch("ulauncher.modes.extensions.extension_runtime.time")

    @pytest.fixture
    def mock_timer(self, mocker: MockerFixture) -> MagicMock:
        """Mock the timer utility function used for scheduling delayed kills."""
        return mocker.patch("ulauncher.modes.extensions.extension_runtime.scheduling.timer")

    def test_run__basic_execution__is_called(self, subprocess_launcher: MagicMock) -> None:
        extid = "mock.test_run__basic_execution__is_called"

        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])

        subprocess_launcher.new.assert_called_once()
        runtime._subprocess.wait_async.assert_called_once()
        assert set(runtime._output_streams) == {"stdout", "stderr"}
        for stream in runtime._output_streams.values():
            stream.read_line_async.assert_called_once()

    def test_handle_output__stderr__records_last_error(self) -> None:
        test_output1 = "Test Output 1"
        test_output2 = "Test Output 2"
        extid = "mock.test_handle_output__stderr__records_last_error"
        mock_read_line_finish_utf8 = Mock()

        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])
        stream = runtime._output_streams["stderr"]
        stream.read_line_finish_utf8 = mock_read_line_finish_utf8
        reads_after_launch = stream.read_line_async.call_count

        mock_read_line_finish_utf8.return_value = (test_output1, len(test_output1))
        runtime.handle_output(stream, Mock(), "stderr")
        # Confirm the output is stored and read_line_async is called for the next
        # line.
        assert runtime._last_error == test_output1
        assert stream.read_line_async.call_count == reads_after_launch + 1

        mock_read_line_finish_utf8.return_value = (test_output2, len(test_output2))
        runtime.handle_output(stream, Mock(), "stderr")
        # The latest line should replace the previous line
        assert runtime._last_error == test_output2
        assert stream.read_line_async.call_count == reads_after_launch + 2

    def test_read_stdout_line__is_not_treated_as_an_error(self) -> None:
        extid = "mock.test_read_stdout_line__is_not_treated_as_an_error"

        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])
        stream = runtime._output_streams["stdout"]
        stream.read_line_finish_utf8 = Mock(return_value=("printed to stdout", 17))

        runtime.handle_output(stream, Mock(), "stdout")

        assert not runtime._last_error

    def test_emit_output__wire_encoded__restores_the_extensions_record(self, caplog: LogCaptureFixture) -> None:
        extid = "mock.test_emit_output"
        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])
        line = log_wire.WireFormatter().format(
            logging.LogRecord(extid, logging.WARNING, "/ext/main.py", 42, "line one\nline two", None, None, func="run")
        )

        with caplog.at_level(logging.DEBUG):
            message = runtime.emit_output(line, "stderr")

        assert message == "line one\nline two"
        record = caplog.records[-1]
        assert (record.name, record.levelno, record.funcName, record.lineno) == (extid, logging.WARNING, "run", 42)

    def test_emit_output__extensions_own_logger__is_nested_under_the_ext_id(self, caplog: LogCaptureFixture) -> None:
        extid = "mock.test_emit_output_nested"
        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])
        line = log_wire.WireFormatter().format(
            logging.LogRecord("__main__", logging.INFO, "/ext/main.py", 1, "hi", None, None, func="run")
        )

        with caplog.at_level(logging.DEBUG):
            runtime.emit_output(line, "stdout")

        assert caplog.records[-1].name == f"{extid}.__main__"

    def test_emit_output__extensions_sub_logger__keeps_its_name(self, caplog: LogCaptureFixture) -> None:
        extid = "mock.test_emit_output_sub_logger"
        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])
        line = log_wire.WireFormatter().format(
            logging.LogRecord(f"{extid}.sub", logging.INFO, "/ext/main.py", 1, "hi", None, None, func="run")
        )

        with caplog.at_level(logging.DEBUG):
            runtime.emit_output(line, "stdout")

        assert caplog.records[-1].name == f"{extid}.sub"

    def test_handle_exit__signaled(self, mock_timer: MagicMock) -> None:  # noqa: ARG002
        extid = "mock.test_handle_exit__signaled"
        exit_handler = Mock()

        runtime = ExtensionRuntime(extid, ["mock/path/to/ext"], None, exit_handler)
        runtime.stop()

        runtime.handle_exit(runtime._subprocess, Mock())
        exit_handler.assert_called_once_with("Stopped", "Extension was stopped by the user")

    def test_handle_exit__rapid_exit(self, time: MagicMock) -> None:
        extid = "mock.test_handle_exit__rapid_exit"
        curtime = 100.0
        starttime = curtime - 0.5
        time.return_value = starttime
        exit_handler = Mock()

        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"], None, exit_handler)
        runtime._subprocess.get_if_signaled.return_value = False
        runtime._subprocess.get_exit_status.return_value = 9
        time.return_value = curtime

        runtime.handle_exit(runtime._subprocess, Mock())
        exit_handler.assert_called_once_with("Terminated", "")

    def test_handle_exit(self, time: MagicMock) -> None:
        extid = "mock.test_handle_exit"
        exit_handler = Mock()
        curtime = 100.0
        starttime = curtime - 5
        time.return_value = starttime

        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"], None, exit_handler)
        runtime._subprocess.get_if_signaled.return_value = False
        runtime._subprocess.get_exit_status.return_value = 9
        time.return_value = curtime
        runtime.handle_exit(runtime._subprocess, Mock())
        exit_handler.assert_called_once_with("Exited", "")

    @pytest.mark.parametrize(
        ("stderr", "cause", "detail"),
        [
            ("ModuleNotFoundError: No module named 'requests'", "MissingModule", "requests"),
            (
                "ModuleNotFoundError: No module named 'ulauncher.foo'",
                "MissingInternals",
                "ModuleNotFoundError: No module named 'ulauncher.foo'",
            ),
            ("ModuleNotFoundError: no quoted module", "Exited", "ModuleNotFoundError: no quoted module"),
        ],
    )
    def test_handle_exit__module_not_found(self, time: MagicMock, stderr: str, cause: str, detail: str) -> None:
        exit_handler = Mock()
        time.return_value = 0.0
        runtime: Any = ExtensionRuntime("mock.test_exit_module", ["mock/path/to/ext"], None, exit_handler)
        runtime._last_error = stderr
        time.return_value = 100.0

        runtime.handle_exit(runtime._subprocess, Mock())

        exit_handler.assert_called_once_with(cause, detail)

    def test_stop(self, mock_timer: MagicMock) -> None:
        """Test that stop() closes the connection and schedules a kill timer."""
        extid = "mock.test_stop"
        exit_handler = Mock()
        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"], None, exit_handler)

        runtime._subprocess.get_identifier.return_value = "12345"
        runtime._msg_controller = Mock()
        runtime.stop()

        runtime._msg_controller.close.assert_called_once()
        mock_timer.assert_called_once_with(0.5, runtime._kill)

    def test_stop__already_reaped__reports_stopped(self) -> None:
        exit_handler = Mock()
        runtime: Any = ExtensionRuntime("mock.test_stop_reaped", ["mock/path/to/ext"], None, exit_handler)
        runtime._subprocess.get_identifier.return_value = None

        runtime.stop()
        runtime.handle_exit(runtime._subprocess, Mock())

        exit_handler.assert_called_once_with("Stopped", "Extension was stopped by the user")

    def test_kill__sends_sigkill(self) -> None:
        """Test that _kill() sends SIGKILL if the process is still running."""

        extid = "mock.test_kill__sends_sigkill"
        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])

        runtime._subprocess.get_identifier.return_value = "12345"  # still running
        runtime._kill()

        runtime._subprocess.send_signal.assert_called_once_with(signal.SIGKILL)

    def test_kill__noop_when_already_reaped(self) -> None:
        """_kill() must not signal once the process has been reaped (get_identifier() is None)."""
        extid = "mock.test_kill__noop_when_already_reaped"
        runtime: Any = ExtensionRuntime(extid, ["mock/path/to/ext"])

        runtime._subprocess.get_identifier.return_value = None
        runtime._kill()

        runtime._subprocess.send_signal.assert_not_called()
