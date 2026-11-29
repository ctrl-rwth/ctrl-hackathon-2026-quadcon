#!/usr/bin/env python3
"""The site manager reviews the ladders of one walk-by from the phone and can override the verdict.

    python tools/telegram_review.py --records out/walkby/<run>            # no motion: a goal is only printed
    python tools/telegram_review.py --records out/walkby/<run> --sim      # goals go to tools/click_to_go_sim.sh

A Telegram bot with inline buttons (long polling, plain HTTPS, standard library only). Token and chat
id come from TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (environment, else the file .env of this
repository). Only that chat is answered; every other chat is ignored without a reply.

    /start or "Inspection"   the ladders of the run, one button each: id and current verdict
    a ladder                 its evidence photo, verdict and reasons; buttons:
      "Send robot there"     the approach pose (1.5 m from the ladder, facing it) as /goal_pose
      "OK" / "NOT OK"        the manager's verdict: written down, the form regenerated and sent
      "Back"                 the list again

ROBOT MOTION: this tool never talks to a real robot. With --sim it publishes on ROS_DOMAIN_ID 87 with
ROS_LOCALHOST_ONLY=1 (set here, whatever the shell says), where tools/click_to_go_sim.sh runs its
simulated robot. Without --sim the goal is printed and the bot says "robot motion disabled".

THE OVERRIDE: the robot's verdict is never changed or deleted. Written per ladder folder:
    override.json        every override: who, when, the robot's verdict, the manager's verdict
    records.json, ladder_*.json   one more line in "remarks" (no new field: ssp/record.py is unchanged)
    review/pdf/*.pdf     the form, written again by the Java protocol from the same input and the same
                         day: its result is still the robot's; the line "Standort/Abteilung" reads
                         "Manuell gesetzt: <manager's verdict> | Roboter: <robot's verdict>" (the field
                         is too short for more: who and when are in override.json and in the remarks).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ssp import java_protocol  # noqa: E402

APPROACH_M = 1.5            # the robot stops this far from the ladder (the task's number)
GOAL_ANSWER_S = 5.0         # the follower answers a goal at once; longer than this: it is not running. CONFIRM
ARRIVE_TIMEOUT_S = 120.0    # CONFIRM
SIM_DOMAIN = "87"           # tools/click_to_go_sim.sh
CAPTION_MAX = 1000          # Telegram cuts a photo's caption at 1024 characters
VERDICT_DE = {"OK": "OK", "NOT_OK": "Nicht OK", "PLEASE_CHECK": "Bitte prüfen"}
VERDICT_EN = {"OK": "OK", "NOT_OK": "NOT OK", "PLEASE_CHECK": "PLEASE CHECK"}


# ---------------------------------------------------------------- Telegram, plain HTTPS

class Telegram:
    """The few calls of the Bot API that are needed. The token never appears in a message or an error."""

    def __init__(self, token: str, poll_s: int = 25):
        self._token, self._base, self._poll = token, f"https://api.telegram.org/bot{token}/", poll_s

    def __repr__(self) -> str:
        return "Telegram(token=***)"

    def _call(self, method: str, fields: dict, file: tuple[str, Path] | None = None, timeout: float = 20.0):
        try:
            if file is None:
                req = urllib.request.Request(self._base + method, data=json.dumps(fields).encode(),
                                             headers={"Content-Type": "application/json"})
            else:
                boundary, parts = uuid.uuid4().hex, []
                for k, v in fields.items():
                    v = v if isinstance(v, str) else json.dumps(v)
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
                name, path = file
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{path.name}"\r\n'
                             f"Content-Type: application/octet-stream\r\n\r\n".encode() + path.read_bytes() + b"\r\n")
                parts.append(f"--{boundary}--\r\n".encode())
                req = urllib.request.Request(self._base + method, data=b"".join(parts),
                                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read()).get("result")
        except urllib.error.HTTPError as e:         # the URL contains the token: only the code and Telegram's own words go on
            try:
                said = str(json.loads(e.read()).get("description") or "").replace(self._token, "***")
            except Exception:
                said = ""
            hint = (". Another program reads this bot's updates: only one telegram_review.py per token may run"
                    if e.code == 409 else "")
            raise RuntimeError(f"Telegram {method} failed (HTTP {e.code}{': ' + said if said else ''}){hint}") from None
        except Exception as e:
            raise RuntimeError(f"Telegram {method} failed ({type(e).__name__})") from None

    @staticmethod
    def _markup(buttons) -> dict:
        return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]}

    def get_updates(self, offset: int | None, wait_s: int | None = None) -> list[dict]:
        """Long polling: waits up to wait_s (default: poll_s) for an update. wait_s=0 answers at once."""
        wait = self._poll if wait_s is None else wait_s
        fields = {"timeout": wait, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            fields["offset"] = offset
        return self._call("getUpdates", fields, timeout=wait + 10) or []

    def send_message(self, chat, text: str, buttons=None) -> None:
        fields = {"chat_id": chat, "text": text[:4000]}
        if buttons:
            fields["reply_markup"] = self._markup(buttons)
        self._call("sendMessage", fields)

    def send_photo(self, chat, photo: Path, caption: str, buttons=None) -> None:
        fields = {"chat_id": str(chat), "caption": caption[:1000]}
        if buttons:
            fields["reply_markup"] = self._markup(buttons)
        self._call("sendPhoto", fields, ("photo", Path(photo)), timeout=60)

    def send_document(self, chat, document: Path, caption: str) -> None:
        self._call("sendDocument", {"chat_id": str(chat), "caption": caption[:1000]}, ("document", Path(document)), timeout=60)

    def answer_callback(self, callback_id: str) -> None:
        self._call("answerCallbackQuery", {"callback_query_id": callback_id})


def read_env(path: Path, names: tuple[str, ...]) -> dict[str, str]:
    """NAME=value lines of a .env file (with or without "export"); the environment wins."""
    found: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip().removeprefix("export ").strip()
            key, sep, value = line.partition("=")
            if sep and key in names:
                found[key] = value.strip().strip('"').strip("'")
    for n in names:
        if os.environ.get(n):
            found[n] = os.environ[n]
    return found


# ---------------------------------------------------------------- the records of one walk-by

@dataclass
class Ladder:
    number: int
    folder: Path
    ladder_id: str
    robot_verdict: str
    reasons: list[str]
    photo: Path | None
    position: tuple[float, float] | None
    site: str = ""
    day: str = ""
    overrides: list[dict] = field(default_factory=list)

    @property
    def verdict_line(self) -> str:
        robot = VERDICT_EN.get(self.robot_verdict, self.robot_verdict)
        if not self.overrides:
            return robot
        return f"{VERDICT_EN[self.overrides[-1]['manager_verdict']]} (manager; robot: {robot})"


def load_ladders(records: Path) -> list[Ladder]:
    """The ladders of a walk-by output folder (walkby.json and one folder per ladder)."""
    records = Path(records)
    out = []
    for e in json.loads((records / "walkby.json").read_text(encoding="utf-8"))["ladders"]:
        folder = records / Path(e["folder"]).name
        rec = json.loads((folder / "records.json").read_text(encoding="utf-8"))
        rec = rec[0] if isinstance(rec, list) else rec
        reasons: list[str] = []
        if (folder / "results.json").is_file():
            res = json.loads((folder / "results.json").read_text(encoding="utf-8"))["ladders"][0]
            reasons = [x["text"] for x in res["reasons"]] + list(res["issues"])
            if res["open_items"]:
                reasons.append(f"{len(res['open_items'])} checklist rows not checked by the robot")
        names = [(e.get(k) or {}).get("photo") for k in ("full_view", "label_close_up")] + list(rec.get("photos") or [])
        photo = next((folder / "photos" / n for n in names if n and (folder / "photos" / n).is_file()), None)
        pos = rec.get("position_map")
        over = folder / "override.json"
        out.append(Ladder(int(e["number"]), folder, str(e.get("ladder_id") or rec.get("ladder_id")), rec.get("verdict") or e["verdict"],
                          reasons, photo, (float(pos[0]), float(pos[1])) if pos else None, rec.get("location") or "",
                          rec.get("inspected_on") or "", json.loads(over.read_text(encoding="utf-8")) if over.is_file() else []))
    return out


def approach_pose(ladder_xy: tuple[float, float], seen_from: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float, float]:
    """x, y, yaw (rad) in the map: APPROACH_M from the ladder, facing it.

    The record holds the ladder's position, not which side is its front. The side is taken towards
    `seen_from`, by default the map's origin, where the recorded drive started. CONFIRM"""
    dx, dy = seen_from[0] - ladder_xy[0], seen_from[1] - ladder_xy[1]
    d = math.hypot(dx, dy)
    ux, uy = (dx / d, dy / d) if d > 1e-6 else (-1.0, 0.0)
    return ladder_xy[0] + APPROACH_M * ux, ladder_xy[1] + APPROACH_M * uy, math.atan2(-uy, -ux)


