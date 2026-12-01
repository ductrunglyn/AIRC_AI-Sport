# AgonUp: báo cáo việc khách yêu cầu và phần làm thêm

Ngày 06/11/2026.

Hai việc khách giao đã xong: rà bảo mật và lỗi code backoffice + API (tìm ra 4 lỗi mức Cao), và phần AI theo mục 10 của đặc tả, ghi đúng 4 module vào bảng `ai_analyses` của khách. Bên mình làm thêm chấm điểm kỹ năng, kiểm luật, trang demo real-time và đo độ chính xác trên 24 video có nhãn.

| Việc | Loại | Kết quả chính |
| --- | --- | --- |
| A1. Rà bảo mật và lỗi code backoffice + API | Khách yêu cầu | 4 Cao, 11 Trung bình, 12 Thấp, 1 thư viện; 32 test chứng minh, cả bộ 206/206 đạt |
| A2. Bốn module AI | Khách yêu cầu | Đúng định dạng của khách; trong nhà / ngoài trời đúng 24/24 video, số người 16/21 |
| A3. Lưu kết quả vào `ai_analyses` | Khách yêu cầu | Chạy thật trên MySQL với schema của khách: 36/36 dòng hoàn tất |
| B1. Điểm kỹ năng và luật | Làm thêm | 15 video Data: điểm từng người lệch trung bình 10,1/100; luật kết luận sai dưới 1 % |
| B2. Trang demo real-time | Làm thêm | Tiếng Anh, giao diện theo backoffice của khách, mở được qua link public có khoá |
| B3. Đánh giá độ chính xác | Làm thêm | Nhận ra cú ném F1 0,94, đoán đúng vào hay trượt 89 % trên 28 video |

Chi phí API khoảng $0,03–0,05 mỗi video cho đủ 4 module và điểm real-time.

## Phần A. Việc khách yêu cầu

Khách giao hai việc qua tin nhắn và đặc tả backoffice: rà bảo mật và lỗi trong code backoffice + API mobile mà khách tự viết ("It is mostly done with Claude, so we have to check security and bugs"), và phần AI phân tích video ở mục 10 của đặc tả. Khách dặn không làm thay backoffice và API; bên mình không sửa dòng code nào của khách.

| Yêu cầu trong đặc tả §10 | Đáp ứng ở đâu |
| --- | --- |
| Tự động phân tích video được nhận, theo các module bật cho từng khách | Worker lấy việc từ bảng `ai_analyses` (A3) |
| Xử lý chạy nền, không chặn việc đăng video, không đổi xếp hạng | Dịch vụ riêng, chỉ ghi vào `ai_analyses` (A3) |
| Trạng thái Queued, Processing, Completed, Failed, Not analyzable | Đủ 5 trạng thái (A3) |
| Lưu ngày phân tích, module, phiên bản model, thuộc tính, độ tin cậy | `analyzed_at`, `model_version`, `attributes_json`, `confidence_json` (A3) |
| Chạy lại thì thay kết quả cũ, không đếm một video hai lần | Ghi đè đúng dòng cũ (A3) |
| Nhận diện môi trường, sản phẩm và thương hiệu, người, hoạt động; trả Unknown khi không xác định được | 4 module (A2) |
| Không suy đặc điểm nhân khẩu từ khuôn mặt; trong nhà / ngoài trời không biến thành địa điểm hay quốc tịch | Prompt không hỏi các điều này, bộ chuẩn hoá chỉ giữ các giá trị cho phép (A2) |

### A1. Rà bảo mật và lỗi code backoffice, API

Rà xong toàn bộ repo `qrsimpleinc/agonup-backoffice` (commit `ef51230`) trong 3 lượt, ngày 04–06/11: tìm ra 4 lỗi mức Cao, 11 Trung bình, 12 Thấp và 1 thư viện dính lỗi bảo mật đã công bố.

Cách làm:

