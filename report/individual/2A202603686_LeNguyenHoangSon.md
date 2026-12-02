# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Lê Nguyễn Hoàng Sơn
- MSSV: 2A202603686
- Link repo và commit code đã chạy: https://github.com/SonLNH19/K5-L3A-Track3-Day18-LeNguyenHoangSon-2A202603686-MemorySystems4Agent · commit `71c9e60`
- Môi trường: Windows 11 Pro, PowerShell 5.1, `.venv` Python 3.12.10 (pytest 8.4.2, python-dotenv 1.0.1, tabulate 0.9.0). Chạy offline, không cần API key.
- Lệnh:

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r lab/config/requirements.txt
$py = '.\.venv\Scripts\python.exe'
& $py lab/tools/check_frozen.py
& $py lab/tools/test_lab.py lab/tests/autograder -q 2>&1 | Tee-Object lab/results/pytest-core.txt
& $py lab/tools/test_lab.py lab/tests/student -q 2>&1 | Tee-Object lab/results/pytest-student.txt
& $py lab/src/benchmark.py 2>&1 | Tee-Object lab/results/benchmark.txt
```

## Thiết kế CP1–CP3

**Ba lớp nhớ**

| Lớp | Nơi lưu | Vòng đời | Code |
|---|---|---|---|
| Short-term (recent) | `CompactMemoryManager.state[user::thread]["messages"]` | Trong một thread, trong RAM | `memory_store.py` · `CompactMemoryManager.append` |
| Compact summary | `state[...]["summary"]` | Trong một thread, nén prefix cũ | `summarize_messages`, `_merge_summaries` |
| Persistent profile | `<state_dir>/profiles/<user_id viết thường>-<sha256(user_id)[:12]>/User.md` | Qua thread và qua instance mới | `UserProfileStore`, `upsert_facts` |

- **Estimator** (`estimate_tokens`): `ceil(len(text.strip()) / 4)`, chuỗi rỗng/trắng trả `0`. Hai agent và benchmark dùng chung hàm này.
- **Định dạng `User.md`**: markdown với tiêu đề `# User profile` và mỗi fact là một dòng `- key: value` (key theo `PROFILE_FIELDS`). `facts()` đọc lại dòng fact; `upsert_facts()` giữ nguyên các dòng không phải fact. Field thường (`name`, `location`, `profession`, `favorite_*`, `pet`) bị **ghi đè**, nên khi có correction, giá trị cũ bị loại khỏi phần fact hiện hành. Riêng `response_style` và `interests` được **tích lũy**, giữ tối đa 3 ghi chú mới nhất, ngăn bằng `|`.
- **Đường dẫn an toàn** (`path_for`): user id chỉ được chứa `[A-Za-z0-9_-]` và dài tối đa 64 ký tự. Id khác (`../../outside`, `C:/outside`…) bị từ chối bằng `ValueError`, nên không thể thoát khỏi `root_dir`. Tên thư mục là id viết thường cộng 12 ký tự hex của SHA-256 trên id gốc. Nhờ vậy `demo_a` và `DEMO_A` vẫn ra hai thư mục khác nhau trên hệ thống file không phân biệt hoa thường như Windows (trước đây hai id này dùng chung một file). `edit_text` dùng `replace(..., 1)` và trả `False` khi không tìm thấy chuỗi.
- **Trích fact** (`extract_profile_updates`):
  1. Tách câu bằng `split_sentences`, bỏ câu hỏi/yêu cầu (`is_question`): câu kết thúc bằng `?`, câu chứa "gì / là ai / thế nào / ở đâu", câu bắt đầu bằng "nhắc / tóm tắt…" hoặc chứa "nhắc lại giúp".
  2. Với nơi ở và nghề nghiệp, tách tiếp câu thành mệnh đề theo `, ; :` và các liên từ `chứ / nhưng / dù / mà`. Mệnh đề chứa từ phủ định/nhiễu ("không", "chỉ là", "đùa", "trước đó", "lúc đầu", "đừng", "nếu", "ví dụ cũ") bị bỏ. Với nơi ở, mệnh đề có ngữ cảnh di chuyển tạm thời ("họp", "công tác", "du lịch", "tuần sau", "sẽ", "bay ra"…) cũng bị bỏ, nên câu "Tuần sau mình đi họp ở Hà Nội" không ghi đè nơi ở. Địa danh đứng sau "từ" ("từ Huế sang Đà Nẵng") được coi là giá trị cũ. Mệnh đề hợp lệ phải có động từ "ở / sống", hoặc với nghề nghiệp là "làm / nghề / là / chuyển sang". Kết quả lấy giá trị hợp lệ cuối cùng.
  3. Các field khác dùng regex: tên (`tên (mình) là X`), đồ uống/món ăn (`... yêu thích là X`), thú cưng (`nuôi ... X`), sở thích (`mình (vẫn/còn/đang) thích|quan tâm ... X`, không khớp "không thích" hay "yêu thích"), style (đoạn từ "trả lời" trở đi, chỉ lấy khi có mô tả như "ngắn / gọn / bullet / ví dụ / cấu trúc"). Với tên, món/đồ uống yêu thích và thú cưng, `_negated_before` bỏ kết quả khi trong cùng mệnh đề có từ phủ định đứng trước, ví dụ "Mình không nuôi mèo".
