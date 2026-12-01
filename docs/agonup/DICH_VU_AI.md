# Dịch vụ AI cho AgonUp: cách làm và kết quả trên 24 video

Ngày 06/11/2026. Làm theo 7 quyết định ngày 05/11 (README §6) và đề xuất đã duyệt `DE_XUAT_DIEM_KY_NANG_VA_LUAT.md`. Theo ý người dùng ngày 06/11, chỉ đánh giá trên 9 video có nhãn (7 bóng rổ, 2 bóng đá sút); tạm bỏ 4 video tâng bóng vì chưa có nhãn chạm bóng.

Cập nhật tối 06/11: thêm 15 video Data của khách, có nhãn cú ném đã kiểm, nên tổng cộng là 24 video. Đã thêm cách mở trang demo ra ngoài qua tunnel (mục 3). Trang demo nay bằng tiếng Anh, theo hệ thiết kế backoffice của khách (nền tối, nhấn vàng).

**Chưa commit, chưa gửi khách.**

## 1. Đã làm gì

| Quyết định | Đã làm |
|---|---|
| 1. Rà bảo mật trước | Xong lượt 3; báo cáo tiếng Anh `SECURITY_REVIEW_EN.md` (xem `REVIEW_2026-11-04.md`). So sánh với bộ phân tích Claude của khách: chưa làm, cần `ANTHROPIC_API_KEY` |
| 2. Giữ 4 module và định dạng | Đúng 4 module, đúng các khoá và giá trị trong `ClaudeVisionAnalyzer.php` của khách |
| 3. Dùng gpt-6-luna | Có (trả phí; xem mục 5) |
| 4. Dịch vụ riêng nhận việc từ hàng đợi, video local | Worker Python đọc bảng `ai_analyses`; đã chạy thật trên MySQL 8.4 với đúng schema của khách |
| 5. Real-time, có bảng thống kê bên cạnh | Trang demo riêng; chờ "đang tải lên" rồi phát kèm điểm chạy theo video |
| 6. Đánh giá trên video và nhãn có sẵn | 24 video: 9 video cũ và 15 video Data của khách (mục 4) |
| 7. Chấm điểm kỹ năng + kiểm luật + thương hiệu | Công thức score-v1, 8 mẫu luật, vùng xám ±1, thương hiệu trong module `products_brands` |

Code nằm ở `src/bball_bench/agonup/`:

| File | Vai trò |
|---|---|
| `modules.py` | Định dạng 4 module của khách. Mọi đầu ra của model đều được chuẩn hoá và kiểm trước khi ghi: bỏ khoá lạ, ép giá trị về danh sách cho phép, cắt chuỗi, bỏ ký tự điều khiển và thẻ HTML. Đây là bản vá lỗi T6 ở phía mình |
| `analyzer.py` | Phân tích cả video, không chỉ 1 ảnh: 1 request "bối cảnh" (16 khung trải đều) và các request thương hiệu (1 khung/giây, 24 khung mỗi request, chạy song song, đúng prompt brand-v1 đã kiểm) |
| `worker.py` | Lấy việc từ `ai_analyses` giống worker PHP của khách (`FOR UPDATE SKIP LOCKED`, tối đa 3 lần thử). Thêm: gom 4 module của 1 video vào 1 lượt phân tích, không nhận video còn `pending`, tự đưa dòng kẹt `processing` về hàng đợi |
| `performance.py` | Điểm kỹ năng và luật |
| `realtime.py`, `demo_server.py` | Đường real-time và server trang demo |

Lệnh chạy: xem README, mục "AgonUp AI service".

### Khác với bộ phân tích của khách

- **Xem cả video** (thương hiệu xuất hiện ở giây 30 vẫn bắt được), thay vì 1 ảnh thumbnail ở giây 1.
- **Hoạt động dùng bộ từ cố định** (`basketball shooting`, `football juggling`…) thay vì chữ tự do. Trang Insights của khách gom theo đúng chuỗi, nên chữ tự do như "free throw" / "free throws" sẽ tách một hoạt động thành nhiều dòng.
- **Thương hiệu:** bỏ watermark nền tảng (TikTok, tên người đăng) và các thương hiệu model chỉ "đoán thấp".
- **Chữ trong video không lái được kết quả:** chuỗi lạ bị ép về `other`/`unknown` (đã có test).

## 2. Điểm kỹ năng và luật (theo đề xuất đã duyệt)

