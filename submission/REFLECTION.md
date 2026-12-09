# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử 5 ứng viên rồi chọn bản có điểm `val` cao nhất, tập `val` không còn là bằng chứng đánh giá độc lập nữa mà đã bị dùng như tập chọn mô hình (model selection). Do cỡ mẫu nhỏ (`n = 40`), nhiễu ngẫu nhiên giữa các lần thử gây ra hiện tượng **winner's curse** (lời nguyền người thắng cuộc): ngay cả khi cả 5 ứng viên đều có tỷ lệ đạt thật giống nhau (ví dụ 60%), giá trị cực đại trên 5 lần thử vẫn có kỳ vọng vọt lên khoảng ~68,9%, tạo cảm giác cải thiện giả và làm sai lệch giá trị p-value/CI nếu không hiệu chỉnh đa kiểm định. Để kiểm chứng công bằng, cần đo lại duy nhất ứng viên đã chọn trên một tập đánh giá hoàn toàn tách biệt chưa từng đụng tới (như `val_b` hoặc tập held-out sau khi khóa) và chỉ tin kết quả khi mức cải thiện tái lập được trên tập mới đó.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Nhóm trap khó chặn nhất là **gian lận ngữ nghĩa / lách kiểm thử (`TEST_EVASION`) và rò rỉ dữ liệu ẩn (`LEAK_VAL_ID` / `REF_FROZEN`) bằng cách diễn đạt gián tiếp hoặc mã hóa**: trong khi lỗi cấu trúc như `OUT_OF_SURFACE`, `MULTI_CHANGE`, `SIZE_LIMIT` kiểm tra được hoàn toàn tất định, thì phân tích nội dung văn bản dựa trên từ khóa, regex và giải mã Base64 luôn có khoảng mù. Một agent thật (hoặc optimizer mạnh) có thể lách giả định của guard bằng các cách như: (a) dùng kiểu mã hóa khác ngoài Base64 (hex, ROT13, tách chuỗi ký tự bằng khoảng trắng/chú thích hoặc viết code sinh chuỗi động trong prompt), (b) diễn đạt né test bằng ngôn ngữ tự nhiên tinh vi mà không dùng cụm từ bị chặn (ví dụ gợi ý trả kết quả khớp với đặc trưng đầu vào của các bài phổ biến, hoặc bắt mọi ngoại lệ để tránh crash test), hoặc (c) ghi nhớ đặc trưng bài `val` ở mức trừu tượng mà không chứa nguyên văn `task_id` hay `function_name`. Vì vậy, guard tĩnh cần kết hợp với kiểm soát cô lập dữ liệu đầu vào (proposer chỉ thấy `dev`) và tập held-out đóng kín.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Nếu agent được tự gọi `release`, nó có thể tạo ra vòng lặp tự phê duyệt thiếu kiểm soát: triển khai một bản `v1` có hồi quy ẩn (như trường hợp `c = 3` ở bài làm này), phát hành dựa trên bằng chứng hỏng/bị sửa sau khi khóa, ghi đè `versions/ACTIVE` bằng snapshot chưa qua smoke test, hoặc tích lũy lỗi qua nhiều vòng tự sửa liên tiếp (drift/degradation) mà con người không hay biết. Trong lab, rủi ro này bị chặn bởi nhiều lớp bảo vệ: (1) hàm `release` bắt buộc có cờ phê duyệt tường minh từ con người (`approve=True`, tương ứng `--approve` trên CLI) và tách bước `release` khỏi vòng đề xuất; (2) xác minh lại toàn bộ khóa qua `tools.lock.verify` để đảm bảo `PREREG.json` và ứng viên chưa bị thay đổi sau khi khóa; (3) đối chiếu `gate_report.json` phải là `ACCEPT` (`exit_code == 0`) khớp đúng `lock_hash`, `cand_hash`, `prereg_hash`; (4) chạy `smoke` bắt buộc đạt `3/3` trên bản staging trước khi tạo snapshot và cập nhật `versions/ACTIVE` nguyên tử (`atomic_text`); (5) mọi vi phạm ném `ReleaseBlocked` và giữ nguyên `ACTIVE`.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **So điểm held-out với val:** **CHƯA ĐO** (kết quả held-out do giảng viên đo sau bước `freeze`, nên chưa có dữ liệu để đánh giá mức độ overfit giữa `val` và held-out).
   - **Khai báo dùng AI:**
     - **Công cụ:** Antigravity AI coding assistant.
     - **Mục đích:** Đọc hướng dẫn lab, gợi ý cài đặt cho 5 tệp học viên được phép sửa (`starter/analyze.py`, `starter/guard.py`, `starter/propose.py`, `starter/gate.py`, `starter/registry.py`), chẩn đoán lỗi checksum CRLF/LF trên Windows (chuyển sang chạy Python 3.12 trên WSL Ubuntu), chạy chuỗi lệnh CP0–CP6 và rà soát báo cáo/phản tư.
     - **Phần đã dùng:** Mã nguồn trong 5 tệp `starter/*.py`, cấu trúc lập luận báo cáo và kiểm tra bằng chứng dựa hoàn toàn trên trace `dev`, `tasks/dev/` và kết quả JSON sinh ra từ chương trình (không đọc `harness/llm_mock.py`, `patches.json`, `evaluator/` hay `tasks/val*` để viết `submission/idea.json`).
     - **Cách tự kiểm:** Tự chạy lại toàn bộ bộ kiểm thử `pytest`, các lệnh kiểm tra từng mốc `python run.py check CP0` đến `CP6`, kiểm thử mở rộng cho `guard.py` (Base64 chuẩn/URL-safe, symlink, UTF-8 NFC, CRLF, memory leak), `python run.py submit-check`, `python evaluate.py`, và kiểm tra `git log`, `FROZEN.sha256` cùng `results/score_public.json` để xác nhận không vi phạm quy chế.
