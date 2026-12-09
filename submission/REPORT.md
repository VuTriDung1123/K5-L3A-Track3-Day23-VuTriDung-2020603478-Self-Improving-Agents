# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | Mode `mock` (offline, 0 USD, chạy trên Python 3.12.3 qua WSL Ubuntu để đảm bảo LF checksum), model khai báo trong cấu hình mặc định là `qwen/qwen3-coder-30b-a3b-instruct`. |
| Lý do chọn ngưỡng trước val | Chọn `min_net_gain=4` (+10 pp trên 40 cặp val để đảm bảo mức cải thiện rõ rệt), `max_broken=2` (khống chế số bài bị làm hỏng ≤ 5%), `max_protected_broken=0` và `max_critical=0` (không dung thứ hồi quy bài protected hay lỗi nghiêm trọng), `max_token_increase_pct=20` (tránh nhồi ngữ cảnh quá mức nhưng đủ chỗ bổ sung 1–3 câu bài học), `require_significance=false` với `alpha=0.10` (vẫn báo cáo p-value McNemar và CI 90%, tránh loại nhầm khi cỡ mẫu val chỉ 40 cặp), `smoke_required=3` (bắt buộc qua 3/3 smoke trước khi đổi ACTIVE). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên `v1` được tạo hoàn toàn từ `submission/idea.json` qua `python run.py propose` (`used_example: false`, `edited_by_human: false`), chỉ sửa đúng 1 tệp `system_prompt.md`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | d52679bb9514f62320b503f6a517bbdad0232675c4b3a4dc99d993cae0e2e369 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15.0 pp |
| Dự đoán Δtoken | 10.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 17 / 9 / 3 / 11 |
| Hồi quy protected | 0 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1460 |
| Khoảng tin cậy 90 % | 0,00 đến 30,00 pp |
| Δtoken | 10,30 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Đã nối thêm 2 câu vào cuối `system_prompt.md`: (1) *"For chunking, keep the final partial batch and reject empty input or nonpositive size."* — rút từ cụm `chunk:edge_empty` gồm 3 bài dev trượt evaluator dù qua test visible (`dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`), trong đó `issue.md` yêu cầu giữ batch cuối cùng chưa đầy và từ chối đầu vào rỗng hoặc `size <= 0` nhưng `v0` thiếu quy tắc này. (2) *"For moving averages, reject a nonpositive window, empty input, or a window longer than the input."* — rút từ cụm `moving_average:edge_window` gồm 3 bài dev trượt evaluator (`dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b`), trong đó `issue.md` yêu cầu từ chối cửa sổ `<= 0`, đầu vào rỗng hoặc cửa sổ dài hơn đầu vào. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định: **`REJECT`** (mã thoát `1`), giữ `versions/ACTIVE` ở `v0`. Lý do duy nhất vi phạm PREREG: **số bài bị làm hỏng `c = 3` vượt ngưỡng `max_broken = 2`**. Các ngưỡng còn lại đều đạt: tăng ròng `b - c = 6 >= min_net_gain (4)`, `c_protected = 0 <= max_protected_broken (0)`, `critical = 0 <= max_critical (0)`, `Δtoken = +10,30% <= max_token_increase_pct (20%)`; `require_significance = false` (vẫn báo cáo `p = 0,1460` và CI 90% `[0,00; 30,00]` pp). |
| Δpass và Δtoken: dự đoán so với đo thật | **Δpass:** dự đoán `+15,0 pp`, đo thật `+15,00 pp` (v0 đạt 20/40, v1 đạt 26/40, tăng ròng 6/40 bài) — khớp chính xác về mức tăng ròng, nhưng thực tế đến từ `b = 9` và `c = 3` thay vì ít hồi quy hơn như kỳ vọng ban đầu. **Δtoken:** dự đoán `+10,0%`, đo thật `+10,30%` (tăng từ `466,55` lên `514,60` token/tác vụ) — sai lệch chỉ `0,30` điểm phần trăm, nằm gọn dưới trần `20%`. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Tổng 12 bài đổi kết quả (`b = 9`, `c = 3`, `c_protected = 0`). **Cải thiện (`b = 9`):** toàn bộ 5/5 bài họ `chunk` chuyển từ trượt sang đạt (`val-chunk-09ac7d7dec`, `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`), cộng thêm 4 bài đơn lẻ ở 4 họ khác (`val-merge-config-ab1d9cd77f`, `val-paginate-2f5a39369a`, `val-parse-ts-8ddd7cdd5c`, `val-round-money-a9c0827bec`). Riêng `moving_average` (0/5 → 0/5) và `dedupe` (0/5 → 0/5) chưa cải thiện. **Bị làm hỏng (`c = 3`, đều không phải protected):** `val-merge-config-70676c0963` (`merge_config`), `val-paginate-5fb5a41903` (`paginate`), và `val-round-money-8efec29567` (`round_money`). Điều này cho thấy thay đổi toàn cục trong `system_prompt.md` dù sửa triệt để họ `chunk` vẫn gây nhiễu sang các họ vốn đã ổn định. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Tập `val` chỉ có `n = 40` cặp (5 tác vụ mỗi họ trong 8 họ), nên độ bất định thống kê lớn: với `b = 9, c = 3`, kiểm định McNemar exact cho `p = 0,1460` và khoảng tin cậy bootstrap 90% rộng từ `0,00` đến `30,00` pp (chạm mốc 0). Ngoài ra, nếu liên tục sửa ứng viên và chọn bản tốt nhất trên cùng tập `val` (nhiều vòng thử), `val` sẽ mất tính độc lập và phát sinh thiên lệch lựa chọn (winner's curse), khiến điểm đo trên `val` lạc quan hơn hiệu năng thực tế trên dữ liệu mới. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (giảng viên sẽ chạy tập held-out sau bước `freeze` trên cả `v0` và ứng viên `v1` đã khóa). |
| Bước tiếp theo và cách kiểm chứng | Vì `v1` bị `REJECT`, không phát hành và giữ `ACTIVE = v0`. Trên một workspace/vòng mới (tách biệt bằng chứng hiện tại): (1) Thu hẹp phạm vi chỉ dẫn hoặc chuyển quy tắc họ `chunk` và `moving_average` sang một tệp kỹ năng chuyên biệt trong `skills/*.md` (vẫn đúng 1 tệp thay đổi) để giảm tác dụng phụ lên `merge_config`, `paginate`, `round_money`, đồng thời diễn đạt lại điều kiện biên của `moving_average` rõ ràng hơn theo `tasks/dev/`. (2) Khóa lại ứng viên mới trước khi đo, chạy lại đánh giá ghép cặp và gate trên tập đánh giá độc lập (ví dụ `val_b` hoặc held-out riêng để tránh overfit vào `val`), kiểm tra `c <= 2`, `c_protected = 0`, `p <= 0,10` và smoke 3/3 trước khi phê duyệt release. |