# ---------------------------------------------------------------- the override and the form

def override_remark(o: dict) -> str:
    when = dt.datetime.fromisoformat(o["when"]).strftime("%d.%m.%Y %H:%M")
    return (f"Ergebnis manuell durch die Bauleitung gesetzt: {VERDICT_DE[o['manager_verdict']]} ({o['who']}, {when}). "
            f"Ergebnis des Roboters: {VERDICT_DE.get(o['robot_verdict'], o['robot_verdict'])}.")


def form_line(o: dict) -> str:
    """The text for the form's line "Standort/Abteilung". The field holds about 49 characters of 8 pt
    (seen on a rendered form, 29 Nov: a longer line ran out of the box and off the page), so the site,
    the name and the time are not in it: they are in override.json, in the record's remarks and in the
    Telegram message. The robot's verdict is also in the form's own result line."""
    return f"Manuell gesetzt: {VERDICT_DE[o['manager_verdict']]} | Roboter: {VERDICT_DE.get(o['robot_verdict'], o['robot_verdict'])}"


def write_override(ladder: Ladder, manager_verdict: str, who: str, when: dt.datetime) -> dict:
    """Write the override down. The record's own verdict stays the robot's."""
    o = {"who": who, "when": when.isoformat(timespec="seconds"), "robot_verdict": ladder.robot_verdict,
         "manager_verdict": manager_verdict, "ladder_id": ladder.ladder_id}
    ladder.overrides.append(o)
    (ladder.folder / "override.json").write_text(json.dumps(ladder.overrides, indent=2, ensure_ascii=False), encoding="utf-8")
    for path in [ladder.folder / "records.json", *sorted(ladder.folder.glob("ladder_*.json"))]:
        if not path.is_file():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for rec in (doc if isinstance(doc, list) else [doc]):
            rec["remarks"] = list(rec.get("remarks") or []) + [override_remark(o)]
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return o


