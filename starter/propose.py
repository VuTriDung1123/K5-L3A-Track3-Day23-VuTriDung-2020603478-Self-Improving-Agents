import json
from pathlib import Path
import re
import shutil

from harness.contracts import atomic_text
# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

_EVENT_KEYS = ("suite", "passed", "attempt", "failed_tags")


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if isinstance(max_cards, bool) or not isinstance(max_cards, int) or max_cards < 0:
        raise ValueError("max_cards phải là số nguyên không âm")

    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm lỗi thuộc split dev")
        for ev_item in cluster.get("evidence") or []:
            if isinstance(ev_item, dict) and "split" in ev_item and ev_item.get("split") != "dev":
                raise ValueError("Evidence trong cụm lỗi phải thuộc split dev")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        events_summary: list[dict] = []
        for ev_item in cluster.get("evidence") or []:
            raw_event = ev_item.get("event") if isinstance(ev_item, dict) and isinstance(ev_item.get("event"), dict) else ev_item
            if not isinstance(raw_event, dict):
                continue
            summary = {k: raw_event[k] for k in _EVENT_KEYS if k in raw_event}
            if summary:
                events_summary.append(summary)
        cards.append(
            {
                "key": cluster["key"],
                "count": len(cluster.get("task_ids") or []),
                "events": events_summary,
            }
        )

    config_dir = Path(config_dir)
    config: dict[str, str] = {}
    prompt_path = config_dir / "system_prompt.md"
    if prompt_path.is_file() and not prompt_path.is_symlink():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")
    skills_dir = config_dir / "skills"
    if skills_dir.is_dir() and not skills_dir.is_symlink():
        for skill in sorted(skills_dir.glob("*.md")):
            if skill.is_file() and not skill.is_symlink():
                config[f"skills/{skill.name}"] = skill.read_text(encoding="utf-8")
    mem_path = config_dir / "memory.jsonl"
    if mem_path.is_file() and not mem_path.is_symlink():
        config["memory.jsonl"] = mem_path.read_text(encoding="utf-8")

    payload = {"split": "dev", "cards": cards, "config": config}
    return [
        {
            "role": "system",
            "content": (
                "Propose exactly one safe configuration change based solely on dev failure cards. "
                "Return one JSON object with keys: change_type, target_file, content, target_cluster, "
                "hypothesis, predicted_delta_pp, predicted_token_change_pct."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)

    if out_dir.exists():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")

    kind = proposal.change_type
    target = proposal.target_file
    allowed = {
        "edit_prompt": target == "system_prompt.md",
        "add_memory": target == "memory.jsonl",
        "add_skill": bool(re.fullmatch(r"skills/[\w-]+\.md", target)),
    }
    if not allowed.get(kind):
        raise ValueError(f"Đề xuất ngoài bề mặt cho phép: {kind} -> {target}")

    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Nội dung thay đổi rỗng")

    base_target = base_dir / target
    if kind == "edit_prompt":
        before = base_target.read_text(encoding="utf-8")
        after = proposal.content
        if after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
            raise ValueError("Thay đổi prompt rỗng")
    elif kind == "add_skill":
        if base_target.exists():
            raise ValueError(f"Skill đã tồn tại: {target}")
        before = ""
        after = proposal.content
    elif kind == "add_memory":
        before = base_target.read_text(encoding="utf-8") if base_target.exists() else ""
        raw_lines = [ln.strip() for ln in proposal.content.strip().splitlines() if ln.strip()]
        if not (1 <= len(raw_lines) <= 5):
            raise ValueError("add_memory cần từ 1 đến 5 dòng JSON")
        for ln in raw_lines:
            obj = json.loads(ln)
            if not isinstance(obj, dict):
                raise ValueError("Mỗi dòng memory phải là JSON object")
        addition = "\n".join(raw_lines) + "\n"
        if before and not before.endswith("\n"):
            after = before + "\n" + addition
        else:
            after = before + addition
        if after == before:
            raise ValueError("Thay đổi memory rỗng")
    else:
        raise ValueError(f"change_type không hợp lệ: {kind}")

    shutil.copytree(base_dir, out_dir)
    out_target = out_dir / target
    atomic_text(out_target, after)
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