- **Điểm 0–100** = 100 × số cú vào ÷ max(số cú ném, số cú luật yêu cầu). **Tổng điểm** = số cú vào (hoặc số lần chạm khi tâng bóng), chỉ tăng; trên trang demo nó nhảy +1 đúng lúc video phát tới cú vào.
- **Chấm từng người**, gọi là Player 1, Player 2… theo thứ tự xuất hiện (trang demo và kết quả của dịch vụ bằng tiếng Anh).
- **8 mẫu luật**, mỗi luật ra Đạt / Không đạt / Không xác định, kèm giá trị đo, ngưỡng, giây làm bằng chứng và lý do. Vùng xám ±1 cú, ±1 giây.
- **Khi nào ra "Không xác định" (nguyên tắc 5):**
  - Bóng đá sút: vẫn đếm và hiện số, nhưng luật đếm cú và điểm ra "Không xác định" cho tới khi độ đúng bằng bóng rổ.
  - Tâng bóng: tương tự, cho tới khi bộ đếm được đo trên nhãn người gán.
  - Video có hơn 20 % cú "không rõ" vào hay trượt.
  - Vị trí ném: giai đoạn 2.

## 3. Real-time

**Cách che độ trễ** (đúng ý người dùng):
1. Trang hiện "Uploading video…" / "Uploading and analysing ahead…" trong lúc dịch vụ xử lý trước.
2. Khi phần đã xử lý đủ đi trước tốc độ phát, trang phát từ giây 0, và bảng bên phải chạy theo video.
3. Nếu video phát đuổi kịp phần đã xử lý, trang tạm dừng với chữ "Analysing…" rồi phát tiếp.
4. Dưới video có thanh thời gian: phần đã xử lý trước (vàng nhạt), các cú vào/trượt đã phát qua, và 4 ô số liệu (đã xử lý, độ trễ ban đầu, số cú, số cú vào).

**Ném rổ / sút bóng (gọi API):**
- Video được chia đoạn: đoạn đầu 8 giây để có kết quả sớm, sau đó mỗi đoạn 15 giây. Mỗi đoạn có thêm 1 giây trước và 4 giây sau để không cắt ngang một cú ném.
- Các đoạn chạy song song (mặc định 6) qua đúng pipeline đã đánh giá (phát hiện + kiểm tra lại).
- Sau mỗi đoạn, 1 request "nối người" gom các cú ném của cùng một người qua các đoạn.
- Hai cú ném cùng lúc mà bước phát hiện đã tách thành 2 người thì không bị gộp.

**Tâng bóng (máy mình, không API):** bộ đếm chạy nhanh hơn thời gian thực và đẩy từng lần chạm ngay khi xử lý xong khung hình.

### Độ trễ đo được (9 video, 6 đoạn song song, gọi API thật, không dùng bộ nhớ đệm)

"Chờ" là độ trễ ban đầu nhỏ nhất để video phát liền một mạch, không phải dừng giữa chừng. Con số này được tính từ thời điểm từng đoạn xử lý xong.

| Video | Dài | Chờ | Xử lý xong sau | Chi phí |
|---|---|---|---|---|
| co9tos | 94 s | 25 s | 73 s | $0,038 |
| ctcr7k | 15 s | 40 s | 44 s | $0,012 |
| cvg9l7 | 48 s | 41 s | 56 s | $0,031 |
| cq65de | 32 s | 44 s | 60 s | $0,010 |
| cidhbc | 83 s | 47 s | 66 s | $0,049 |
| d61mb0 | 32 s | 50 s | 68 s | $0,022 |
| c5m6nb | 37 s | 69 s | 97 s | $0,022 |
| ci5g55 | 83 s | 92 s | 117 s | $0,077 |
| ch0h30 | 90 s | 95 s | 144 s | $0,077 |

**Trung vị: chờ 47 s; lâu nhất 95 s.**

**15 video Data** (ngắn, 8–38 s, 1–3 đoạn):
- Chờ trung vị 40 s, lâu nhất 54 s.
- Chi phí $0,007–0,018 mỗi video.
- Video càng ngắn thì càng phải chờ gần hết thời gian xử lý, vì đoạn đầu (8 s) đã gần bằng cả video.

**Mục tiêu "chỉ trễ khoảng 10 s" chưa đạt được với ném rổ / sút bóng:**
- Mỗi request gpt-6-luna mất 10–48 giây (trung vị khoảng 25 s).
- Mỗi đoạn cần 2 bước nối tiếp nhau (phát hiện rồi kiểm tra lại).
- Vì vậy kết quả đầu tiên sớm nhất cũng sau khoảng 25–60 s. Chạy song song nhiều hơn không rút ngắn được đoạn đầu.