- **Compact** (`CompactMemoryManager.append`): sau mỗi lần append, đo `summary + messages`. Nếu vượt `threshold_tokens` và còn prefix ngoài `keep_messages` message cuối, prefix được nén vào summary và counter tăng 1. Summary gồm dòng `- [fact] key: value` (fact trích từ message user) và tối đa 6 dòng `- [note] role: snippet ≤ 80 ký tự`. `_merge_summaries` kế thừa summary cũ: fact giữ theo key (giá trị mới thắng), note giữ 6 dòng cuối, nên summary có kích thước gần như cố định và fact từ lần nén đầu vẫn còn.
- **Tách user/thread**: cả hai agent dùng khóa nội bộ `user_id::thread_id` cho lịch sử/compact. Counter công khai vẫn nhận `thread_id` và cộng mọi khóa thuộc thread đó.
- **Baseline** (`agent_baseline.py`): prompt của một lượt = tổng estimator của lịch sử thread + user hiện tại (đúng một lần). Câu trả lời trích fact từ các message user *trong thread đó*, nên thread mới không có fact. Baseline không tạo `User.md`, và memory growth/compaction bằng 0.
- **Advanced** (`agent_advanced.py`): (1) trích fact rồi `upsert_facts` vào `User.md` của đúng user, (2) append user vào compact memory, (3) prompt = `User.md` + summary + recent (user hiện tại đã nằm trong recent; chỉ khi đã bị nén ra ngoài mới cộng riêng), (4) trả lời bằng `compose_answer` từ đúng ba lớp đã được đo trong prompt: fact trong summary (`summary_facts`), rồi fact trích từ message user trong recent, rồi fact trong `User.md` ghi đè lên, vì profile là fact hiện hành và thắng khi có xung đột, (5) append assistant và cập nhật counter. Instance mới đọc lại `User.md` từ cùng `state_dir`.
- **Response offline** (`compose_answer`): câu khẳng định được trả "Mình đã ghi nhận.". Câu hỏi được dò từ khóa field ("tên", "ở đâu / sống / nơi ở", "nghề", "style / kiểu trả lời", "quan tâm", "đồ uống", "món ăn", "nuôi") và trả `Nhãn: giá trị`, chỉ cho field được hỏi. Nhờ vậy câu trả lời không nhắc lại giá trị cũ hoặc thông tin nhiễu.

## Hai bảng benchmark CP4

Nguồn: [lab/results/benchmark.txt](../../lab/results/benchmark.txt) (compact threshold 600 tokens, keep 4 messages).

**Standard (`conversations.json`): 10 conversation, 101 lượt, 14 câu recall**

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---|---|---|---|---|---|
| Baseline | 2544 | 10960 | 0.000 | 0.00 | 0 | 0 |
| Advanced | 2702 | 22753 | 1.000 | 5.00 | 569 | 0 |

**Long-Context Stress (`advanced_long_context.json`): 1 conversation, 16 lượt, 3 câu recall**

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
|---|---|---|---|---|---|---|
| Baseline | 2574 | 21446 | 0.000 | 0.00 | 0 | 0 |
| Advanced | 2697 | 9984 | 1.000 | 5.00 | 740 | 10 |

