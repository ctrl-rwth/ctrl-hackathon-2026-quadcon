"""Messages to the site manager: at once for what cannot wait, one summary for the rest.

    immediately   a ladder that is NOT_OK, or an urgent observation (with its photo)
    at the end    one summary of everything else

At most one message per object: a ladder that is seen ten times is reported once.

Off by default. It sends only if it is switched on AND a sender is given; the Telegram sender
needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from the environment. The token is never written
to a file, a log or an error message.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

from .record import LadderRecord


class Sender(Protocol):
    def send(self, text: str, photo: Path | None = None) -> None: ...


class TelegramSender:
    def __init__(self, token: str, chat_id: str, timeout_s: float = 10.0):
        self._token, self._chat, self._timeout = token, chat_id, timeout_s

    @staticmethod
    def from_env() -> "TelegramSender | None":
        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        return TelegramSender(token, chat) if token and chat else None

    def __repr__(self) -> str:                      # never show the token
        return "TelegramSender(token=***, chat_id=***)"

    def send(self, text: str, photo: Path | None = None) -> None:
        import json
        import urllib.request
        import uuid
        base = f"https://api.telegram.org/bot{self._token}/"
        try:
            if photo is not None and Path(photo).is_file():
                boundary = uuid.uuid4().hex
                parts = []
                for name, value in (("chat_id", self._chat), ("caption", text[:1000])):
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="{Path(photo).name}"\r\n'
                             f'Content-Type: image/jpeg\r\n\r\n'.encode() + Path(photo).read_bytes() + b"\r\n")
                parts.append(f"--{boundary}--\r\n".encode())
                req = urllib.request.Request(base + "sendPhoto", data=b"".join(parts),
                                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            else:
                req = urllib.request.Request(base + "sendMessage", data=json.dumps({"chat_id": self._chat, "text": text[:4000]}).encode(),
                                             headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=self._timeout).read()
        except Exception as e:                      # the URL contains the token: do not let it into a message
            raise RuntimeError(f"Telegram message not sent ({type(e).__name__})") from None


class Notifier:
    def __init__(self, sender: Sender | None, enabled: bool = False, photo_dir: str | Path = "."):
        self.sender = sender if enabled else None
        self.photo_dir = Path(photo_dir)
        self._sent: set[str] = set()
        self._later: list[str] = []
        self.failures: list[str] = []
        self.count = 0

    @property
    def active(self) -> bool:
        return self.sender is not None

    def _send(self, key: str, text: str, photo: str | None = None) -> bool:
        if self.sender is None or key in self._sent:
            return False
        self._sent.add(key)
        try:
            self.sender.send(text, (self.photo_dir / photo) if photo else None)
            self.count += 1
            return True
        except Exception as e:                      # a failed message must not stop the patrol or lose the protocol
            self.failures.append(str(e))
            return False

    def ladder(self, rec: LadderRecord) -> bool:
        """Report one ladder. NOT_OK goes out now, the others go into the summary. Returns True
        if a message was sent now."""
        key = f"ladder:{rec.ladder_id}"
        if rec.verdict == "NOT_OK":
            where = f" at x {rec.position_map[0]:.1f} m, y {rec.position_map[1]:.1f} m" if rec.position_map else ""
            text = f"NOT OK: ladder {rec.ladder_id}{where}\n" + "\n".join(f"- {r}" for r in rec.reasons[:4])
            return self._send(key, text, rec.photos[0] if rec.photos else None)
        if key not in self._sent:
            self._sent.add(key)
            self._later.append(f"{rec.verdict or 'PLEASE_CHECK'}: ladder {rec.ladder_id}")
        return False

    def urgent(self, kind: str, note: str, frame: str | None, key: str | None = None) -> bool:
        return self._send(f"urgent:{key or kind}", f"URGENT, please look now: {kind}. {note}", frame)

    def routine(self, key: str, text: str) -> None:
        if f"routine:{key}" not in self._sent:
            self._sent.add(f"routine:{key}")
            self._later.append(text)

    def finish(self, title: str = "Patrol finished") -> bool:
        """Send the one summary message. Returns True if it was sent."""
        if self.sender is None:
            return False
        body = "\n".join(self._later) if self._later else "Nothing else to report."
        return self._send("summary", f"{title}\n{body}")


def from_environment(photo_dir: str | Path) -> Notifier:
    """Notifier as configured by the environment: on only if SSP_NOTIFY=1 and a token is present."""
    enabled = os.environ.get("SSP_NOTIFY") == "1"
    return Notifier(TelegramSender.from_env() if enabled else None, enabled, photo_dir)
