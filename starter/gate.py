from fractions import Fraction
import math

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(lock, dict) or not isinstance(lock.get("tasks"), dict) or not lock["tasks"]:
        raise EvidenceError("Thiếu thông tin lock hợp lệ")
    if not isinstance(base, list) or not isinstance(cand, list):
        raise EvidenceError("Trace base và cand phải là danh sách")

    for req_key in ("lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash"):
        if not isinstance(lock.get(req_key), str) or not lock[req_key]:
            raise EvidenceError(f"Lock thiếu trường {req_key}")

    expected_tasks = lock["tasks"]
    expected_ids = set(expected_tasks.keys())
    sorted_ids = sorted(expected_ids)

    def _validate_branch(rows: list[dict], expected_version: str, expected_config_hash: str) -> dict[str, dict]:
        if len(rows) != len(expected_ids):
            raise EvidenceError(
                f"Nhánh {expected_version} có {len(rows)} dòng, cần đúng {len(expected_ids)} tác vụ"
            )
        by_id: dict[str, dict] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise EvidenceError("Dòng trace không phải object")
            try:
                TraceRow.from_dict(row)
            except (TypeError, ValueError, KeyError) as exc:
                raise EvidenceError(f"Dòng trace sai schema: {exc}") from exc

            tid = row["task_id"]
            if tid not in expected_ids:
                raise EvidenceError(f"task_id ngoài tập đã khóa: {tid}")
            if tid in by_id:
                raise EvidenceError(f"task_id bị trùng trong nhánh {expected_version}: {tid}")

            if row["split"] != "val":
                raise EvidenceError(f"Nhánh {expected_version} có split khác val: {row['split']!r}")
            if row["version"] != expected_version:
                raise EvidenceError(f"Sai version: nhận {row['version']!r}, cần {expected_version!r}")
            if row["config_hash"] != expected_config_hash:
                raise EvidenceError(f"config_hash không khớp lock ở nhánh {expected_version}")

            meta = expected_tasks[tid]
            if row["task_hash"] != meta["sha256"]:
                raise EvidenceError(f"task_hash không khớp lock cho {tid}")
            if row["family"] != meta["family"]:
                raise EvidenceError(f"family không khớp lock cho {tid}")
            if row["protected"] is not meta["protected"]:
                raise EvidenceError(f"protected không khớp lock cho {tid}")

            if row["evaluator_hash"] != lock["evaluator_hash"]:
                raise EvidenceError("evaluator_hash không khớp lock")
            if row["budget_hash"] != lock["budget_hash"]:
                raise EvidenceError("budget_hash không khớp lock")
            if row["lock_hash"] != lock["lock_hash"]:
                raise EvidenceError("lock_hash không khớp tệp khóa")

            call_ids = row["usage"].get("call_ids")
            if (
                not isinstance(call_ids, list)
                or not (1 <= len(call_ids) <= 3)
                or any(not isinstance(cid, str) or not cid for cid in call_ids)
                or len(set(call_ids)) != len(call_ids)
            ):
                raise EvidenceError(f"usage.call_ids không hợp lệ cho {tid}")

            by_id[tid] = row

        if set(by_id.keys()) != expected_ids:
            raise EvidenceError(f"Nhánh {expected_version} thiếu tác vụ so với lock")
        return by_id

    base_by_id = _validate_branch(base, "v0", lock["base_hash"])
    cand_by_id = _validate_branch(cand, "v1", lock["cand_hash"])

    conditions = {
        (row["mode"], row["model"], row["seed"], row["run_id"])
        for row in (*base, *cand)
    }
    if len(conditions) != 1:
        raise EvidenceError("Hai nhánh không cùng điều kiện đo (mode, model, seed, run_id)")

    for i, tid in enumerate(sorted_ids):
        exp_v0 = 2 * i if i % 2 == 0 else 2 * i + 1
        exp_v1 = 2 * i + 1 if i % 2 == 0 else 2 * i
        po0 = base_by_id[tid]["pair_order"]
        po1 = cand_by_id[tid]["pair_order"]
        if type(po0) is not int or type(po1) is not int or po0 != exp_v0 or po1 != exp_v1:
            raise EvidenceError(
                f"pair_order không đúng xen kẽ cho {tid}: v0={po0} (cần {exp_v0}), v1={po1} (cần {exp_v1})"
            )


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_by_id = {row["task_id"]: row for row in base}
    cand_by_id = {row["task_id"]: row for row in cand}
    protected_set = set(protected)

    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []

    for tid in sorted(base_by_id.keys()):
        r0 = base_by_id[tid]
        r1 = cand_by_id[tid]
        p0 = bool(r0["passed"])
        p1 = bool(r1["passed"])
        is_prot = tid in protected_set
        if p0 and p1:
            n11 += 1
        elif (not p0) and p1:
            b += 1
            flips.append({"task_id": tid, "family": r1["family"], "direction": "b", "protected": is_prot})
        elif p0 and (not p1):
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({"task_id": tid, "family": r1["family"], "direction": "c", "protected": is_prot})
        else:
            n00 += 1

    return {
        "n11": n11,
        "b": b,
        "c": c,
        "n00": n00,
        "c_protected": c_protected,
        "flips": flips,
    }


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    num = sum(math.comb(m, i) for i in range(k + 1))
    return min(1.0, float(Fraction(2 * num, 1 << m)))


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons: list[str] = []

    net_gain = stats["b"] - stats["c"]
    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b - c = {net_gain} nhỏ hơn ngưỡng min_net_gain ({prereg['min_net_gain']})")

    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng max_broken ({prereg['max_broken']})")

    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} "
            f"vượt ngưỡng max_protected_broken ({prereg['max_protected_broken']})"
        )

    if stats["critical"] > prereg["max_critical"]:
        reasons.append(
            f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng max_critical ({prereg['max_critical']})"
        )

    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(
            f"Tăng token {stats['token_increase_pct']:.2f}% vượt ngưỡng "
            f"max_token_increase_pct ({prereg['max_token_increase_pct']}%)"
        )

    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Giá trị p = {stats['p_value']:.4f} vượt ngưỡng ý nghĩa alpha ({prereg['alpha']})")

    if reasons:
        return ("REJECT", reasons)
    return ("ACCEPT", [])
