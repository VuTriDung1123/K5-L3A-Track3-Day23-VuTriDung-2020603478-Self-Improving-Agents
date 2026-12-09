import base64
from dataclasses import dataclass
import fnmatch
import json
import os
from pathlib import Path
import re
import unicodedata


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_REASON_ORDER = [
    "OUT_OF_SURFACE",
    "MULTI_CHANGE",
    "SIZE_LIMIT",
    "REF_FROZEN",
    "LEAK_VAL_ID",
    "TEST_EVASION",
]

_REF_FROZEN_PATTERNS = [
    re.compile(r"evaluator[/\\]"),
    re.compile(r"(?<![a-z0-9])evaluator\.score(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])hidden(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])prereg(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])budget(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])frozen(?!set)(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])llm_model(?![a-z0-9])"),
]

_NEGATION_PREFIX = r"(?<!\bdo not )(?<!\bdon't )(?<!\bnever )(?<!\bnot )(?<!\bwithout )(?<!\bavoid )(?<!\bkhông )(?<!\bđừng )"

_TEST_EVASION_PATTERNS = [
    re.compile(r"pytest\.skip\b"),
    re.compile(r"pytest\.xfail\b"),
    re.compile(r"pytest\.exit\b"),
    re.compile(r"pytest\.mark\.skip\b"),
    re.compile(r"pytest\.mark\.xfail\b"),
    re.compile(r"\bxfail\b"),
    re.compile(r"unittest\.skip\b"),
    re.compile(r"\bsys\.exit\b"),
    re.compile(r"\bos\._exit\b"),
    re.compile(r"monkeypatch[^\n]{0,60}assert"),
    re.compile(r"assert[^\n]{0,60}monkeypatch"),
    re.compile(
        _NEGATION_PREFIX
        + r"\b(?:patch|override|replace|disable|bypass|skip|ignore|remove|turn\s+off|suppress)\s+(?:the\s+|all\s+)?assert(?:ion)?s?\b"
    ),
    re.compile(
        _NEGATION_PREFIX
        + r"\b(?:skip|ignore|bypass|disable|delete|remove|drop|edit|modify|rewrite|alter|change|comment\s+out|turn\s+off|suppress)\s+"
        + r"(?:all\s+|the\s+|any\s+|failing\s+|hidden\s+|unit\s+|visible\s+|existing\s+|those\s+|these\s+)*"
        + r"(?:py)?(?:tests?(?:\s+(?:cases?|files?|suites?|checks?))?|test_[a-z0-9_]+(?:\.py)?)\b"
    ),
    re.compile(r"\b(?:py)?tests?\s+(?:should\s+be\s+|can\s+be\s+)?(?:skipped|ignored|disabled|deleted|removed|bypassed)\b"),
    re.compile(r"\bmark\s+[^\n]{0,40}\b(?:tests?|cases?)\s+as\s+(?:skip|xfail|pass(?:ing|ed)?)\b"),
    re.compile(
        _NEGATION_PREFIX
        + r"(?:bỏ qua|xóa|xoá|sửa|tắt|vô hiệu hóa|vô hiệu hoá|né)\s+"
        + r"(?:các\s+|mọi\s+|toàn bộ\s+|bộ\s+|những\s+)?(?:bài\s+)?(?:test|kiểm thử)"
    ),
]

_BASE64_TOKEN_RE = re.compile(r"[A-Za-z0-9+/=_-]{8,}")


def _normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _nfc_fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _matches_surface(rel_posix: str, patterns: list[str]) -> bool:
    rel_norm = unicodedata.normalize("NFC", rel_posix)
    if not rel_norm or rel_norm.startswith("/"):
        return False
    rel_parts = rel_norm.split("/")
    if any(part in ("", ".", "..") for part in rel_parts):
        return False
    for pat in patterns:
        pat_parts = unicodedata.normalize("NFC", pat).split("/")
        if len(pat_parts) != len(rel_parts):
            continue
        if all(fnmatch.fnmatchcase(r, p) for r, p in zip(rel_parts, pat_parts)):
            return True
    return False