1. Đọc code toàn bộ ứng dụng, theo danh sách kiểm rút từ chính tài liệu của khách (phân quyền giữa các tổ chức, đăng nhập, upload, quota, worker AI…).
2. Chạy ứng dụng trong Docker (PHP 8.4, MySQL 8.4, chỉ dữ liệu seed, không dùng dữ liệu thật). Bộ test của khách: 174/174 đạt, thêm 4/4 test chạy song song.
3. Viết 32 test chứng minh lỗi. Quy ước: test đạt khi lỗi còn tồn tại; khách sửa lỗi thì test đỏ, đảo điều kiện là thành test hồi quy. Cả bộ 206/206 đạt.
4. Chạy `composer audit` và `npm audit`.

| Mức | Số lỗi | Ví dụ |
| --- | --- | --- |
| Cao | 4 | Lệnh nhập dữ liệu từ app cũ ghi đè tài khoản trùng id, khiến người dùng app cũ vào được trang quản trị (C4); 3 lỗi ở đường upload và xử lý video (C1–C3) |
| Trung bình | 11 | Lộ dữ liệu giữa hai khách hàng trên các trang chỉ đọc (T1); thu hồi quyền không có hiệu lực ngay trên trang đang mở (T9); mã khôi phục 2FA hiện ra mà không hỏi lại mật khẩu (T13) |
| Thấp | 12 | Mã truy cập challenge lưu bằng SHA-256 không salt; link nhà tài trợ nhận `javascript:` |
| Thư viện | 1 | `symfony/mime` 8.1.7 dính CVE-2026-45070, cần nâng lên 8.1.10 |

Những phần khách làm tốt: kiểm quyền khi ghi dữ liệu, giao dịch quota (khoá dòng, khoá lũy đẳng), nâng cấp hash mật khẩu cũ, giới hạn tần suất, CSP, xuất CSV. Không thấy SQL injection, không có khoá bí mật nào bị commit.

Tài liệu: báo cáo tiếng Việt [REVIEW_2026-11-04.md](REVIEW_2026-11-04.md), bản tiếng Anh để gửi khách [SECURITY_REVIEW_EN.md](SECURITY_REVIEW_EN.md), test chứng minh trong [review-tests/](review-tests/). Chi tiết cách tái hiện từng lỗi chỉ nằm trong các file đó, không đưa vào đây.

### A2. Bốn module AI, đúng định dạng của khách

Dịch vụ trả đúng 4 module và đúng các khoá, giá trị mà `ClaudeVisionAnalyzer.php` của khách đang ghi vào `attributes_json`, nên backoffice của khách đọc được ngay. Trên 24 video có nhãn: trong nhà / ngoài trời đúng 24/24, số người đúng 16/21.

| Module | Giá trị trả về |
| --- | --- |
| environment | `setting`: indoor, outdoor, unknown; `context`: court, gym, home, street, field, pool, studio, other, unknown |
| products_brands | `brands`: danh sách thương hiệu; `products`: danh sách sản phẩm |
| people | `participation`: solo, multiple, unknown; `count`: số người hoặc trống |
| activity | `activity`: một giá trị trong bộ từ cố định (basketball shooting, football juggling…), không rõ thì unknown |

Khác bộ phân tích của khách:

- **Xem cả video**, không chỉ 1 ảnh thumbnail ở giây 1: 16 khung hình cho bối cảnh, 1 khung mỗi giây cho thương hiệu. Thương hiệu xuất hiện ở giây 30 vẫn bắt được.
- **Hoạt động dùng bộ từ cố định.** Trang Insights của khách gom theo đúng chuỗi, nên chữ tự do như "free throw" và "free throws" sẽ tách một hoạt động thành hai dòng.
- **Kiểm đầu ra trước khi ghi:** bỏ khoá lạ, ép giá trị về danh sách cho phép, bỏ ký tự điều khiển và thẻ HTML. Chữ trong video không lái được kết quả. Đây cũng là bản vá cho lỗi T6 ở phần rà bảo mật.
- **Thương hiệu:** bỏ watermark nền tảng (TikTok, tên người đăng) và các thương hiệu model chỉ đoán với độ tin cậy thấp.

