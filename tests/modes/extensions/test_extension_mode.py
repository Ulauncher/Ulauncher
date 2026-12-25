from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, call

from pytest_mock import MockerFixture

from ulauncher.internals import effects
from ulauncher.internals.query import Query
from ulauncher.internals.result import Result
from ulauncher.modes.extensions.extension_record import ExtensionRecord
from ulauncher.utils.settings import Settings

if TYPE_CHECKING:
    from ulauncher.modes.extensions.extension_mode import ExtensionMode


def _make_mode() -> tuple[ExtensionMode, MagicMock]:
    from ulauncher.modes.extensions import extension_mode

    service = MagicMock()
    return extension_mode.ExtensionMode(service), service


def test_handle_query__transitioning_extension_waits(mocker: MockerFixture) -> None:
    from ulauncher.modes.extensions import extension_mode

    mode, service = _make_mode()
    mode._trigger_cache = {"kw": ("trigger1", "test.ext")}
    ext = SimpleNamespace(id="test.ext")
    service.get.return_value = ext
    service.is_running.return_value = False
    timer = mocker.patch.object(extension_mode.scheduling, "timer", return_value=MagicMock())
    callback = MagicMock()

    mode.handle_query(Query("kw", "arg"), callback)

    callback.assert_not_called()
    timer.assert_called_once()
    assert mode._active_ext is ext


def test_handle_query__loading_timeout_shows_empty(mocker: MockerFixture) -> None:
    from ulauncher.modes.extensions import extension_mode

    mode, service = _make_mode()
    mode._trigger_cache = {"kw": ("trigger1", "test.ext")}
    ext = SimpleNamespace(id="test.ext")
    service.get.return_value = ext
    service.is_running.return_value = False
    timer = mocker.patch.object(extension_mode.scheduling, "timer", return_value=MagicMock())
    callback = MagicMock()

    mode.handle_query(Query("kw", "arg"), callback)
    timer.call_args.args[1]()  # fire the captured loading-timeout callback

    callback.assert_called_once_with(effects.render_results([]))
    assert mode._loading_timer is None


def test_handle_query__unknown_keyword_shows_message() -> None:
    mode, service = _make_mode()
    service.iterate.return_value = iter([])
    service.get.return_value = None
    callback = MagicMock()

    mode.handle_query(Query("kw", "arg"), callback)

    callback.assert_called_once()
    (effect,) = callback.call_args.args
    assert [r.name for r in effect["results"]] == ["Extension not available"]


def test_errored__while_loading_shows_failure(mocker: MockerFixture) -> None:
    mode, _service = _make_mode()
    mode._active_ext = _make_active_ext("test.ext")
    failure = Result(name="failed")
    mocker.patch.object(mode, "_loading_failed_result", return_value=failure)
    timer = MagicMock()
    mode._loading_timer = timer
    callback = MagicMock()
    mode._pending_callback = callback

    mode.errored("test.ext")

    callback.assert_called_once_with(effects.render_results([failure]))
    timer.cancel.assert_called_once()
    assert mode._loading_timer is None


def test_errored__while_not_loading_drops_pending_callback() -> None:
    mode, _service = _make_mode()
    mode._active_ext = _make_active_ext("test.ext")
    callback = MagicMock()
    mode._pending_callback = callback

    mode.errored("test.ext")

    callback.assert_not_called()
    assert mode._pending_callback is None


def test_errored__ignores_other_extensions() -> None:
    mode, _service = _make_mode()
    mode._active_ext = _make_active_ext("test.ext")
    timer = MagicMock()
    mode._loading_timer = timer
    callback = MagicMock()
    mode._pending_callback = callback

    mode.errored("other.ext")

    callback.assert_not_called()
    timer.cancel.assert_not_called()
    assert mode._loading_timer is timer


def _make_active_ext(ext_id: str) -> ExtensionRecord:
    ext = object.__new__(ExtensionRecord)
    ext.id = ext_id
    return ext


def test_started__reruns_query_for_active_extension(mocker: MockerFixture) -> None:
    from ulauncher.modes.extensions import extension_mode

    mode, _service = _make_mode()
    mode._active_ext = _make_active_ext("test.ext")
    mocker.patch.object(extension_mode.scheduling, "run_when_idle", side_effect=lambda func: func())
    emit = mocker.patch.object(extension_mode.events, "emit")

    mode.started("test.ext")

    emit.assert_called_once_with("app:reload_query")


def test_started__ignores_other_extensions(mocker: MockerFixture) -> None:
    from ulauncher.modes.extensions import extension_mode

    mode, _service = _make_mode()
    mode._active_ext = _make_active_ext("test.ext")
    run_when_idle = mocker.patch.object(extension_mode.scheduling, "run_when_idle")

    mode.started("other.ext")

    run_when_idle.assert_not_called()


def test_handle_response__streamed_batches_keep_callback_until_final() -> None:
    mode, _service = _make_mode()
    callback = MagicMock()
    mode._pending_callback = callback

    non_final = effects.render_results([], append=True, final=False)
    mode._handle_response({"effect": non_final})
    assert mode._pending_callback is callback, "a non-final batch must keep the callback alive"

    final = effects.render_results([], append=True, final=True)
    mode._handle_response({"effect": final})
    assert mode._pending_callback is None, "the final batch clears the callback"

    assert callback.call_args_list == [call(non_final), call(final)]


def test_rehydrate_results__stops_at_the_number_of_shown_results(mocker: MockerFixture) -> None:
    from ulauncher.modes.extensions import extension_mode

    mocker.patch.object(extension_mode.Settings, "load", return_value=Settings(jump_keys="abc"))
    mode, _service = _make_mode()
    raw_results: list[Any] = ["malformed", *({"name": str(i)} for i in range(10))]

    effect = mode._rehydrate_results(MagicMock(), effects.render_results(raw_results))

    assert effect["type"] == effects.EffectType.RENDER_RESULTS
    assert [result.name for result in effect["results"]] == ["0", "1", "2"]
