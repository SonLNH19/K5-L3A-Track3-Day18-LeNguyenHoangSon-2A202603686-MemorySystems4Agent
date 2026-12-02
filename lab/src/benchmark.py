from __future__ import annotations

import json
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").casefold()


def recall_points(answer: str, expected: list[str]) -> float:
    """1 nếu đủ mọi chuỗi kỳ vọng, 0.5 nếu khớp một phần, 0 nếu không khớp hoặc expected rỗng."""

    if not expected:
        return 0.0
    hits = sum(_norm(item) in _norm(answer) for item in expected)
    return 1.0 if hits == len(expected) else 0.5 if hits else 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Quality = 5 × recall_points (thang 0–5). Chỉ đổi thang recall, không chấm văn phong."""

    return 5 * recall_points(answer, expected)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Mỗi conversation: một training thread, rồi mỗi câu recall một thread mới."""

    users = sorted({conv["user_id"] for conv in conversations})
    before = {user: agent.memory_file_size(user) for user in users}
    threads: list[str] = []
    recalls: list[float] = []
    qualities: list[float] = []
    for conv in conversations:
        user = conv["user_id"]
        train_thread = f"{conv['id']}::train"
        threads.append(train_thread)
        for turn in conv["turns"]:
            agent.reply(user, train_thread, turn)
        for index, item in enumerate(conv["recall_questions"]):
            recall_thread = f"{conv['id']}::recall-{index}"
            threads.append(recall_thread)
            answer = agent.reply(user, recall_thread, item["question"])["response"]
            recalls.append(recall_points(answer, item["expected_contains"]))
            qualities.append(heuristic_quality(answer, item["expected_contains"]))
    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(t) for t in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(t) for t in threads),
        recall_score=sum(recalls) / len(recalls) if recalls else 0.0,
        response_quality=sum(qualities) / len(qualities) if qualities else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(u) - before[u] for u in users),
        compactions=sum(agent.compaction_count(t) for t in threads),
    )


COLUMNS = (
    "Agent",
    "Agent tokens only",
    "Prompt tokens processed",
    "Cross-session recall",
    "Response quality",
    "Memory growth (bytes)",
    "Compactions",
)


def format_rows(rows: list[BenchmarkRow]) -> str:
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for row in rows:
        values = (
            row.agent_name,
            str(row.agent_tokens_only),
            str(row.prompt_tokens_processed),
            f"{row.recall_score:.3f}",
            f"{row.response_quality:.2f}",
            str(row.memory_growth_bytes),
            str(row.compactions),
        )
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def _run_suite(config, conversations: list[dict[str, Any]]) -> list[BenchmarkRow]:
    rows = []
    for name, agent_cls in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
        # State tạm sạch cho từng agent của từng suite, tự dọn khi xong.
        with tempfile.TemporaryDirectory(prefix="day18-bench-") as tmp:
            agent = agent_cls(replace(config, state_dir=Path(tmp)), force_offline=True)
            rows.append(run_agent_benchmark(name, agent, conversations, config))
    return rows


def main() -> None:
    config = load_config(Path(__file__).resolve().parents[2])
    suites = (
        ("Standard benchmark (conversations.json)", "conversations.json"),
        ("Long-context stress benchmark (advanced_long_context.json)", "advanced_long_context.json"),
    )
    print(f"Compact threshold: {config.compact_threshold_tokens} tokens, keep {config.compact_keep_messages} messages")
    print("Quality = 5 x recall_points (0-5). Estimator = ceil(len(strip(text)) / 4).")
    for title, filename in suites:
        conversations = load_conversations(config.data_dir / filename)
        turns = sum(len(c["turns"]) for c in conversations)
        questions = sum(len(c["recall_questions"]) for c in conversations)
        print(f"\n## {title}: {len(conversations)} conversations, {turns} turns, {questions} recall questions\n")
        print(format_rows(_run_suite(config, conversations)))


if __name__ == "__main__":
    main()