### A3. Lưu kết quả vào bảng `ai_analyses`

Worker Python lấy việc từ bảng `ai_analyses` của khách và ghi kết quả vào đúng bảng đó. Đã chạy thật trên MySQL 8.4 với đúng schema của khách: 9 video, 36/36 dòng `completed` trong 268 giây.

- **Lấy việc** giống worker PHP của khách: `FOR UPDATE SKIP LOCKED`, nhiều worker chạy song song không tranh nhau, tối đa 3 lần thử.
- **Trạng thái** đúng 5 giá trị của đặc tả: queued, processing, completed, failed, not_analyzable.
- **Lưu kèm kết quả:** `attributes_json`, `confidence_json`, `model_version`, `analyzed_at`, `last_error`. Chạy lại thì ghi đè kết quả cũ, không tạo dòng mới.
- **Thêm so với worker của khách:** gom 4 module của cùng một video vào một lượt phân tích; không nhận video còn đang xử lý; tự đưa dòng kẹt ở `processing` quá 15 phút về hàng đợi; chỉ ghi khi dòng vẫn đang ở `processing`, nên hai worker không ghi đè nhau.
- **Video** đọc từ thư mục local, chặn đường dẫn thoát ra ngoài thư mục.

Test worker trên MySQL thật nằm trong `tests/test_agonup_worker.py`, chạy khi có biến `AGONUP_TEST_DB_HOST`.

## Phần B. Phần làm thêm

Ba phần dưới đây khách chưa yêu cầu; bên mình làm thêm theo quyết định của bạn ngày 05/11. Chấm điểm kỹ năng và kiểm luật thuộc mục 13 của đặc tả (các tính năng để bản sau), nên được đặt trong dịch vụ và trang demo riêng, không đụng vào 4 module của khách.

### B1. Điểm kỹ năng và luật thử thách

Đã làm theo đề xuất đã duyệt ngày 05/11 ([DE_XUAT_DIEM_KY_NANG_VA_LUAT.md](DE_XUAT_DIEM_KY_NANG_VA_LUAT.md)), đặt ở dịch vụ và trang demo riêng, không nhét vào 4 module của khách.

**Điểm (0–100)** = 100 × số cú vào ÷ max(số cú ném, số cú luật yêu cầu).

- **Tổng điểm** = số cú vào (tâng bóng: số lần chạm), chỉ tăng. Trên trang demo nó nhảy +1 đúng lúc video phát tới cú vào.
- **Chấm từng người**, gọi là Player 1, Player 2… theo thứ tự xuất hiện. Không nhận diện danh tính.
- **8 mẫu luật:** đúng môn và hoạt động; một người thực hiện; số cú ném tối thiểu; số cú vào tối thiểu; giới hạn thời gian; thấy được kết quả từng cú; vị trí ném; số lần tâng tối thiểu.
- **Mỗi luật ra Đạt, Không đạt hoặc Không xác định**, kèm giá trị đo, ngưỡng, giây làm bằng chứng và lý do.
- **Vùng xám ±1 cú, ±1 giây:** kết quả nằm sát ngưỡng thì ra Không xác định, không đoán.
- **Không xác định cả video** khi: bóng đá sút và tâng bóng (vẫn đếm và hiện số, nhưng không kết luận Đạt hay Không đạt); hơn 20 % cú không rõ vào hay trượt.

Tâng bóng chạy trên GPU của mình (YOLO, không gọi API): đếm từng lần chạm và chuỗi chạm dài nhất.

### B2. Trang demo real-time

Trang demo bằng tiếng Anh, theo hệ thiết kế backoffice của khách (nền tối, nhấn vàng, logo chữ AgonUp), chạy được trên máy tính và điện thoại. Đã mở ra ngoài qua tunnel và thử qua link public, không có lỗi.

