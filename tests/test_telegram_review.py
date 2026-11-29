"""tools/telegram_review.py without Telegram: a fake transport takes what the bot would send."""
import datetime as dt
import json
import math
import shutil

import pytest

from ssp import java_protocol, outputs
from ssp.record import LadderRecord, load_records
from tools import telegram_review as tr

CHAT = "4242"
NOW = dt.datetime(2026, 11, 29, 11, 5)
TODAY = dt.date(2026, 11, 29)


class FakeTelegram:
    def __init__(self):
        self.sent, self.callback_fails = [], False

    def send_message(self, chat, text, buttons=None):
        self.sent.append(("message", str(chat), text, buttons))

    def send_photo(self, chat, photo, caption, buttons=None):
        self.sent.append(("photo", str(chat), caption, buttons, photo))

    def send_document(self, chat, document, caption):
        self.sent.append(("document", str(chat), caption, None, document))

    def answer_callback(self, callback_id):
        if self.callback_fails:
            raise RuntimeError("Telegram answerCallbackQuery failed (HTTP 400: query is too old)")


class FakeMover:
    def __init__(self, answer="on the way"):
        self.goals, self.answer = [], answer

    def go(self, x, y, yaw, say):
        self.goals.append((x, y, yaw))
        say(self.answer)


def run_folder(tmp_path, verdict="PLEASE_CHECK", position=(2.0, 0.0)):
    """A walk-by output folder with one ladder, written by hand (no Java)."""
    folder = tmp_path / "run" / "ladder_01"
    (folder / "photos").mkdir(parents=True)
    (folder / "photos" / "full.jpg").write_bytes(b"jpg")
    rec = {"ladder_id": "L3", "verdict": verdict, "position_map": list(position), "photos": ["full.jpg"],
           "location": "Halle 3", "inspected_on": "2026-11-29", "remarks": ["robot remark"]}
    (folder / "records.json").write_text(json.dumps([rec]))
    (folder / "ladder_L3.json").write_text(json.dumps(rec))
    (folder / "results.json").write_text(json.dumps({"ladders": [{"reasons": [{"text": "Z3.2 Raster leer"}], "issues": [],
                                                                  "open_items": [{"text": "a"}, {"text": "b"}]}]}))
    (tmp_path / "run" / "walkby.json").write_text(json.dumps({"ladders": [
        {"number": 1, "folder": "somewhere/ladder_01", "ladder_id": "L3", "verdict": verdict, "full_view": {"photo": "full.jpg"}}]}))
    return tmp_path / "run"


def bot_for(run, mover=None, form=None):
    tg = FakeTelegram()
    fake_form = lambda ladder, o: (ladder.folder / "form.pdf", o["robot_verdict"])  # noqa: E731
    return tr.Bot(tg, CHAT, run, mover or FakeMover(), clock=lambda: NOW, form=form or fake_form), tg


def press(data, chat=CHAT, name="Mara"):
    return {"update_id": 1, "callback_query": {"id": "c1", "data": data, "from": {"first_name": name},
                                               "message": {"chat": {"id": int(chat)}}}}


def test_start_lists_the_ladders_and_a_ladder_shows_photo_verdict_reasons_and_four_buttons(tmp_path):
    bot, tg = bot_for(run_folder(tmp_path))
    bot.handle({"update_id": 1, "message": {"chat": {"id": int(CHAT)}, "text": "/start"}})
    kind, _, text, buttons = tg.sent[-1]
    assert kind == "message" and "1 ladder records" in text
    assert buttons == [[("L3: PLEASE CHECK", "lad:1")]]

    bot.handle(press("lad:1"))
    kind, _, caption, buttons, photo = tg.sent[-1]
    assert kind == "photo" and photo.name == "full.jpg"
    assert "Verdict: PLEASE CHECK" in caption and "Z3.2 Raster leer" in caption and "2 checklist rows not checked" in caption
    assert [t for row in buttons for t, _ in row] == ["Send robot there", "OK", "NOT OK", "Back"]

    bot.handle(press("list"))                                   # "Back"
    assert tg.sent[-1][3] == [[("L3: PLEASE CHECK", "lad:1")]]