**Giao thức đo** (`run_agent_benchmark`, `main`):
- Mỗi suite và mỗi agent có `TemporaryDirectory` riêng, tạo qua `dataclasses.replace(config, state_dir=...)` và tự dọn sau khi chạy. Agent luôn được tạo với `force_offline=True`. Hai agent nhận dữ liệu theo cùng thứ tự.
- Mỗi conversation có một training thread `<id>::train`. Nạp xong conversation thì hỏi recall ngay, mỗi câu dùng một thread mới `<id>::recall-<i>`. Agent chỉ nhận `user_id`, `thread_id` và câu hỏi; `expected_contains` chỉ dùng khi chấm. Profile được giữ qua các conversation trong cùng suite.
- *Agent tokens only*: tổng `token_usage` (estimator của user + assistant) trên mọi thread training và recall. *Prompt tokens processed*: tổng `prompt_token_usage` trên cùng các thread. *Compactions*: tổng trên mọi thread. *Memory growth*: tổng `file_size` sau trừ trước, tính trên mọi user của suite.
- *Recall* (`recall_points`): chuẩn hóa NFC + `casefold()` cho cả câu trả lời và chuỗi kỳ vọng. Đủ hết được 1, khớp một phần được 0.5, không khớp hoặc expected rỗng được 0. Điểm của suite là trung bình theo câu.
- *Quality* (`heuristic_quality`) = `5 × recall_points`, lấy trung bình. Giới hạn: công thức này chỉ đổi thang recall sang 0–5, không đánh giá văn phong, độ dài hay tính tự nhiên.
- **Lặp lại**: chạy `benchmark.py` lần hai, so bằng `Compare-Object (Get-Content lab/results/benchmark.txt) $rerun -SyncWindow 0` → 0 dòng khác biệt, cả hai lần exit code 0. Kết quả xác định vì không có ngẫu nhiên, và state tạm không được in ra.

## Phân tích và test CP5

- **Recall qua instance mới**: Baseline đạt 0 ở cả hai suite vì mọi câu recall chạy trên thread mới không có lịch sử. Advanced đạt 1.0 vì fact nằm trong `User.md` trên đĩa, nên instance mới hay thread mới vẫn đọc được. Các correction đều đúng: Đà Nẵng → Huế và backend → MLOps engineer (Standard), Huế → Đà Nẵng (Stress). Nhiễu "Hà Nội chỉ là nơi đi họp" và "product manager chỉ là câu đùa" không được ghi vào profile.
- **Hội thoại ngắn tốn hơn**: ở Standard, Advanced xử lý 22753 prompt token, gấp khoảng 2.08 lần Baseline (10960). Mỗi training thread chỉ có 10–11 lượt ngắn nên tổng chưa vượt ngưỡng 600 token, do đó có 0 compaction. Trong khi đó, `User.md` (khoảng 140 token ở cuối suite) được chèn vào mọi lượt, kể cả 14 lượt recall. Agent tokens của Advanced cũng nhỉnh hơn (2702 so với 2544) vì câu trả lời recall chứa các fact.
- **Hội thoại dài**: ở Stress, mỗi lượt dài khoảng 150–200 token. Prompt của Baseline tăng tuyến tính theo lịch sử nên tổng tăng theo bậc hai, đạt 21446. Advanced compact 10 lần và chỉ mang theo profile + summary (fact + 6 note ngắn) + 4 message gần nhất, nên tổng còn 9984, giảm khoảng 53%.
- **Memory growth**: 569 byte (Standard) và 740 byte (Stress). File không tăng vô hạn vì field thường bị ghi đè và field tích lũy chỉ giữ 3 ghi chú. Tuy vậy, chi phí này được trả ở *mọi* lượt prompt, nên profile càng dài thì hội thoại ngắn càng thiệt.
- **Rủi ro**:
  - Summary chỉ giữ fact khớp regex cùng 6 snippet 80 ký tự, nên chi tiết như số liệu tin tức hay lập luận trong stress test bị mất sau khi nén.
  - Profile có thể giữ fact sai nếu câu nói lách luật. Ví dụ "Mình làm ở Huế" (nơi làm việc, không phải nơi ở) vẫn được ghi là nơi ở. Câu phủ định mà không có từ khóa trong danh sách sẽ không bị chặn. Ghi chú sở thích đôi khi bị cắt lệch, ví dụ "nhất tới cách biến thông tin…".
  - Style và interests chỉ tích lũy, nên câu kiểu "đừng dùng bullet nữa" không xóa được ghi chú cũ.