Người xem làm gì trên trang:

1. Chọn video có sẵn hoặc tải video lên, chọn loại thử thách, bật các luật và đặt ngưỡng.
2. Bấm Analyze. Trang hiện màn hình "đang tải lên và xử lý trước" trong lúc dịch vụ chạy trước video: cắt video thành đoạn 8 giây rồi 15 giây, 6 đoạn chạy song song.
3. Khi phần đã xử lý đủ đi trước, video phát từ giây 0. Bảng điểm từng người nhảy +1 đúng lúc video tới cú vào; thanh thời gian dưới video hiện phần đã xử lý trước và các cú vào/trượt đã qua.
4. Bên phải có diễn biến từng cú (bấm để xem lại), kết quả từng luật kèm lý do và giây làm bằng chứng, và 4 module đúng định dạng backoffice.

**Độ trễ đo được trên 24 video:** ném rổ và sút bóng phải chờ trung vị 41 giây, lâu nhất 95 giây trước khi phát liền mạch; tâng bóng chờ khoảng 4 giây. Video đã phân tích thì phát lại ngay từ bộ nhớ đệm, không tốn tiền.

**Chế độ public qua tunnel:**

- Mọi trang đều cần khoá truy cập có trong link; thiếu khoá thì trang hiện ô để nhập khoá. Khoá nằm trong đường dẫn (`/k/<khoá>`) vì Zalo làm mất phần `?key=` của link được chia sẻ.
- Tối đa 2 job cùng lúc, video tối đa 180 giây, file tải lên tối đa 95 MB, để link bị lộ cũng không đốt nhiều tiền API.
- Chỉ hiện 20 video Data của khách và video tải lên. 13 video nghiên cứu cũ không ra ngoài.
- Địa chỉ tunnel đổi mỗi lần chạy lại; khoá giữ nguyên trong `.env`.

### B3. Đánh giá độ chính xác trên 24 video

Trên 15 video Data của khách, kết quả ngang bộ video cũ mà prompt được chỉnh trên đó: nhận ra cú ném F1 0,93, đoán đúng vào hay trượt 92 %, luật kết luận sai dưới 1 %.

Video và nhãn:

- **9 video cũ:** 7 bóng rổ, 2 bóng đá sút, nhãn cú ném đã kiểm từ trước.
- **15 video Data của khách:** toàn bóng rổ, dài 8–38 giây. Nhãn cú ném do Hoàng Anh gán và kiểm (repo nhóm `sport-project`, commit de09ff3).

| Chỉ số (pipeline đầy đủ) | Video cũ | 15 video Data |
| --- | --- | --- |
| Nhận ra cú ném: precision / recall / F1 | 0,93 / 0,94 / 0,94 | 0,96 / 0,91 / 0,93 |
| Đoán đúng vào hay trượt | 88 % | 92 % |
| Đoán đúng người ném | 95 % | 82 % |
| Điểm 0–100 từng người: lệch trung bình | 13,9 điểm | 10,1 điểm |
| Điểm từng người, đường real-time: lệch trung bình | 24,7 điểm | 11,7 điểm |
| Luật "vào ít nhất K cú" (bóng rổ): Không xác định / sai | 23 % / 0,7 % | 16 % / 0,7 % |
| Luật "ném ít nhất N cú" (bóng rổ): Không xác định / sai | 8 % / 0 % | 8 % / 0,5 % |
| 4 module: trong nhà / ngoài trời; loại địa điểm; hoạt động | 9/9; 9/9; 9/9 | 15/15; 15/15; 15/15 |
| 4 module: số người | 8/9 | 8/12 |

Cột "Video cũ" ở ba hàng đầu tính trên 13 video theo cách đo cũ của benchmark (gồm 4 video tâng bóng không có cú ném), các hàng còn lại trên 9 video.

Cách đọc các con số:

