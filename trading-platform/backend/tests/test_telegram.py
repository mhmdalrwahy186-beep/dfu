"""Telegram buttons and commands, with the Telegram Bot API mocked (respx)."""
import json

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.db import session_scope
from app.models import Position, TradeProposal
from app.services import state
from tests.test_pipeline_proof import build, rt  # noqa: F401  (fixture re-use)

TOKEN, CHAT = "123:TEST", "555"


@pytest.fixture
def tg(rt, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rt.settings, "telegram_bot_token", TOKEN)
    monkeypatch.setattr(rt.settings, "telegram_chat_id", CHAT)
    state.set_state("execution", {"venue": "internal_paper", "mode": "manual"})
    with respx.mock(assert_all_called=False) as mock:
        calls = []
        updates = {"result": []}

        def handler(request):
            method = request.url.path.rsplit("/", 1)[-1]
            if request.headers.get("content-type", "").startswith("multipart/"):
                body = {"multipart": request.content.decode("latin-1")}
            else:
                body = json.loads(request.content or b"{}")
            calls.append((method, body))
            if method == "getUpdates":
                res, updates["result"] = updates["result"], []
                return httpx.Response(200, json={"ok": True, "result": res})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})

        mock.route(host="api.telegram.org").mock(side_effect=handler)
        yield {"rt": rt, "calls": calls, "updates": updates}


def sent(calls, method):
    return [b for m, b in calls if m == method]


def texts(calls) -> list[str]:
    """Every text the user sees: messages and photo captions (decoded from multipart)."""
    out = []
    for m, b in calls:
        if m == "sendMessage":
            out.append(b.get("text", ""))
        elif m == "sendPhoto" and "multipart" in b:
            raw = b["multipart"].encode("latin-1").decode("utf-8", "ignore")
            if 'name="caption"' in raw:
                out.append(raw.split('name="caption"', 1)[1].split("\r\n--", 1)[0])
    return out


async def pending_signal(t):
    prop, ctx = await build(t["rt"])
    res = await t["rt"].orchestrator.evaluate(prop, ctx)
    assert res["final_decision"] == "TRADE" and res["report"]["execution"]["awaiting_manual"]
    return prop


def press(t, pid, action="x", chat=CHAT):
    t["updates"]["result"] = [{"update_id": 10, "callback_query": {
        "id": "cb1", "data": f"{action}:{pid}", "from": {"id": 42}, "message": {"message_id": 77, "chat": {"id": int(chat)}}}}]


async def test_signal_message_has_execute_and_dismiss_buttons(tg):
    prop = await pending_signal(tg)
    msgs = [b for b in sent(tg["calls"], "sendMessage") if "reply_markup" in b]
    assert msgs, tg["calls"]
    kb = msgs[0]["reply_markup"]["inline_keyboard"][0]
    assert [b["callback_data"] for b in kb] == [f"x:{prop.id}", f"d:{prop.id}"]
    assert msgs[0]["chat_id"] == CHAT and msgs[0]["parse_mode"] == "HTML"


async def test_execute_button_runs_trade_and_removes_buttons(tg):
    prop = await pending_signal(tg)
    press(tg, prop.id)
    assert await tg["rt"].telegram.poll_once() == 1
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "executed"
        assert s.scalar(select(func.count()).select_from(Position)) == 1
    assert sent(tg["calls"], "editMessageReplyMarkup")
    assert state.get_state("telegram")["offset"] == 11
    # pressing again is refused (already executed)
    press(tg, prop.id)
    await tg["rt"].telegram.poll_once()
    assert "no longer pending" in sent(tg["calls"], "answerCallbackQuery")[-1]["text"]
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(Position)) == 1


async def test_dismiss_button(tg):
    prop = await pending_signal(tg)
    press(tg, prop.id, "d")
    await tg["rt"].telegram.poll_once()
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "dismissed"
        assert s.scalar(select(func.count()).select_from(Position)) == 0


async def test_other_chats_cannot_act(tg):
    prop = await pending_signal(tg)
    press(tg, prop.id, "x", chat="999")
    await tg["rt"].telegram.poll_once()
    assert sent(tg["calls"], "answerCallbackQuery")[-1]["text"] == "Not authorized"
    with session_scope() as s:
        assert s.get(TradeProposal, prop.id).status == "awaiting_manual"
    tg["updates"]["result"] = [{"update_id": 20, "message": {"chat": {"id": 999}, "from": {"id": 1}, "text": "/stop"}}]
    await tg["rt"].telegram.poll_once()
    assert not state.kill_switch_active()


async def test_stop_and_status_commands(tg):
    tg["updates"]["result"] = [{"update_id": 30, "message": {"chat": {"id": int(CHAT)}, "from": {"id": 42}, "text": "/status"}}]
    await tg["rt"].telegram.poll_once()
    assert "VX Trading" in sent(tg["calls"], "sendMessage")[-1]["text"]
    tg["updates"]["result"] = [{"update_id": 31, "message": {"chat": {"id": int(CHAT)}, "from": {"id": 42}, "text": "/stop"}}]
    await tg["rt"].telegram.poll_once()
    assert state.kill_switch_active()


async def test_network_failure_does_not_crash(rt, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rt.settings, "telegram_bot_token", TOKEN)
    monkeypatch.setattr(rt.settings, "telegram_chat_id", CHAT)
    with respx.mock() as mock:
        mock.route(host="api.telegram.org").mock(side_effect=httpx.ConnectError("down"))
        assert await rt.telegram.poll_once() == 0
        assert rt.telegram.last_error
