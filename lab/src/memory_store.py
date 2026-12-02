from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from vi_text import find_known_locations, normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}

# Field tích lũy nhiều ghi chú (giữ tối đa APPEND_LIMIT bản mới nhất); field khác thì ghi đè.
APPEND_FIELDS = {"response_style", "interests"}
APPEND_LIMIT = 3
_FACT_LINE = re.compile(r"^- (\w+): (.*)$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def estimate_tokens(text: str) -> int:
    """Ước lượng token = ceil(len(text.strip()) / 4); chuỗi rỗng/trắng trả 0."""

    stripped = (text or "").strip()
    return math.ceil(len(stripped) / 4) if stripped else 0


@dataclass
class UserProfileStore:
    """Mỗi user id hợp lệ ánh xạ tới `<root_dir>/<user_id>/User.md` (UTF-8)."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        # Chỉ nhận chữ, số, `_`, `-` nên không thể thoát khỏi root_dir.
        if not isinstance(user_id, str) or not _SAFE_ID.match(user_id):
            raise ValueError(f"Unsafe user id: {user_id!r}")
        # Hậu tố hash của id gốc: `demo_a` và `DEMO_A` không trùng thư mục trên FS không phân biệt hoa thường.
        digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:12]
        return Path(self.root_dir) / f"{user_id.lower()}-{digest}" / "User.md"

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        current = self.read_text(user_id)
        if not search_text or search_text not in current:
            return False
        self.write_text(user_id, current.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        return path.stat().st_size if path.exists() else 0

    def facts(self, user_id: str) -> dict[str, str]:
        result: dict[str, str] = {}
        for line in self.read_text(user_id).splitlines():
            match = _FACT_LINE.match(line)
            if match:
                result[match.group(1)] = match.group(2)
        return result

    def upsert_facts(self, user_id: str, updates: dict[str, str]) -> bool:
        """Ghi fact mới; field thường bị ghi đè (correction), field APPEND được tích lũy."""

        if not updates:
            return False
        text = self.read_text(user_id)
        merged = self.facts(user_id)
        for key, value in updates.items():
            if key in APPEND_FIELDS and merged.get(key):
                notes = [n for n in merged[key].split(" | ") if n != value] + [value]
                merged[key] = " | ".join(notes[-APPEND_LIMIT:])
            else:
                merged[key] = value
        # Giữ nguyên các dòng không phải fact (tiêu đề, ghi chú tay).
        others = [line for line in text.splitlines() if not _FACT_LINE.match(line)] or ["# User profile", ""]
        new_text = "\n".join(others + [f"- {k}: {v}" for k, v in merged.items()]) + "\n"
        if new_text == text:
            return False
        self.write_text(user_id, new_text)
        return True


# ---------- Trích fact ----------

_QUESTION_WORDS = re.compile(r"(?<!\w)(gì|là ai|thế nào|ở đâu)(?!\w)")
_REQUEST_PREFIXES = ("nhắc", "hãy nhắc", "tóm tắt", "bạn thử nhớ", "bạn có thể nhắc")
_REQUEST_PHRASES = ("nhắc lại giúp", "hãy nhắc")
_CLAUSE_SPLIT = re.compile(r"[,;:]|\s(?:chứ|nhưng|dù|mà)\s")
_NEGATORS = ("không", "chưa từng", "chỉ là", "đùa", "trước đó", "lúc đầu", "đừng", "nếu", "ví dụ cũ")
_LIVE_WORD = re.compile(r"(?<!\w)(ở|sống)(?!\w)")
# Ngữ cảnh di chuyển tạm thời: địa danh trong mệnh đề này không phải nơi ở.
_TRAVEL_WORDS = ("họp", "công tác", "du lịch", "chuyến", "tuần sau", "tháng sau", "sắp", "sẽ", "ghé", "bay ra", "đi chơi")
_ROLE_VERB = re.compile(r"(?<!\w)(làm|nghề|là|chuyển sang)(?!\w)")
_ROLE = re.compile(
    r"(?<![\w])([A-Za-z][A-Za-z0-9+-]*) (engineer|manager|developer|scientist|designer|analyst|researcher)(?!\w)",
    re.IGNORECASE,
)
_NAME = re.compile(r"(?<!\w)tên (?:mình |của mình )?là ([^.,!?;:]+)", re.IGNORECASE)
_FAVORITE = re.compile(r"(đồ uống|món ăn) yêu thích(?: của mình)? (?:vẫn )?là ([^.,!?;]+)", re.IGNORECASE)
_PET = re.compile(r"(?<!\w)nuôi (?:một |hai )?(?:bé |con )?([^.,!?;]+)", re.IGNORECASE)
_INTEREST = re.compile(
    r"(?<!\w)mình (?:vẫn |còn |rất |cũng |đang )?(?:thích|quan tâm(?: nhiều)?(?: đến| tới)?) (.+)", re.IGNORECASE
)
_STYLE_KEY = re.compile(r"style trả lời|trả lời", re.IGNORECASE)
_STYLE_DESCRIPTORS = ("ngắn", "gọn", "bullet", "ví dụ", "cấu trúc", "chi tiết")


def is_question(text: str) -> bool:
    lowered = normalize_text(text).casefold()
    return (
        lowered.endswith("?")
        or bool(_QUESTION_WORDS.search(lowered))
        or lowered.startswith(_REQUEST_PREFIXES)
        or any(phrase in lowered for phrase in _REQUEST_PHRASES)
    )


def _is_negated(clause: str) -> bool:
    lowered = clause.casefold()
    return any(word in lowered for word in _NEGATORS)


def _negated_before(sentence: str, start: int) -> bool:
    """Mệnh đề chứa vị trí `start` có từ phủ định đứng trước không (vd. "Mình không nuôi mèo")."""

    return _is_negated(_CLAUSE_SPLIT.split(sentence[:start])[-1])


def _current_location(sentence: str) -> str | None:
    found = None
    for clause in _CLAUSE_SPLIT.split(sentence):
        lowered = clause.casefold()
        if _is_negated(clause) or not _LIVE_WORD.search(lowered) or any(w in lowered for w in _TRAVEL_WORDS):
            continue
        for name, start in find_known_locations(clause):
            before = normalize_text(clause)[:start].casefold()
            if not before.endswith("từ "):  # "từ Huế sang Đà Nẵng": Huế là giá trị cũ
                found = name
    return found


def _current_profession(sentence: str) -> str | None:
    found = None
    for clause in _CLAUSE_SPLIT.split(sentence):
        if _is_negated(clause) or not _ROLE_VERB.search(clause.casefold()):
            continue
        for match in _ROLE.finditer(clause):
            found = f"{match.group(1)} {match.group(2)}"
    return found


def extract_profile_updates(message: str) -> dict[str, str]:
    """Trích fact ổn định từ câu khẳng định; bỏ câu hỏi/yêu cầu, mệnh đề phủ định, câu đùa."""

    facts: dict[str, str] = {}
    for sentence in split_sentences(message):
        if is_question(sentence):
            continue
        if (match := _NAME.search(sentence)) and not _negated_before(sentence, match.start()):
            name = match.group(1).strip()
            if 0 < len(name.split()) <= 4:
                facts["name"] = name
        if location := _current_location(sentence):
            facts["location"] = location
        if profession := _current_profession(sentence):
            facts["profession"] = profession
        if (match := _FAVORITE.search(sentence)) and not _negated_before(sentence, match.start()):
            key = "favorite_drink" if match.group(1).casefold() == "đồ uống" else "favorite_food"
            facts[key] = match.group(2).strip()
        if (match := _PET.search(sentence)) and not _negated_before(sentence, match.start()):
            facts["pet"] = match.group(1).strip()
        if match := _INTEREST.search(sentence):
            facts["interests"] = match.group(1).strip().rstrip(".!")[:120]
        if match := _STYLE_KEY.search(sentence):
            style = sentence[match.start():].rstrip(".!")[:160]
            if any(word in style.casefold() for word in _STYLE_DESCRIPTORS):
                facts["response_style"] = style
    return facts


# ---------- Sinh câu trả lời offline ----------

_FIELD_KEYWORDS = {
    "name": ("tên", "là ai", "tóm tắt"),
    "location": ("ở đâu", "nơi ở", "sống", "còn ở", "đang ở"),
    "profession": ("nghề", "làm gì"),
    "response_style": ("style", "kiểu trả lời"),
    "interests": ("quan tâm", "là ai", "tóm tắt"),
    "favorite_drink": ("đồ uống",),
    "favorite_food": ("món ăn",),
    "pet": ("nuôi", "thú cưng"),
}


def compose_answer(message: str, facts: dict[str, str]) -> str:
    """Trả lời xác định: câu hỏi → các field được hỏi; câu khẳng định → xác nhận ngắn."""

    if not is_question(message):
        return "Mình đã ghi nhận."
    lowered = normalize_text(message).casefold()
    asked = [key for key, words in _FIELD_KEYWORDS.items() if any(w in lowered for w in words)]
    if not asked:
        return "Mình chưa rõ bạn muốn hỏi thông tin nào."
    return "; ".join(f"{PROFILE_FIELDS[key]}: {facts.get(key) or 'chưa có thông tin'}" for key in asked) + "."


# ---------- Compact memory ----------

_SUMMARY_FACT = "- [fact] "
_SUMMARY_NOTE = "- [note] "


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Tóm tắt heuristic: mọi fact trích được + snippet của `max_items` message cuối."""

    facts: dict[str, str] = {}
    notes: list[str] = []
    for message in messages:
        content = normalize_text(message.get("content", ""))
        if message.get("role") == "user":
            facts.update(extract_profile_updates(content))
        snippet = content if len(content) <= 80 else content[:80] + "…"
        notes.append(f"{message.get('role', 'user')}: {snippet}")
    lines = [f"{_SUMMARY_FACT}{k}: {v}" for k, v in facts.items()]
    lines += [f"{_SUMMARY_NOTE}{n}" for n in notes[-max_items:]] if max_items > 0 else []
    return "\n".join(lines)


def summary_facts(summary: str) -> dict[str, str]:
    """Đọc lại các dòng `- [fact] key: value` trong summary."""

    facts: dict[str, str] = {}
    for line in summary.splitlines():
        if line.startswith(_SUMMARY_FACT):
            key, _, value = line[len(_SUMMARY_FACT):].partition(": ")
            facts[key] = value
    return facts


def _merge_summaries(old: str, new: str, max_items: int = 6) -> str:
    """Kế thừa summary cũ: fact theo key (mới thắng), note giữ `max_items` dòng cuối."""

    facts: dict[str, str] = {}
    notes: list[str] = []
    for line in (old + "\n" + new).splitlines():
        if line.startswith(_SUMMARY_FACT):
            key, _, value = line[len(_SUMMARY_FACT):].partition(": ")
            facts[key] = value
        elif line.startswith(_SUMMARY_NOTE):
            notes.append(line)
    lines = [f"{_SUMMARY_FACT}{k}: {v}" for k, v in facts.items()]
    return "\n".join(lines + (notes[-max_items:] if max_items > 0 else []))


@dataclass
class CompactMemoryManager:
    """Giữ recent messages nguyên văn; khi vượt ngưỡng thì nén prefix cũ vào summary."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def _thread(self, thread_id: str) -> dict[str, object]:
        return self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})

    def append(self, thread_id: str, role: str, content: str) -> None:
        thread = self._thread(thread_id)
        messages: list[dict[str, str]] = thread["messages"]  # type: ignore[assignment]
        messages.append({"role": role, "content": content})
        load = estimate_tokens(thread["summary"]) + sum(estimate_tokens(m["content"]) for m in messages)
        keep = max(self.keep_messages, 0)
        if load > self.threshold_tokens and len(messages) > keep:
            cut = len(messages) - keep
            prefix, recent = messages[:cut], messages[cut:]
            thread["summary"] = _merge_summaries(thread["summary"], summarize_messages(prefix))
            thread["messages"] = recent
            thread["compactions"] = int(thread["compactions"]) + 1

    def context(self, thread_id: str) -> dict[str, object]:
        thread = self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})
        return {"messages": list(thread["messages"]), "summary": thread["summary"], "compactions": thread["compactions"]}

    def compaction_count(self, thread_id: str) -> int:
        return int(self.state.get(thread_id, {}).get("compactions", 0))
