from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore


def make_config(tmp_path: Path):
    """Config cô lập: state trong tmp_path, ngưỡng compact thấp để nén nhanh."""

    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    return replace(load_config(tmp_path), state_dir=state_dir, compact_threshold_tokens=80, compact_keep_messages=2)


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(make_config(tmp_path).state_dir / "profiles")
    assert store.read_text("lan") == "" and store.file_size("lan") == 0

    path = store.write_text("lan", "- location: Huế\n- note: Huế mộng mơ\n")
    store.write_text("khoa", "- location: Nha Trang\n")
    assert path == store.path_for("lan") and path.name == "User.md"

    # Chỉ thay lần xuất hiện đầu tiên, user khác không bị ảnh hưởng.
    assert store.edit_text("lan", "Huế", "Đà Lạt") is True
    assert store.read_text("lan") == "- location: Đà Lạt\n- note: Huế mộng mơ\n"
    assert store.edit_text("lan", "Cần Thơ", "x") is False
    assert store.read_text("khoa") == "- location: Nha Trang\n"
    assert store.file_size("lan") == len(store.read_text("lan").encode("utf-8"))

    # Correction qua upsert ghi đè giá trị cũ, giữ fact khác.
    store.upsert_facts("khoa", {"name": "Minh Khoa"})
    store.upsert_facts("khoa", {"location": "Huế"})
    assert store.facts("khoa") == {"location": "Huế", "name": "Minh Khoa"}

    try:
        store.path_for("../outside")
    except ValueError:
        pass
    else:
        raise AssertionError("unsafe user id must be rejected")


def test_compact_trigger(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    manager = CompactMemoryManager(config.compact_threshold_tokens, config.compact_keep_messages)
    manager.append("t", "user", "Mình tên là Ngọc An.")
    assert manager.compaction_count("t") == 0  # chưa vượt ngưỡng thì không nén

    long_texts = [f"Bối cảnh dài số {i}. " * 20 for i in range(4)]
    for text in long_texts:
        manager.append("t", "user", text)
    ctx = manager.context("t")
    assert manager.compaction_count("t") >= 2 and ctx["compactions"] == manager.compaction_count("t")
    assert ctx["messages"] == [{"role": "user", "content": t} for t in long_texts[-2:]]
    assert "Ngọc An" in ctx["summary"]  # fact từ lần nén đầu được kế thừa
    assert manager.compaction_count("other") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    advanced = AdvancedAgent(config, force_offline=True)
    baseline = BaselineAgent(config, force_offline=True)
    for agent in (advanced, baseline):
        agent.reply("son", "learn", "Mình tên là Hoàng Sơn. Mình đang sống ở Hà Nội.")
        agent.reply("son", "learn", "Mình không còn ở Hà Nội, giờ mình sống ở Cần Thơ.")
        agent.reply("son", "learn", "Đà Lạt chỉ là nơi đi du lịch.")

    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply("son", "fresh", "Mình tên gì và đang ở đâu?")["response"]
    assert "Hoàng Sơn" in answer and "Cần Thơ" in answer
    assert "Hà Nội" not in answer and "Đà Lạt" not in answer

    assert "Hoàng Sơn" in baseline.reply("son", "learn", "Mình tên gì?")["response"]
    forgotten = baseline.reply("son", "fresh", "Mình tên gì và đang ở đâu?")["response"]
    assert "Hoàng Sơn" not in forgotten and "Cần Thơ" not in forgotten
    assert baseline.memory_file_size("son") == 0


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for i in range(25):
        text = f"Lượt {i}: ghi chú dài về pipeline dữ liệu và giám sát mô hình. " * 6
        baseline.reply("reader", "long", text)
        advanced.reply("reader", "long", text)
    assert advanced.compaction_count("long") > 0 and baseline.compaction_count("long") == 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")
    assert advanced.token_usage("long") > 0


def test_case_insensitive_ids_do_not_share_profile(tmp_path: Path) -> None:
    store = UserProfileStore(make_config(tmp_path).state_dir / "profiles")
    store.write_text("demo_a", "- location: Huế\n")
    store.write_text("DEMO_A", "- location: Vinh\n")
    assert store.path_for("demo_a").parent.name.casefold() != store.path_for("DEMO_A").parent.name.casefold()
    assert store.read_text("demo_a") == "- location: Huế\n"
    assert store.read_text("DEMO_A") == "- location: Vinh\n"


def test_travel_and_negation_do_not_overwrite_facts(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("son", "learn", "Mình sống ở Huế. Mình nuôi một bé corgi.")
    agent.reply("son", "learn", "Tuần sau mình đi họp ở Hà Nội.")
    agent.reply("son", "learn", "Mình không nuôi mèo.")
    answer = AdvancedAgent(make_config(tmp_path), force_offline=True).reply(
        "son", "fresh", "Mình đang ở đâu và nuôi con gì?"
    )["response"]
    assert "Huế" in answer and "corgi" in answer
    assert "Hà Nội" not in answer and "mèo" not in answer


def test_answer_uses_recent_and_summary_context(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    # Ghi thẳng vào compact memory (không qua profile) để fact chỉ nằm trong context của thread.
    key = agent._key("son", "t")
    agent.compact_memory.append(key, "user", "Mình nuôi một bé mèo tên Mướp.")
    for i in range(4):
        agent.compact_memory.append(key, "user", f"Ghi chú dài số {i}. " * 20)
    agent.compact_memory.append(key, "user", "Mình tên là Thu Hà.")
    assert "mèo" in str(agent.compact_memory.context(key)["summary"])  # fact chỉ còn trong summary
    assert agent.profile_store.facts("son") == {}

    answer = agent.reply("son", "t", "Mình tên gì và nuôi con gì?")["response"]
    assert "Thu Hà" in answer and "mèo" in answer

    # Xung đột: profile là fact hiện hành nên thắng recent.
    agent.profile_store.upsert_facts("son", {"location": "Huế"})
    agent.compact_memory.append(agent._key("son", "u"), "user", "Mình sống ở Vinh.")
    assert "Huế" in agent.reply("son", "u", "Mình đang ở đâu?")["response"]