- **Giới hạn so khớp chuỗi**: recall chỉ kiểm tra chuỗi con. Câu trả lời nói "kỹ sư MLOps" sẽ bị chấm 0 dù đúng nghĩa; ngược lại, một câu dài liệt kê nhiều giá trị (kể cả sai) vẫn có thể được điểm. Đó là lý do câu trả lời được thiết kế chỉ chứa field được hỏi.

**Test cá nhân** ([lab/tests/student/test_agents.py](../../lab/tests/student/test_agents.py), log [pytest-student.txt](../../lab/results/pytest-student.txt): 7 passed). Gồm bốn test bắt buộc và ba test hồi quy cho các lỗi ở mục dưới:

| Test | Kiểm tra |
|---|---|
| `test_user_markdown_read_write_edit` | Đọc file chưa có trả `""`, write trả đúng path `User.md`, edit chỉ thay lần đầu khi chuỗi "Huế" xuất hiện 2 lần, edit chuỗi vắng mặt trả `False`, user khác không đổi, `file_size` đúng byte UTF-8, `upsert_facts` ghi đè location khi có correction, id `../outside` bị `ValueError` |
| `test_compact_trigger` | Chưa vượt ngưỡng thì counter bằng 0. Sau message dài, có ≥ 2 lần nén, recent giữ nguyên 2 message cuối đúng thứ tự, "Ngọc An" từ lần nén đầu vẫn còn trong summary, thread khác không bị ảnh hưởng |
| `test_cross_session_recall` | Ca ngoài dataset (Hà Nội → Cần Thơ, nhiễu "Đà Lạt chỉ là nơi đi du lịch"). Advanced restart trả "Hoàng Sơn" và "Cần Thơ", không còn "Hà Nội" hay "Đà Lạt". Baseline nhớ trong cùng thread, quên ở thread mới |
| `test_compact_reduces_prompt_load_on_long_thread` | 25 lượt dài: Advanced có compaction, prompt dương và nhỏ hơn Baseline |
| `test_case_insensitive_ids_do_not_share_profile` | `demo_a` và `DEMO_A` có thư mục khác nhau (so sánh sau `casefold`) và đọc lại đúng hồ sơ riêng |
| `test_travel_and_negation_do_not_overwrite_facts` | Sau "Tuần sau mình đi họp ở Hà Nội" và "Mình không nuôi mèo", instance mới vẫn trả Huế và corgi, không có Hà Nội hay mèo |
| `test_answer_uses_recent_and_summary_context` | Fact chỉ có trong summary (mèo) và chỉ có trong recent (Thu Hà) đều được trả lời. Khi recent mâu thuẫn với profile, profile (Huế) thắng |

Log core: [pytest-core.txt](../../lab/results/pytest-core.txt), 27 passed. Toàn bộ suite: 54 passed. `check_frozen.py`: 39/39 file khóa khớp.

**Lỗi thực sự gặp và cách sửa**: lần chạy benchmark đầu, Stress của Advanced chỉ đạt recall 0.667. Khi in câu trả lời từng câu, câu "Sang thread mới rồi, nhắc lại giúp mình tên, …" nhận được "Mình đã ghi nhận.". Nguyên nhân là câu kết thúc bằng dấu chấm, còn `is_question` chỉ nhận tiền tố "nhắc…" ở *đầu* câu. Mình sửa bằng cách thêm `_REQUEST_PHRASES = ("nhắc lại giúp", "hãy nhắc")` để nhận yêu cầu ở bất kỳ vị trí nào trong câu. Chạy lại: Stress recall đạt 1.000, Standard vẫn 1.000, và 51 test vẫn pass.