**Các cách rút ngắn** (mỗi cách đều phải đánh đổi; chưa làm, chờ bạn chọn):
- Bỏ bước kiểm tra lại khi chạy trực tiếp, rồi sửa kết quả sau. Nhanh khoảng gấp đôi, nhưng độ đúng vào/trượt giảm: trong benchmark, bước kiểm tra lại là bước đưa độ đúng từ 62 % (bản 1 bước) lên 89 %.
- Thu ngắn đoạn đầu xuống 4–5 giây.
- Thay pipeline ném rổ bằng bộ nhận diện chạy trên máy, như tâng bóng. Nhưng việc này cần train hoặc tinh chỉnh, trái với quyết định "chỉ gọi API, không train".

**Tâng bóng (máy mình):** chờ khoảng 4 s (d4afq9: video 45 s xử lý xong sau 41 s; d9urcu: chờ 4 s). Cách này đúng như ý tưởng ban đầu.

**4 module:** khoảng 10–45 s mỗi video (trung vị mỗi request 25 s, chạy song song), nên có kết quả trong lúc trang còn đang "tải lên".

### Mở demo ra ngoài (tunnel)

Cách chạy:

```bash
python scripts/agonup_demo.py --public
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8791
```

**Đường link và khoá truy cập:**
- Link có dạng `https://<tên ngẫu nhiên>.trycloudflare.com/k/<khóa>`. Khoá nằm trong `.env` (`AGONUP_DEMO_KEY`).
- Khoá đặt trong đường dẫn vì Zalo thay phần `?…` của link được chia sẻ bằng tham số theo dõi (`?zarsrc=…&utm_source=zalo`), làm mất khoá. Dạng `/?key=<khóa>` vẫn dùng được; người vào mà thiếu khoá sẽ thấy ô để nhập khoá.
- Lần đầu mở bằng link có khoá, trang lưu khoá vào cookie (HttpOnly) rồi xoá khoá khỏi thanh địa chỉ.
- Không có khoá thì mọi đường dẫn, kể cả video, đều trả 401.

**Giới hạn để không ai làm tốn nhiều tiền API:**
- Tối đa 2 job chạy cùng lúc.
- Video dài tối đa 180 s.
- File tải lên tối đa 95 MB (gói miễn phí của Cloudflare giới hạn 100 MB), tổng cộng tối đa 40 file.

**Video hiện trên trang:** chỉ 20 video Data của khách và video tải lên. 13 video nghiên cứu cũ không mở được từ ngoài, trừ khi chạy thêm `--public-all-videos`.

**Lưu ý:** địa chỉ trycloudflare đổi mỗi lần chạy lại cloudflared. Quick tunnel không có cam kết uptime, chỉ hợp để demo.


## 4. Kết quả trên 24 video

Hai nhóm video:
- **9 video cũ:** 7 bóng rổ, 2 bóng đá sút. Nhãn cú ném đã kiểm từ trước.
- **15 video Data của khách:** toàn bóng rổ, dài 8–38 giây. Nhãn cú ném do Hoàng Anh gán và kiểm, lấy từ repo nhóm `sport-project`, commit de09ff3 (05/11). 5 video Data còn lại mới là nháp rỗng nên chưa tính.

Nhãn 4 module: xem mục 6, ý 1. `context` và `activity` vẫn là nháp.

### 4.0 Phát hiện cú ném (pipeline đầy đủ, cách đo cũ của benchmark)

| | 13 video cũ | 15 video Data | Cả 28 video |
|---|---|---|---|
| Số cú ném trong nhãn | 86 | 54 | 140 |
| Precision / recall / F1 | 0,93 / 0,94 / 0,94 | 0,96 / 0,91 / 0,93 | 0,94 / 0,93 / 0,94 |
| Đoán đúng vào hay trượt | 88 % | 92 % | 89 % |
| Đoán đúng người ném | 95 % | 82 % | 91 % |
| Lệch thời điểm ném | 0,06 s | 0,06 s | 0,05 s |

13 video cũ gồm cả 4 video tâng bóng không có cú ném nào; đó là cách đo của benchmark.

**Prompt được chỉnh trên bộ cũ, nhưng kết quả trên video mới vẫn ngang bộ cũ**, nên prompt không bị "khớp" riêng với bộ cũ. Hai chỗ yếu:
- **skedx2** là video ghép nhiều cảnh. Máy bỏ sót 3/6 cú.
- **Người ném:**
  - uqmayq có một người đóng 5 vai cầu thủ NBA. Nhãn tách thành 5 người, máy gộp thành 1, nên chỉ đúng 20 %.
  - qkmaza có 5 người ném, máy chỉ ra 3.