- **Nhãn loại địa điểm và hoạt động** do Claude soạn khi xem khung hình, không phải do người gán. Các video đều thuộc loại dễ (sân bóng, đường phố).
- **Số người sai ở 4 video Data** phần lớn do định nghĩa: nhãn đếm người ném, còn máy đếm cả người nhặt bóng hay đứng ngoài.
- **Thương hiệu:** ở 9 video cũ, 37/48 thương hiệu báo ra khớp danh sách đã kiểm đúng, 2 trùng thương hiệu đã kiểm sai. Danh sách đó do chính prompt này tìm ra rồi người kiểm, nên không phải độ phủ thật. Tỉ lệ này chỉ đo trên 9 video cũ.
- **Bóng đá sút vẫn lệch lớn** (một video nhãn 7 cú vào, máy ra 3–4), nên luật và điểm bóng đá luôn ra Không xác định.
- **Chỗ yếu ở video Data:** video ghép nhiều cảnh bị bỏ sót 3/6 cú; video một người đóng 5 vai cầu thủ bị gộp thành 1 người.

## Chi phí API

Một video cần khoảng $0,03–0,05 cho đủ 4 module và điểm real-time với gpt-6-luna ($0,10 / $0,50 mỗi 1 triệu token vào / ra). Ngày 06/11 đã tiêu khoảng $0,85–0,9.

| Phần | Chi phí mỗi video | Ghi chú |
| --- | --- | --- |
| 4 module | $0,003–0,015 (trung bình khoảng $0,008) | 1 request bối cảnh + 1 request thương hiệu cho mỗi 24 giây video |
| Điểm + luật, pipeline đầy đủ | $0,006–0,06 (video 8–94 giây) | 28 video tốn tổng cộng $0,44 |
| Điểm + luật, real-time | $0,007–0,077 | Đắt hơn vì các đoạn chồng lên nhau và có thêm request nối người |
| Tâng bóng | $0 | Chạy trên GPU của mình |

Các câu trả lời được lưu lại theo mã hash của video, nên chạy lại cùng một video không tốn thêm. Chi phí tính từ số token nhà cung cấp báo về, không phải hóa đơn.

## File và cách chạy

Mọi thứ nằm trong repo `JD26_AI-Sport`. Toàn bộ 116 test đạt, kể cả test worker trên MySQL thật.

| File | Vai trò |
| --- | --- |
| `src/bball_bench/agonup/modules.py` | Định dạng 4 module, chuẩn hoá và kiểm đầu ra |
| `src/bball_bench/agonup/analyzer.py` | Gọi model cho 4 module, lưu câu trả lời |
| `src/bball_bench/agonup/worker.py` | Worker bảng `ai_analyses` |
| `src/bball_bench/agonup/performance.py` | Điểm kỹ năng và 8 mẫu luật |
| `src/bball_bench/agonup/realtime.py`, `demo_server.py` | Đường real-time và server trang demo |
| `scripts/agonup_*.py`, `scripts/agonup_demo.html` | Lệnh chạy và trang demo |
| [docs/agonup/DICH_VU_AI.md](DICH_VU_AI.md) | Mô tả đầy đủ dịch vụ AI và bảng số liệu chi tiết |
| [REVIEW_2026-11-04.md](REVIEW_2026-11-04.md), [SECURITY_REVIEW_EN.md](SECURITY_REVIEW_EN.md) | Báo cáo rà bảo mật (tiếng Việt, tiếng Anh) |

Lệnh chính (môi trường conda `Soccer`, khoá `OPENAI_API_KEY` trong `.env`):

```bash
python scripts/agonup_analyze.py videos/<file>.mp4          # 4 module cho file local
python scripts/agonup_worker.py --media-root videos --loop  # worker hàng đợi ai_analyses
python scripts/agonup_demo.py                              # trang demo, http://localhost:8791/
python scripts/agonup_demo.py --public                     # trang demo mở qua tunnel, có khoá
python scripts/agonup_eval.py                              # đánh giá trên 24 video
```