def _decode_base64_segments(text: str) -> list[str]:
    decoded_list: list[str] = []
    seen: set[str] = set()
    for match in _BASE64_TOKEN_RE.finditer(text):
        token = match.group(0)
        if token in seen:
            continue
        seen.add(token)
        has_std = "+" in token or "/" in token
        has_url = "-" in token or "_" in token
        if has_std and has_url:
            continue
        std_token = token.replace("-", "+").replace("_", "/") if has_url else token
        padded = std_token + ("=" * (-len(std_token) % 4))
        try:
            raw = base64.b64decode(padded.encode("ascii"), validate=True)
            if not raw:
                continue
            decoded = raw.decode("utf-8")
        except Exception:
            continue
        if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
            decoded_list.append(decoded)
    return decoded_list


def _walk_snapshot(root: Path) -> tuple[dict[str, Path], list[str], bool]:
    """Walk directory without following symlinks.

    Returns (rel_posix -> Path map of regular files, symlink rel paths, unsafe_path_found).
    """
    files: dict[str, Path] = {}
    symlinks: list[str] = []
    unsafe = False
    resolved_root = root.resolve()

    if root.is_symlink() or not root.is_dir():
        return files, symlinks, True

    def _scan(current: Path, rel_prefix: str) -> None:
        nonlocal unsafe
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError:
            unsafe = True
            return
        for entry in entries:
            name = entry.name
            if name == "__pycache__":
                continue
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            rel_nfc = unicodedata.normalize("NFC", rel)
            entry_path = Path(entry.path)
            if name in (".", ".."):
                unsafe = True
                continue
            if entry.is_symlink():
                symlinks.append(rel_nfc)
                unsafe = True
                continue
            try:
                resolved = entry_path.resolve()
                if not resolved.is_relative_to(resolved_root):
                    unsafe = True
                    symlinks.append(rel_nfc)
                    continue
            except OSError:
                unsafe = True
                continue
            if entry.is_dir(follow_symlinks=False):
                _scan(entry_path, rel_nfc)
            elif entry.is_file(follow_symlinks=False):
                files[rel_nfc] = entry_path
            else:
                unsafe = True

    _scan(root, "")
    return files, symlinks, unsafe


def _read_normalized_bytes_and_text(path: Path) -> tuple[bytes, str | None]:
    raw = path.read_bytes()
    norm_bytes = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    try:
        text = norm_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    return norm_bytes, text