### 4.1 Bốn module

| Module | 9 video cũ | 15 video Data |
|---|---|---|
| environment: trong nhà / ngoài trời | 9/9 | 15/15 |
| environment: loại địa điểm | 9/9, so với nhãn nháp | 15/15, so với nhãn nháp (toàn sân bóng rổ, dễ) |
| people: một / nhiều người | 9/9 | 11/14 |
| people: số người | 8/9 (c5m6nb: model để trống) | 8/12 |
| activity | 9/9, so với nhãn nháp | 15/15, so với nhãn nháp |
| thương hiệu | 48 báo ra: 37 khớp danh sách đã kiểm là đúng, **2 trùng thương hiệu đã kiểm là sai**, 9 chưa kiểm | 48 báo ra, **chưa có nhãn** |

**Phần "people" trên video Data có 4 video sai:**

| Video | Nhãn | Máy |
|---|---|---|
| s9fyma | 1 | 2 |
| afqqmm | 1 | 2 |
| skedx2 | 1 | 3 |
| qkmaza | 5 | 3 |

Nhãn số người lấy từ số người ném. Ở các video có người nhặt bóng hoặc người đứng ngoài, máy đếm cả những người đó. Vì vậy các lỗi này phần lớn là do định nghĩa. Cần hỏi khách: module `people` đếm người làm thử thách hay mọi người xuất hiện trong video?

3 video không chấm số người:
- qq9vkw và kyriei: trận đấu nhiều người.
- uqmayq: một người đóng 5 vai.

**Cần đọc kỹ trước khi dùng các con số này:**
- Mình soạn nhãn `context`/`activity` khi xem khung hình, trước khi xem kết quả model. Riêng ctcr7k thì mình đã thấy kết quả model trước khi soạn.
- Các video đều thuộc loại dễ (sân bóng, đường phố), nên 24/24 không có nghĩa model không bao giờ sai.
- **"92,5 %" ở 9 video cũ không phải độ phủ thật.** Danh sách đối chiếu là các thương hiệu mà chính prompt brand-v1 đã tìm ra hôm 27/10 rồi được người kiểm là đúng. Nó không phải danh sách đầy đủ do người gán.
- **9 thương hiệu chưa kiểm ở video cũ:**
  - cq65de: Boston Celtics, Skyhawks
  - ch0h30: Earth Centers (có thể chính là "Earth Containers"), Nike
  - cidhbc: Fly Emirates (cùng thương hiệu với Emirates), Premier League
  - co9tos: Puma
  - cvg9l7: Spalding
  - d61mb0: Footeo

### 4.2 Điểm kỹ năng (so với nhãn, theo từng người)

| | Đầy đủ, 9 cũ | Đầy đủ, 15 Data | Real-time, 9 cũ | Real-time, 15 Data |
|---|---|---|---|---|
| Cú ném: nhãn / máy | 86 / 86 | 54 / 51 | 86 / 86 | 54 / 53 |
| Cú vào: nhãn / máy | 56 / 52 | 45 / 38 | 56 / 54 | 45 / 38 |
| Số video đúng số cú vào | 5/9 | 10/15 | 3/9 | 10/15 |
| Điểm 0–100 từng người: lệch trung bình | 13,9 | 10,1 | 24,7 | 11,7 |
| Số người lệch ≤ 10 điểm | 15/21 | 21/25 | 12/21 | 21/26 |
| Người trong nhãn không ghép được với ai | 2/23 | 7/32 | 2/23 | 6/32 |

**Ở video Data, real-time gần bằng pipeline đầy đủ.** Các video này ngắn, chỉ 1–3 đoạn, nên việc nối người qua các đoạn ít ảnh hưởng hơn.

**Máy thiếu 7 cú vào** (45 → 38): skedx2 thiếu 3, các video qq9vkw, gx2qlk, uqmayq và afqqmm mỗi video thiếu 1.

**Người không ghép được** chủ yếu nằm ở uqmayq (4 vai) và qkmaza (2 người). Điểm từng người chỉ tính những người ghép được.

**Ở 9 video cũ, real-time kém hơn** vì việc nối người qua các đoạn còn yếu:
- ch0h30 có 3 người ném (cộng 1 cú không rõ ai ném), máy chỉ ra 2 người.
- c5m6nb: một cú trượt bị đếm thành vào.