def test_send_robot_there_gives_the_pose_one_and_a_half_metres_in_front_facing_the_ladder(tmp_path):
    mover = FakeMover("refused by the planner: not in a free map cell: an obstacle")
    bot, tg = bot_for(run_folder(tmp_path, position=(2.0, 0.0)), mover)
    bot.handle(press("go:1"))
    (x, y, yaw), = mover.goals
    assert (round(x, 3), round(y, 3)) == (0.5, 0.0) and abs(yaw) < 1e-9          # at 0.5 m, looking along +x at the ladder
    assert "refused by the planner" in tg.sent[-1][2]
    x, y, yaw = tr.approach_pose((0.0, 3.0))
    assert round(math.hypot(x - 0.0, y - 3.0), 6) == tr.APPROACH_M and round(math.degrees(yaw)) == 90


def test_without_sim_the_goal_is_only_printed(tmp_path, capsys):
    bot, tg = bot_for(run_folder(tmp_path), tr.NoMotion())
    bot.handle(press("go:1"))
    assert "robot motion disabled" in tg.sent[-1][2]
    assert "goal (not sent)" in capsys.readouterr().out


def test_override_is_written_down_and_the_robots_verdict_stays(tmp_path):
    run = run_folder(tmp_path)
    bot, tg = bot_for(run)
    bot.handle(press("ok:1"))
    over = json.loads((run / "ladder_01" / "override.json").read_text())
    assert over == [{"who": "Mara", "when": "2026-11-29T11:05:00", "robot_verdict": "PLEASE_CHECK",
                     "manager_verdict": "OK", "ladder_id": "L3"}]
    rec = json.loads((run / "ladder_01" / "records.json").read_text())[0]
    assert rec["verdict"] == "PLEASE_CHECK"                                       # the robot's verdict is not replaced
    assert rec["remarks"][0] == "robot remark"
    assert rec["remarks"][-1] == ("Ergebnis manuell durch die Bauleitung gesetzt: OK (Mara, 29.11.2026 11:05). "
                                  "Ergebnis des Roboters: Bitte prüfen.")
    assert json.loads((run / "ladder_01" / "ladder_L3.json").read_text())["remarks"][-1] == rec["remarks"][-1]
    kind, _, caption, _, document = tg.sent[-2]
    assert kind == "document" and document.name == "form.pdf"                     # only this ladder's form
    assert "set to OK by Mara" in caption and "robot's verdict was PLEASE CHECK" in caption

    bot.handle(press("nok:1", name="Paul"))                                       # a second override: both are kept
    over = json.loads((run / "ladder_01" / "override.json").read_text())
    assert [o["manager_verdict"] for o in over] == ["OK", "NOT_OK"] and over[1]["robot_verdict"] == "PLEASE_CHECK"
    bot.handle(press("list"))
    assert tg.sent[-1][3] == [[("L3: NOT OK (manager; robot: PLEASE CHECK)", "lad:1")]]


def test_a_foreign_chat_gets_no_answer_and_changes_nothing(tmp_path):
    run = run_folder(tmp_path)
    mover = FakeMover()
    bot, tg = bot_for(run, mover)
    bot.handle({"update_id": 1, "message": {"chat": {"id": 999}, "text": "/start"}})
    bot.handle(press("ok:1", chat="999"))
    bot.handle(press("go:1", chat="999"))
    assert tg.sent == [] and mover.goals == [] and bot.ignored == 3
    assert not (run / "ladder_01" / "override.json").exists()


def test_form_line_names_the_manager_and_the_robots_verdict():
    o = {"who": "Mara", "when": "2026-11-29T11:05:00", "robot_verdict": "PLEASE_CHECK", "manager_verdict": "NOT_OK"}
    line = tr.form_line(o)
    assert line == "Manuell gesetzt: Nicht OK | Roboter: Bitte prüfen"
    assert len(line) <= 49                                      # the form's field: longer text runs off the page