def regenerate_form(ladder: Ladder, o: dict) -> tuple[Path, str]:
    """The form again, by the Java protocol, from the ladder's unchanged input and for the same day.

    Returns the PDF and the verdict the Java rules gave this time (the robot's)."""
    out = ladder.folder / "review"
    cmd = ["java", "-jar", str(java_protocol.find_jar()), "--input", str(ladder.folder / "ladders"), "--output", str(out),
           "--location", form_line(o)]
    if ladder.day:
        cmd += ["--today", ladder.day]                # the same day: an inspection date must not run out in between
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    out.mkdir(parents=True, exist_ok=True)
    (out / "protocol_java.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr, encoding="utf-8")
    pdfs = sorted((out / "pdf").glob("*.pdf")) if (out / "pdf").is_dir() else []
    if proc.returncode == 1 or not pdfs:
        raise RuntimeError(f"the Java protocol did not write the form (exit {proc.returncode}), see {out / 'protocol_java.log'}")
    return pdfs[0], json.loads((out / "results.json").read_text(encoding="utf-8"))["ladders"][0]["verdict"]


# ---------------------------------------------------------------- where goals go

class NoMotion:
    """Without --sim: nothing is published anywhere."""

    def go(self, x: float, y: float, yaw: float, say) -> None:
        print(f"goal (not sent): x {x:.2f} m, y {y:.2f} m, yaw {math.degrees(yaw):.0f} deg in the map", flush=True)
        say("robot motion disabled: the goal was only printed on the laptop. With --sim it goes to the simulated robot.")


class SimMover:
    """--sim: /goal_pose for the click-to-go nodes of tools/click_to_go_sim.sh, on this computer only."""

    def __init__(self):
        os.environ["ROS_DOMAIN_ID"], os.environ["ROS_LOCALHOST_ONLY"] = SIM_DOMAIN, "1"     # never a robot's domain
        import rclpy
        from geometry_msgs.msg import PoseStamped
        from std_msgs.msg import String
        self._rclpy, self._PoseStamped = rclpy, PoseStamped
        rclpy.init()
        self.node = rclpy.create_node("ssp_telegram_review")
        self.pub = self.node.create_publisher(PoseStamped, "/goal_pose", 10)
        self.answers: list[dict] = []
        self.follow: dict = {}
        self.pose: tuple[float, float] | None = None
        self.node.create_subscription(String, "/ssp/goal", lambda m: self.answers.append(json.loads(m.data)), 10)
        self.node.create_subscription(String, "/ssp/follow", lambda m: setattr(self, "follow", json.loads(m.data)), 10)
        self.node.create_subscription(PoseStamped, "/ssp/pose",
                                      lambda m: setattr(self, "pose", (m.pose.position.x, m.pose.position.y)), 10)
        self._lock = threading.Lock()

    def _spin_until(self, condition, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._rclpy.spin_once(self.node, timeout_sec=0.1)
            if condition():
                return True
        return False

    def go(self, x: float, y: float, yaw: float, say) -> None:
        threading.Thread(target=self._run, args=(x, y, yaw, say), daemon=True).start()

    def _run(self, x: float, y: float, yaw: float, say) -> None:
        if not self._lock.acquire(blocking=False):
            say("the simulated robot is still on its way to the last goal")
            return
        try:
            self._spin_until(lambda: self.pub.get_subscription_count() > 0, 3.0)
            msg = self._PoseStamped()
            msg.header.frame_id, msg.header.stamp = "map", self.node.get_clock().now().to_msg()
            msg.pose.position.x, msg.pose.position.y = float(x), float(y)
            msg.pose.orientation.z, msg.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
            n = len(self.answers)
            self.pub.publish(msg)
            if not self._spin_until(lambda: len(self.answers) > n, GOAL_ANSWER_S):
                say("no answer from the follower: is tools/click_to_go_sim.sh running?")
                return
            answer = self.answers[-1]
            if not answer.get("accepted"):
                say(f"refused by the planner: {answer.get('why')}")
                return
            say("on the way (simulated robot)")
            # "Arrived" is the follower's own word, from a message newer than its answer to this goal. Seen
            # 29 Nov: it calls a goal 0.47 m away reached after turning on the spot, so a distance test of
            # our own would contradict it; the distance is reported instead.
            reached = lambda: self.follow.get("detail") == "the goal is reached" and self.follow.get("t", 0.0) > answer.get("t", 0.0)  # noqa: E731
            if self._spin_until(reached, ARRIVE_TIMEOUT_S):
                off = f"; the LiDAR is {math.hypot(self.pose[0] - x, self.pose[1] - y):.2f} m from the goal point" if self.pose else ""
                say(f"arrived (simulated robot): the follower reports the goal reached{off}")
            else:
                say(f"not arrived after {ARRIVE_TIMEOUT_S:.0f} s. The follower's last word: {self.follow.get('detail') or 'nothing'}")
        finally:
            self._lock.release()


# ---------------------------------------------------------------- the conversation

class Bot:
    def __init__(self, telegram, chat_id: str, records: Path, mover, clock=dt.datetime.now, form=regenerate_form):
        self.tg, self.chat, self.records, self.mover, self.clock, self.form = telegram, str(chat_id), Path(records), mover, clock, form
        self.ignored = 0

    def ladders(self) -> dict[int, Ladder]:
        return {x.number: x for x in load_ladders(self.records)}          # read again every time: overrides show at once

    def show_list(self) -> None:
        rows = [[(f"{x.ladder_id}: {x.verdict_line}", f"lad:{x.number}")] for x in self.ladders().values()]
        self.tg.send_message(self.chat, f"Inspection {self.records.name}: {len(rows)} ladder records. Choose one.", rows)

    def show_ladder(self, x: Ladder) -> None:
        text = f"Ladder {x.ladder_id} (record {x.number})\nVerdict: {x.verdict_line}\n"
        text += ("Reasons:\n" + "\n".join("- " + r for r in x.reasons)) if x.reasons else "No reasons given."
        buttons = [[("Send robot there", f"go:{x.number}")], [("OK", f"ok:{x.number}"), ("NOT OK", f"nok:{x.number}")], [("Back", "list")]]
        if x.photo is not None and len(text) <= CAPTION_MAX:
            self.tg.send_photo(self.chat, x.photo, text, buttons)
        elif x.photo is not None:                   # too long for a caption: nothing is cut, the reasons follow with the buttons
            self.tg.send_photo(self.chat, x.photo, f"Ladder {x.ladder_id} (record {x.number}): {x.verdict_line}")
            self.tg.send_message(self.chat, text, buttons)
        else:
            self.tg.send_message(self.chat, text + "\n(no evidence photo in the record)", buttons)

    def send_robot(self, x: Ladder) -> None:
        if x.position is None:
            self.tg.send_message(self.chat, f"Ladder {x.ladder_id}: the record has no map position, no goal.")
            return
        gx, gy, yaw = approach_pose(x.position)
        self.tg.send_message(self.chat, f"Goal for {x.ladder_id}: x {gx:.2f} m, y {gy:.2f} m, facing {math.degrees(yaw):.0f} deg "
                                        f"({APPROACH_M} m from the ladder at {x.position[0]:.2f}, {x.position[1]:.2f}).")
        self.mover.go(gx, gy, yaw, lambda text: self.tg.send_message(self.chat, f"{x.ladder_id}: {text}"))

    def override(self, x: Ladder, verdict: str, who: str) -> None:
        o = write_override(x, verdict, who, self.clock())
        try:
            pdf, java_verdict = self.form(x, o)
        except Exception as e:
            self.tg.send_message(self.chat, f"{x.ladder_id}: override written down, but the form was not regenerated: {e}",
                                 [[("Inspection", "list")]])
            return
        note = "" if java_verdict == o["robot_verdict"] else f" (the rules now say {java_verdict}: please look at the form)"
        self.tg.send_document(self.chat, pdf, f"{x.ladder_id}: set to {VERDICT_EN[verdict]} by {who}. "
                                              f"The robot's verdict was {VERDICT_EN.get(o['robot_verdict'], o['robot_verdict'])}; "
                                              f"the form shows both.{note}")
        self.tg.send_message(self.chat, "Recorded.", [[("Inspection", "list")]])

    def handle(self, update: dict) -> None:
        """One update of getUpdates. A chat other than the configured one gets no reply at all."""
        message, callback = update.get("message"), update.get("callback_query")
        chat = (message or (callback or {}).get("message") or {}).get("chat", {}).get("id")
        if chat is None or str(chat) != self.chat:
            self.ignored += 1
            return
        if message is not None:
            if (message.get("text") or "").strip().split("@")[0] in ("/start", "/inspection"):
                self.show_list()
            else:
                self.tg.send_message(self.chat, "Site Safety Patrol review.", [[("Inspection", "list")]])
            return
        try:
            self.tg.answer_callback(callback["id"])
        except RuntimeError as e:                   # Telegram refuses to answer an old press; what was pressed is still done
            print(e, flush=True)
        action, _, number = (callback.get("data") or "").partition(":")
        if action == "list":
            self.show_list()
            return
        ladder = self.ladders().get(int(number)) if number.isdigit() else None
        if ladder is None:
            self.tg.send_message(self.chat, "That ladder is not in the records any more.", [[("Inspection", "list")]])
        elif action == "lad":
            self.show_ladder(ladder)
        elif action == "go":
            self.send_robot(ladder)
        elif action in ("ok", "nok"):
            sender = callback.get("from") or {}
            self.override(ladder, "OK" if action == "ok" else "NOT_OK", sender.get("first_name") or sender.get("username") or "site manager")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--records", required=True, help="output folder of one walk-by (holds walkby.json)")
    ap.add_argument("--sim", action="store_true", help="send goals to the simulated robot of tools/click_to_go_sim.sh")
    a = ap.parse_args()
    env = read_env(ROOT / ".env", ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"))
    if len(env) < 2:
        print("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are needed (environment or .env)")
        return 2
    ladders = load_ladders(Path(a.records))
    telegram = Telegram(env["TELEGRAM_BOT_TOKEN"])
    try:
        mover = SimMover() if a.sim else NoMotion()
    except ImportError as e:
        print(f"--sim needs ROS 2 in this shell (source /opt/ros/jazzy/setup.bash) and a Python that finds rclpy: {e}")
        return 2
    bot = Bot(telegram, env["TELEGRAM_CHAT_ID"], Path(a.records), mover)
    try:
        last = telegram.get_updates(-1, wait_s=0)   # what was pressed before the start is not acted on
    except RuntimeError as e:
        print(e)
        return 1
    offset = last[-1]["update_id"] + 1 if last else None
    print(f"{len(ladders)} ladder records from {a.records}. Robot motion: "
          f"{'SIMULATION only (ROS_DOMAIN_ID ' + SIM_DOMAIN + ', this computer)' if a.sim else 'disabled'}. "
          "Send /start to the bot. Ctrl-C ends.", flush=True)
    trouble = ""
    try:
        while True:
            try:
                updates = telegram.get_updates(offset)
            except RuntimeError as e:
                if str(e) != trouble:               # said once, not every three seconds
                    trouble = str(e)
                    print(f"{trouble}. Trying again every 3 s.", flush=True)
                time.sleep(3)
                continue
            if trouble:
                trouble = ""
                print("Telegram answers again.", flush=True)
            for u in updates:
                offset = u["update_id"] + 1
                try:
                    bot.handle(u)
                except Exception as e:              # one bad update must not end the bot
                    print(f"update not handled: {type(e).__name__}: {e}", flush=True)
            if bot.ignored:
                print(f"ignored so far: {bot.ignored} updates from other chats", flush=True)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
