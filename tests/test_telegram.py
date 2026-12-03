"""Pruebas unitarias para telegram_bot.py con aislamiento total de red, cuota y temporales."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import telegram_bot
from harness import check_destructive_guardrail, sanitize_gemini_text


def test_is_user_authorized_discovery_mode() -> None:
    assert telegram_bot.is_user_authorized(123456, None) == (False, "discovery")
    assert telegram_bot.is_user_authorized(123456, "") == (False, "discovery")
    assert telegram_bot.is_user_authorized(123456, "   ") == (False, "discovery")


def test_is_user_authorized_denied_mode() -> None:
    assert telegram_bot.is_user_authorized(999999, "123456") == (False, "denied")
    assert telegram_bot.is_user_authorized(123456, "no_numerico") == (False, "denied")
    assert telegram_bot.is_user_authorized(True, "1") == (False, "denied")


def test_is_user_authorized_authorized_mode() -> None:
    assert telegram_bot.is_user_authorized(123456, "123456") == (True, "authorized")
    assert telegram_bot.is_user_authorized(123456, " 123456 ") == (True, "authorized")


def test_check_access_discovery_and_denied_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _run() -> None:
        monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "")
        msg = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=778899),
            effective_message=msg,
            callback_query=None,
        )
        assert await telegram_bot._check_access(update) is False
        sent = msg.reply_text.call_args.args[0]
        assert "778899" in sent
        assert "TELEGRAM_ALLOWED_USER_ID=778899" in sent

        monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "111222")
        msg_denied = SimpleNamespace(reply_text=AsyncMock())
        update_denied = SimpleNamespace(
            effective_user=SimpleNamespace(id=778899),
            effective_message=msg_denied,
            callback_query=None,
        )
        assert await telegram_bot._check_access(update_denied) is False
        assert msg_denied.reply_text.call_args.args[0] == "Acceso denegado."

    asyncio.run(_run())


def test_telegram_sanitize_and_guardrail_integration(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = [
        {"type": "text", "text": "Resumen seguro del CV", "extras": {"signature": "sig-secret"}},
        {"type": "thinking", "text": "internal", "thought": True},
    ]
    assert sanitize_gemini_text(raw) == "Resumen seguro del CV"

    with pytest.raises(ValueError):
        check_destructive_guardrail("in:inbox")

    async def _run() -> None:
        monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "123456")
        msg = SimpleNamespace(text="*", reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=123456),
            effective_message=msg,
            callback_query=None,
        )
        ctx = SimpleNamespace(args=[])
        await telegram_bot.handle_text_message(update, ctx)
        reply = msg.reply_text.call_args.args[0]
        assert "bloqueada por seguridad" in reply.lower()

    asyncio.run(_run())


def test_voice_message_deletes_temp_file_in_finally(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    created_paths: list[Path] = []
    real_ntf = telegram_bot.tempfile.NamedTemporaryFile

    def fake_ntf(*args, **kwargs):
        kwargs["dir"] = str(tmp_path)
        f = real_ntf(*args, **kwargs)
        created_paths.append(Path(f.name))
        return f

    monkeypatch.setattr(telegram_bot.tempfile, "NamedTemporaryFile", fake_ntf)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "123456")
    monkeypatch.setenv("GEMINI_API_KEY", "")

    async def fake_download(custom_path: str) -> None:
        Path(custom_path).write_bytes(b"OggS-fake-audio")

    fake_tg_file = SimpleNamespace(download_to_drive=AsyncMock(side_effect=fake_download))
    fake_voice = SimpleNamespace(get_file=AsyncMock(return_value=fake_tg_file), mime_type="audio/ogg")
    msg = SimpleNamespace(
        caption="",
        voice=fake_voice,
        audio=None,
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=123456),
        effective_message=msg,
        callback_query=None,
    )
    ctx = SimpleNamespace(args=[])

    asyncio.run(telegram_bot.handle_voice_message(update, ctx))

    assert len(created_paths) == 1
    assert not created_paths[0].exists()
    assert "eliminada de forma segura" in msg.reply_text.call_args.args[0].lower()


def test_cmd_voz_deletes_temp_mp3_even_on_send_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "123456")
    temp_mp3 = tmp_path / "voz_test.mp3"

    async def fake_synth(text: str) -> str:
        temp_mp3.write_bytes(b"ID3-fake-mp3")
        return str(temp_mp3)

    monkeypatch.setattr(telegram_bot, "synthesize_voice_reply", fake_synth)

    msg = SimpleNamespace(
        reply_voice=AsyncMock(side_effect=RuntimeError("fallo simulado de red")),
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=123456),
        effective_message=msg,
        callback_query=None,
    )
    ctx = SimpleNamespace(args=["Hola", "prueba"])

    asyncio.run(telegram_bot.cmd_voz(update, ctx))

    assert not temp_mp3.exists()
    assert msg.reply_text.called


def test_main_without_token_exits_cleanly(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(telegram_bot, "load_env", lambda *a, **kw: None)

    rc = telegram_bot.main()
    captured = capsys.readouterr()
    assert rc == 0
    assert "BotFather" in captured.out