Bóng đá vẫn lệch lớn: cidhbc nhãn 7 cú vào, máy chỉ ra 3–4; d61mb0 nhãn 4, máy chỉ ra 1–3. Vì vậy bóng đá vẫn ra "Không xác định".

### 4.3 Luật (vùng xám ±1)

Cách thử:
- Mỗi video thử luật "vào ít nhất K cú" với K = 1…20 và "ném ít nhất N cú" với N = 1…25.
- Kết quả của máy (có vùng xám, theo đúng quy tắc "không xác định" ở mục 2) được so với kết quả tính từ nhãn.

| | Vào ít nhất K: không xác định / sai | Ném ít nhất N: không xác định / sai |
|---|---|---|
| Bóng rổ, 7 video cũ, pipeline đầy đủ | 23 % / 0,7 % | 8 % / 0 % |
| Bóng rổ, 7 video cũ, real-time | 23 % / 0 % | 7 % / 0 % |
| 15 video Data, pipeline đầy đủ | 16 % / 0,7 % | 8 % / 0,5 % |
| 15 video Data, real-time | 16 % / 0,7 % | 8 % / 0,8 % |
| Bóng đá (2 video) | 100 % / 0 % (luôn "Không xác định") | 100 % / 0 % |

**Tỉ lệ kết luận sai vẫn dưới 1 %** ở cả hai nhóm video.

Về tỉ lệ "Không xác định":
- 7 video bóng rổ cũ: khoảng 14 điểm phần trăm trong 23 % đến từ cvg9l7. Video này có hơn 20 % cú không rõ vào hay trượt, nên cả video ra "Không xác định".
- Video Data: qq9vkw là trận đấu, 75 % cú không rõ kết quả, nên cả video ra "Không xác định".


## 5. Chi phí

| Phần | Chi phí mỗi video | Ghi chú |
|---|---|---|
| 4 module | khoảng $0,003–0,015 (trung bình $0,008) | 1 request bối cảnh + 1 request thương hiệu cho mỗi 24 giây video |
| Điểm + luật, pipeline đầy đủ | khoảng $0,02 | Đo hôm 27/10 |
| Điểm + luật, real-time | khoảng $0,04 (từ $0,010 đến $0,077) | Đắt hơn vì các đoạn chồng lên nhau và có thêm request nối người |
| Tâng bóng | $0 | Chạy trên GPU của mình |

Tiền API đã tiêu:
- **Chiều 06/11 (9 video):** khoảng $0,45–0,5. Trong đó 4 module $0,08, đo real-time $0,35, phần còn lại là các request nối người.
- **Tối 06/11 (15 video Data):** pipeline đầy đủ $0,145, real-time $0,178, 4 module $0,052. Cộng khoảng $0,38, chưa tính các request nối người.


## 6. Việc còn lại

1. **Bạn kiểm nhãn nháp** `ground_truth/agonup_modules/labels_draft.json` (24 video), rồi đổi `status` thành `verified`:
   - Loại địa điểm (`context`) và hoạt động (`activity`) do mình soạn.
   - Số người: 3 video Data đang để trống (qq9vkw, kyriei, uqmayq).
   - Cần hỏi khách module `people` đếm ai (mục 4.1).
2. **Kiểm thương hiệu:**
   - 9 thương hiệu ở video cũ chưa có trong bảng kiểm cũ (mục 4.1). Có 2 thương hiệu đã kiểm là sai mà model vẫn báo lại; nên thử nâng ngưỡng tin cậy lên `high`.
   - 48 thương hiệu ở video Data chưa có nhãn.
3. **Gán nhãn chạm bóng cho 4 video tâng bóng** (trang `juggle_label_server.py`) để bật chấm điểm tâng bóng.
4. **Sửa độ đúng vào/trượt của bóng đá** (cidhbc: nhãn 7 cú vào, máy 3).
5. **Chạy bộ phân tích Claude của khách** để so sánh (cần `ANTHROPIC_API_KEY`).
6. **S3:** đã làm (13/11): `S3MediaSource` (`--s3-bucket`, `--s3-prefix`), thử đầu–cuối với backoffice của khách, xem `E2E_INTEGRATION_REPORT_EN.md`.
7. **Chọn cách rút ngắn độ trễ** cho ném rổ (mục 3), và cải thiện việc nối người qua các đoạn ở đường real-time.
8. **Nhãn cho 5 video Data còn là nháp rỗng:** first try guys, night shift, taking on the hardest…, the last one broke the hoop, the pass or the shot.