def test_env_file_is_read_with_and_without_export(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    (tmp_path / ".env").write_text("export TELEGRAM_BOT_TOKEN=abc\nTELEGRAM_CHAT_ID='7'\nOTHER=1\n")
    assert tr.read_env(tmp_path / ".env", ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")) == {"TELEGRAM_BOT_TOKEN": "abc", "TELEGRAM_CHAT_ID": "7"}


def java_ready() -> bool:
    try:
        java_protocol.find_jar()
    except Exception:
        return False
    return shutil.which("java") is not None


@pytest.mark.skipif(not java_ready(), reason="needs java and the protocol jar")
def test_the_regenerated_form_carries_both_verdicts(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    folder = tmp_path / "run" / "ladder_01"
    outputs.write_all([LadderRecord(ladder_id="L3", inventory_number="L3")], folder, TODAY, site="Halle 3")
    robot = load_records(str(folder / "records.json"))[0].verdict
    (tmp_path / "run" / "walkby.json").write_text(json.dumps({"ladders": [
        {"number": 1, "folder": "ladder_01", "ladder_id": "L3", "verdict": robot}]}))
    bot, tg = bot_for(tmp_path / "run", form=tr.regenerate_form)
    bot.handle(press("ok:1"))
    kind, _, caption, _, pdf = tg.sent[-2]
    assert kind == "document" and pdf.parent == folder / "review" / "pdf", tg.sent
    text = " ".join(page.extract_text() for page in pypdf.PdfReader(str(pdf)).pages)
    assert f"Manuell gesetzt: OK | Roboter: {tr.VERDICT_DE[robot]}" in text
    assert load_records(str(folder / "records.json"))[0].verdict == robot          # still loads, still the robot's verdict
    assert json.loads((folder / "review" / "results.json").read_text())["ladders"][0]["verdict"] == robot


def test_a_long_list_of_reasons_is_not_cut_the_photo_comes_first_and_the_text_with_the_buttons_after(tmp_path):
    run = run_folder(tmp_path)
    results = {"ladders": [{"reasons": [{"text": f"reason {i} " + "x" * 150} for i in range(8)], "issues": [], "open_items": []}]}
    (run / "ladder_01" / "results.json").write_text(json.dumps(results))
    bot, tg = bot_for(run)
    bot.handle(press("lad:1"))
    (kind1, _, caption, buttons1, _), (kind2, _, text, buttons2) = tg.sent[-2:]
    assert kind1 == "photo" and buttons1 is None and len(caption) < 100 and "PLEASE CHECK" in caption
    assert kind2 == "message" and "reason 7" in text and len(text) > tr.CAPTION_MAX
    assert [t for row in buttons2 for t, _ in row] == ["Send robot there", "OK", "NOT OK", "Back"]


def test_a_press_telegram_will_not_acknowledge_any_more_is_still_done(tmp_path, capsys):
    run = run_folder(tmp_path)
    bot, tg = bot_for(run)
    tg.callback_fails = True
    bot.handle(press("nok:1"))
    assert json.loads((run / "ladder_01" / "override.json").read_text())[0]["manager_verdict"] == "NOT_OK"
    assert "query is too old" in capsys.readouterr().out


def test_an_http_error_names_the_code_and_telegrams_words_but_never_the_token(monkeypatch):
    import io
    import urllib.error

    def refuse(request, timeout=None):
        body = io.BytesIO(json.dumps({"ok": False, "description": "Conflict: terminated by other getUpdates request"}).encode())
        raise urllib.error.HTTPError(request.full_url, 409, "Conflict", {}, body)

    monkeypatch.setattr(tr.urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError) as e:
        tr.Telegram("123:SECRET").get_updates(None, wait_s=0)
    said = str(e.value)
    assert "HTTP 409" in said and "terminated by other getUpdates request" in said and "only one telegram_review.py" in said
    assert "SECRET" not in said and "api.telegram.org" not in said
    assert e.value.__cause__ is None and e.value.__suppress_context__          # the traceback does not show the URL either
