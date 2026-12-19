"""Private, nonserializable placeholder state owned by one request."""

import re
from typing import NoReturn, SupportsIndex
from uuid import UUID, uuid4

from backend.privacy.analyzer import PrivacyError

RESERVED_PLACEHOLDER = re.compile(r"\[\[PII_[^\]\r\n]{0,256}\]\]|\[[A-Z][A-Z_]{0,63}_[0-9]+\]")
_TOKEN = re.compile(r"\[\[PII_[a-f0-9]{32}_[A-Z][A-Z_]{0,63}_[1-9][0-9]*\]\]")


class PlaceholderMap:
    __slots__ = ("_closed", "_counter", "_namespace", "_request_id", "_reverse", "_values")

    def __init__(self, request_id: UUID) -> None:
        self._request_id = request_id
        self._namespace = uuid4().hex
        self._values: dict[str, str] = {}
        self._reverse: dict[tuple[str, str], str] = {}
        self._counter = 0
        self._closed = False

    @property
    def request_id(self) -> UUID:
        return self._request_id

    @property
    def tokens(self) -> tuple[str, ...]:
        return tuple(self._values)

    @property
    def entry_count(self) -> int:
        return len(self._values)

    def add(self, entity_type: str, value: str) -> str:
        if self._closed or not re.fullmatch(r"[A-Z][A-Z_]{0,63}", entity_type) or not value:
            raise PrivacyError("Placeholder map cannot accept this entry")
        key = (entity_type, value)
        if key not in self._reverse:
            self._counter += 1
            token = f"[[PII_{self._namespace}_{entity_type}_{self._counter}]]"
            self._reverse[key] = token
            self._values[token] = value
        return self._reverse[key]

    def _repair(self, text: str) -> str:
        """Put this request's own tokens back into exact form after light model damage.

        Small models drop brackets or Markdown-escape underscores. The random
        namespace must survive intact, so a forged, foreign or guessed token can
        never be repaired into a valid one.
        """

        def fix(match: re.Match[str]) -> str:
            left, right = match["left"].count("["), match["right"].count("]")
            kind = match["kind"].replace("\\", "")
            token = f"[[PII_{self._namespace}_{kind}_{match['number']}]]"
            # "[see [PII_..]]" and "[see PII_..]": that last bracket is the text's own.
            own = "]" if (left, right) in {(1, 2), (0, 1)} else ""
            return token + own

        return re.sub(
            r"(?P<left>(?:\\?\[){0,2})PII\\?_"
            + self._namespace
            + r"\\?_(?P<kind>[A-Z](?:[A-Z]|\\?_){0,126}?)\\?_(?P<number>[1-9][0-9]*)(?![0-9])"
            + r"(?P<right>(?:\\?\]){0,2})",
            fix,
            text,
        )

    def _validate(self, request_id: UUID, text: str) -> None:
        if request_id != self._request_id or self._closed:
            raise PrivacyError("Placeholder map is unavailable for this request")
        residual = _TOKEN.sub(
            lambda match: "" if match.group() in self._values else match.group(), text
        )
        if RESERVED_PLACEHOLDER.search(residual) or "[[PII_" in residual:
            raise PrivacyError("Output contains unknown placeholder tokens")

    def text_for_scan(self, request_id: UUID, text: str) -> str:
        text = self._repair(text)
        self._validate(request_id, text)
        return _TOKEN.sub(lambda match: " " * len(match.group()), text)

    def restore(self, request_id: UUID, text: str) -> tuple[str, bool]:
        text = self._repair(text)
        self._validate(request_id, text)
        found = bool(_TOKEN.search(text))
        return _TOKEN.sub(lambda match: self._values[match.group()], text), found

    def clear(self) -> None:
        self._values.clear()
        self._reverse.clear()
        self._closed = True

    def __repr__(self) -> str:
        return "PlaceholderMap(<redacted>)"

    def __getstate__(self) -> NoReturn:
        raise TypeError("placeholder map serialization is forbidden")

    def __reduce_ex__(self, protocol: SupportsIndex) -> NoReturn:
        raise TypeError("placeholder map serialization is forbidden")

    def model_dump(self) -> NoReturn:
        raise TypeError("placeholder map serialization is forbidden")

    def model_dump_json(self) -> NoReturn:
        raise TypeError("placeholder map serialization is forbidden")
