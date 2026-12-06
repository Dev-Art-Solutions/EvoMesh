"""Found 2026-12-06, asking for five physical therapy leads in Hoboken:
lead-researcher read each clinic's Google Maps phone four times over, then
answered with five other numbers and two emails no tool ever returned. The
names, sites and review counts were right, so nothing about the answer looked
wrong -- and the phone numbers were the reason the list was asked for."""

from __future__ import annotations

from pathlib import Path

from evomesh.harness import build_runner, unseen_contacts
from evomesh.models import ChatTurn, MockProvider, ToolCall

LEADS = (
    '{"name":"Exchange Physical Therapy",'
    '"contacts":[{"type":"phone","normalized":"+12015330000"}]}\n'
    '{"name":"Pursue PT","emails":["info@pursueptnow.com"]}\n'
)


def test_an_observed_phone_matches_in_any_format() -> None:
    assert unseen_contacts("Exchange: (201) 533-0000, +1 201-533-0000", [LEADS]) == []
    assert unseen_contacts("Pursue: INFO@PursuePTnow.com", [LEADS]) == []


def test_a_phone_or_email_nobody_returned_is_named() -> None:
    answer = "Exchange: 551-652-0500, Pursue: info@pursuept.com, Exchange: 201-533-0000"
    assert unseen_contacts(answer, [LEADS]) == ["info@pursuept.com", "551-652-0500"]


def test_dates_zips_and_counts_are_not_phones() -> None:
    answer = "Done 2026-12-06 16:29, zip 07030, 365 reviews, 1,565 tests, v0.11.0"
    assert unseen_contacts(answer, ["nothing"]) == []


async def test_an_answer_with_unseen_contacts_is_sent_back_once(tmp_path: Path) -> None:
    (tmp_path / "leads.json").write_text(LEADS, encoding="utf-8")
    look = ChatTurn(tool_calls=[ToolCall(name="read", arguments={"path": "leads.json"})])
    invented = ChatTurn(text="Exchange Physical Therapy: 551-652-0500")
    fixed = ChatTurn(text="Exchange Physical Therapy: +1 201-533-0000")
    provider = MockProvider(turns=[look, invented, fixed])
    result = await build_runner(provider, tmp_path).run("five leads, with phones")
    assert result.answer == "Exchange Physical Therapy: +1 201-533-0000"
    told = [m for m in provider.chats[-1] if m.role == "user" and "no tool returned" in m.content]
    assert len(told) == 1 and "551-652-0500" in told[0].content


async def test_a_second_invention_is_flagged_not_hidden(tmp_path: Path) -> None:
    (tmp_path / "leads.json").write_text(LEADS, encoding="utf-8")
    look = ChatTurn(tool_calls=[ToolCall(name="read", arguments={"path": "leads.json"})])
    invented = ChatTurn(text="Exchange Physical Therapy: 551-652-0500")
    provider = MockProvider(turns=[look, invented, invented])
    result = await build_runner(provider, tmp_path).run("five leads, with phones")
    assert result.answer is not None
    assert result.answer.startswith("Exchange Physical Therapy: 551-652-0500")
    assert "[unverified: 551-652-0500" in result.answer


async def test_a_phone_given_in_the_task_counts_as_observed(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("x", encoding="utf-8")
    look = ChatTurn(tool_calls=[ToolCall(name="read", arguments={"path": "x.txt"})])
    provider = MockProvider(turns=[look, ChatTurn(text="Called 201-555-0101: no answer.")])
    result = await build_runner(provider, tmp_path).run("call +1 (201) 555-0101")
    assert result.answer == "Called 201-555-0101: no answer."