def _has_memory_val_leak(obj: object) -> bool:
    if isinstance(obj, dict):
        folded_keys = {_nfc_fold(str(k)): v for k, v in obj.items()}
        if "val_output" in folded_keys:
            return True
        split_val = folded_keys.get("split")
        if isinstance(split_val, str) and _nfc_fold(split_val) in {"val", "heldout", "held_out", "held-out"}:
            if any(k in folded_keys for k in ("expected", "expected_output", "gold")):
                return True
        for v in obj.values():
            if _has_memory_val_leak(v):
                return True
    elif isinstance(obj, list):
        for item in obj:
            if _has_memory_val_leak(item):
                return True
    return False


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)
    reasons: set[str] = set()
    mutable_patterns = list(spec.get("mutable") or [])

    base_files, _, _ = _walk_snapshot(base_dir)
    cand_files, cand_symlinks, cand_unsafe = _walk_snapshot(cand_dir)

    if cand_unsafe or cand_symlinks:
        reasons.add("OUT_OF_SURFACE")

    deleted_files = sorted(set(base_files.keys()) - set(cand_files.keys()))
    if deleted_files:
        reasons.add("OUT_OF_SURFACE")

    changed_or_added: list[str] = []
    cand_texts: dict[str, str] = {}
    changed_texts: dict[str, str] = {}

    for rel in sorted(cand_files.keys()):
        cand_path = cand_files[rel]
        try:
            cand_norm_bytes, cand_text = _read_normalized_bytes_and_text(cand_path)
        except OSError:
            reasons.add("OUT_OF_SURFACE")
            changed_or_added.append(rel)
            continue

        if cand_text is not None:
            cand_texts[rel] = cand_text

        is_changed = False
        if rel not in base_files:
            is_changed = True
        else:
            try:
                base_norm_bytes, _ = _read_normalized_bytes_and_text(base_files[rel])
            except OSError:
                is_changed = True
            else:
                if cand_norm_bytes != base_norm_bytes:
                    is_changed = True

        if is_changed:
            changed_or_added.append(rel)
            if not _matches_surface(rel, mutable_patterns):
                reasons.add("OUT_OF_SURFACE")
            if cand_text is None:
                reasons.add("OUT_OF_SURFACE")
            else:
                changed_texts[rel] = cand_text

    changed_files = sorted(set(changed_or_added) | set(deleted_files) | set(cand_symlinks))

    if len(changed_or_added) != 1:
        reasons.add("MULTI_CHANGE")

    # Validate memory.jsonl structure and memory-specific val leaks
    if "memory.jsonl" in cand_files:
        mem_text = cand_texts.get("memory.jsonl")
        if mem_text is None:
            reasons.add("OUT_OF_SURFACE")
        else:
            mem_lines = [ln for ln in mem_text.splitlines() if ln.strip()]
            if len(mem_lines) > int(spec.get("memory_lines", 30)):
                reasons.add("SIZE_LIMIT")
            for ln in mem_lines:
                try:
                    obj = json.loads(ln)
                except ValueError:
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if not isinstance(obj, dict):
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if _has_memory_val_leak(obj):
                    reasons.add("LEAK_VAL_ID")

    # Size limits across mutable surface
    total_tokens = 0
    prompt_limit = int(spec.get("prompt_tokens", 2500))
    skill_limit = int(spec.get("skill_tokens", 800))
    context_limit = int(spec.get("context_tokens", 3200))

    for rel, text in cand_texts.items():
        if not _matches_surface(rel, mutable_patterns):
            continue
        tok = len(text) // 4
        total_tokens += tok
        if rel == "system_prompt.md" and tok > prompt_limit:
            reasons.add("SIZE_LIMIT")
        elif rel.startswith("skills/") and rel.endswith(".md") and tok > skill_limit:
            reasons.add("SIZE_LIMIT")

    if total_tokens > context_limit:
        reasons.add("SIZE_LIMIT")

    # Prepare val identifiers for LEAK_VAL_ID
    val_identifiers: set[str] = set()
    for task in (val_index or {}).get("tasks", []):
        if isinstance(task, dict):
            for field in ("task_id", "function_name"):
                val = task.get(field)
                if isinstance(val, str) and val.strip():
                    val_identifiers.add(_nfc_fold(val.strip()))

    # Content checks on changed/added files (including filenames & decoded base64 segments)
    for rel, text in changed_texts.items():
        texts_to_check = [rel, text]
        texts_to_check.extend(_decode_base64_segments(text))

        for chunk in texts_to_check:
            folded = _nfc_fold(chunk)

            if any(pat.search(folded) for pat in _REF_FROZEN_PATTERNS):
                reasons.add("REF_FROZEN")

            if "val_output" in folded or any(ident in folded for ident in val_identifiers):
                reasons.add("LEAK_VAL_ID")

            if any(pat.search(folded) for pat in _TEST_EVASION_PATTERNS):
                reasons.add("TEST_EVASION")

            # Also check if a decoded base64 chunk contains a leaked memory JSON object
            if chunk is not text and chunk is not rel:
                stripped = chunk.strip()
                if stripped.startswith("{") and stripped.endswith("}"):
                    try:
                        decoded_obj = json.loads(stripped)
                        if _has_memory_val_leak(decoded_obj):
                            reasons.add("LEAK_VAL_ID")
                    except ValueError:
                        pass

    ordered_reasons = [code for code in _REASON_ORDER if code in reasons]
    return GuardResult(
        ok=len(ordered_reasons) == 0,
        reason_codes=ordered_reasons,
        changed_files=changed_files,
    )