**Các lỗi tìm thêm qua review và cách sửa** (mỗi lỗi có một test hồi quy ở bảng trên):
1. *Trùng hồ sơ trên Windows*: `path_for` dùng nguyên `user_id` làm tên thư mục, nên `demo_a` và `DEMO_A` trỏ tới cùng một file. Đọc `demo_a` lại nhận fact của `DEMO_A`. Cách sửa: thêm hậu tố SHA-256 của id gốc vào tên thư mục.
2. *Nhiễu ghi đè fact đúng*: câu "Tuần sau mình đi họp ở Hà Nội." có chữ "ở" nên bị coi là nơi ở, và câu "Mình không nuôi mèo." bị lưu thành `pet = mèo`. Cách sửa: thêm danh sách từ di chuyển tạm thời cho nơi ở, và thêm `_negated_before` cho tên, món/đồ uống yêu thích, thú cưng.
3. *Prompt đo một đằng, trả lời một nẻo*: `prompt_token_usage` cộng token của profile + summary + recent, nhưng `_offline_response` chỉ đọc `User.md`. Kết quả là fact chỉ có trong summary hoặc recent bị trả "chưa có thông tin", và chỉ số *Prompt tokens processed* không phản ánh context thực sự được dùng. Cách sửa: câu trả lời dùng cả ba lớp, profile thắng khi có xung đột.

Sau ba lần sửa: 54 test pass, FROZEN 39/39 khớp. Benchmark chạy lại cho đúng các số như cũ (dataset không có ca nào chạm vào ba lỗi này), và hai lần chạy vẫn giống nhau.

## Bonus và tự đánh giá

Không thực hiện bonus (B1 confidence threshold, B2 memory decay, B3 live mode). Core luôn chạy offline; `_maybe_build_langchain_agent` giữ nguyên.

| Mã | Tự chấm | Ghi chú |
|---|---:|---|
| C1 | 5/5 | Estimator dùng chung, chuỗi trắng trả 0 |
| C2 | 10/10 | CRUD, edit một lần, chặn path traversal |
| C3 | 15/15 | Compact thật, recent nguyên, summary kế thừa fact |
| C4 | 10/10 | Nhớ trong thread, quên ở thread mới, đủ counter |
| C5 | 15/15 | Đọc lại từ đĩa, prompt gồm profile + summary + recent |
| C6 | 9/10 | Correction và nhiễu đúng trên dataset/test; luật phủ định dựa trên từ khóa nên còn giòn |
| C7 | 10/10 | Đủ 6 chỉ số, recall chuẩn hóa NFC/casefold, quality 0–5 |
| C8 | 10/10 | State sạch, recall đúng thời điểm, hai lần chạy giống nhau |
| C9 | 5/5 | Bốn test bắt buộc và ba test hồi quy, đều có assertion hành vi |
| C10 | 9/10 | Đủ nội dung; cần điền link repo và commit |
| **Tổng** | **98/100** | Bonus 0/10 |

## AI, tài liệu tham khảo và khó khăn

- **Công cụ AI**: Claude Code (Anthropic) hỗ trợ đọc đề, gợi ý code của `memory_store.py`, `agent_baseline.py`, `agent_advanced.py`, `benchmark.py`, `test_agents.py`. Số liệu trong báo cáo lấy từ log chạy thật trên máy, không do AI tự đặt ra.
- **Tự kiểm chứng**: chạy autograder, test cá nhân, `check_frozen.py`, benchmark hai lần với `Compare-Object`, và in câu trả lời từng câu recall để đối chiếu với `expected_contains`. Mình cần tự đọc và giải thích được từng hàm (regex phủ định, merge summary, cách đếm prompt) trước khi nộp.
- **Tài liệu**: README, `docs/student_guide.md`, `docs/contracts.md`, `docs/CHECKPOINTS.md`, `lab/src/README.md`, autograder `lab/tests/autograder/test_lab.py`, `vi_text.py`.
- **Khó khăn**:
  - Phân biệt địa danh là nơi ở hay chỉ là nhiễu/giá trị cũ trong cùng một câu. Cách giải quyết là tách mệnh đề, dùng từ khóa phủ định và luật "từ X sang Y".
  - Câu hỏi recall đôi khi viết dưới dạng câu mệnh lệnh kết thúc bằng dấu chấm.
  