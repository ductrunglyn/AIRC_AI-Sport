# BÁO CÁO KẾT QUẢ THỰC HIỆN KPI 3 VÀ KPI 5

| | |
|---|---|
| **Hạng mục** | AI Sport cho khách AgonUp (không gồm phần Commentator) |
| **Kỳ báo cáo** | 27/10/2026 – 30/11/2026 |
| **Ngày báo cáo** | 30/11/2026 |
| **Người báo cáo** | ………………… |
| **Gửi** | Lead dự án |

---

## I. TÓM TẮT KẾT QUẢ

**Kết quả chung:**
- **KPI 3** (bản mẫu AI Sport): đạt 7/9 đầu ra.
  - 2 đầu ra còn lại (chốt use case qua đầu mối, biên bản/seminar) đã có tài liệu, chờ Lead xác nhận.
  - Chỉ tiêu chưa đạt: độ trễ real-time 10 s.
- **KPI 5** (benchmark thị giác): đạt 5/6 đầu ra.
  - Bộ test Bread tạm dừng theo giao ban 16/11.
  - Việc liên hệ Roberto chờ Lead xác nhận.

**Số liệu chính:**

| Chỉ số | Kết quả |
|---|---|
| Phát hiện cú ném (F1), 28 video có nhãn do người kiểm | **0,94** |
| Đoán đúng vào/trượt | **89 %** |
| Nhận đúng người ném | **91 %** |
| Sai số thời điểm ném | **0,05 s** |
| Thương hiệu: kết quả đúng / kết quả kiểm được | 75/80. Kết quả có độ tin cậy cao: 58/58 |
| Chi phí | $0,003–0,015/video cho 4 module; khoảng $0,01–0,02/video cho điểm và luật |
| Pipeline end-to-end | 17/17 (13/11), 68/68 trên AWS của khách (18/11), 4/4 khi test 2 khách (30/11) |
| Tách dữ liệu giữa 2 khách | Đạt: mỗi khách chỉ thấy dữ liệu của mình |
| So sánh mô hình trên video của khách | gpt-6-luna tốt nhất và rẻ nhất trong 3 mô hình |

---

## II. LINK DEMO VÀ TÀI NGUYÊN

### 1. Demo real-time (chạy trên AWS của khách)

**Link:** lấy bằng lệnh `agonup-links` trên máy chủ (link có khoá truy cập, không lưu trong git)

**Cách dùng:**
1. Mở link. Lần đầu, link tự lưu quyền truy cập vào trình duyệt.
2. Chọn một trong 20 video của khách, hoặc tải video lên (tối đa 180 s, 95 MB).
3. Chọn loại thử thách và luật, rồi bấm **Analyze**.
4. Sau màn hình chờ (30–95 s), video phát kèm:
   - bảng điểm từng người, cập nhật theo từng cú ném;
   - dòng sự kiện;
   - kết quả luật;
   - bối cảnh, số người, hoạt động và thương hiệu.

**Lưu ý:**
- Link có khoá truy cập. Ai có link cũng chạy được phân tích và tốn tiền API, nên chỉ gửi cho người cần xem.
- Mỗi lần phân tích một video mới tốn khoảng $0,015–0,04. Xem lại video đã phân tích thì không tốn.
- Tên miền của link đổi khi máy chủ khởi động lại. Khi đó lấy link mới bằng lệnh `agonup-links` trên máy chủ.

### 2. Tài nguyên khác

| Tài nguyên | Địa chỉ |
|---|---|
| Backoffice của khách (bản test) | http://13.229.7.173/login (tài khoản cấp riêng) |
| API cho app (HTTPS) | https://apipre.agonup.com |
| Repo dịch vụ AI (repo của khách) | https://github.com/qrsimpleinc/agonup_ai (bản mới nhất `56e8aeb`, 30/11) |
| Repo backoffice, nhánh nhóm sửa | https://github.com/qrsimpleinc/agonup-backoffice, nhánh `security-fixes` |
| Repo benchmark (private) | https://github.com/ductrunglyn/JD26_AI-Sport |
| Video demo | Phụ lục 1 |

---

## III. KẾT QUẢ KPI 3: BẢN MẪU AI SPORT

### 1. Bảng kết quả theo đầu ra

| # | Đầu ra yêu cầu | Kết quả | Đánh giá |
|---|---|---|---|
| 1 | Chốt 2 use case và tiêu chí (trước 05/11) | Tài liệu đối chiếu yêu cầu ngày 05/11 chốt 2 use case: sự kiện và thương hiệu | Chờ Lead xác nhận việc chốt qua PGS. Sơn |
| 2 | Demo Sport: sự kiện và thương hiệu (trước 25/11) | Demo real-time chạy từ 06/11, có trên AWS của khách từ 18/11 (link ở mục II) | **Đạt** |
| 3 | Pipeline end-to-end | App tải video lên → backoffice → worker AI → kết quả về backoffice | **Đạt** |
| 4 | Tách 2 phiên khách hàng | Test 2 khách chạy song song ngày 30/11 | **Đạt** |
| 5 | Đầu ra phát sóng mẫu | 3 video có lớp hiển thị phát sóng (Phụ lục 1) | **Đạt** |
| 6 | Đo chất lượng, token, chi phí, độ trễ | Có số đo trên 28 video có nhãn | **Đạt**. Real-time chưa đạt 10 s |
| 7 | Repo và bảng test | 3 repo, 118 test dịch vụ AI và 240 test backoffice đều đạt | **Đạt** |
| 8 | Phương án khi thiếu cloud | Đang chạy trên AWS của khách | **Đạt** (không thiếu cloud) |
| 9 | Biên bản tiếp thu, seminar | Có tài liệu và số liệu để làm biên bản | Chờ Lead xác nhận |

### 2. Kết quả chi tiết

#### 2.1. Use case

| Use case | Nội dung | Tiêu chí đo |
|---|---|---|
| Sự kiện | Tìm từng cú ném, xác định vào/trượt và người ném, tính điểm từng người | F1 phát hiện, tỉ lệ đúng vào/trượt, tỉ lệ đúng người ném, sai số thời điểm |
| Thương hiệu | Tìm thương hiệu trong video, kèm 3 module bối cảnh (môi trường, số người, hoạt động) | Độ đúng thương hiệu |

Cả hai use case đều đo thêm chi phí mỗi video và độ trễ. Tài liệu gốc: `docs/report/AgonUp_DoiChieu_YeuCau_2026-11-05.md`.

#### 2.2. Pipeline end-to-end

| Lần chạy | Môi trường | Kết quả |
|---|---|---|
| 13/11 | Docker trên máy nhóm | 17/17 video. 1 worker xử lý khoảng 165 video/giờ. 4 module tốn $0,0035/video |
| 18/11 | AWS của khách | 68/68 bản phân tích hoàn tất |
| 30/11 | Test 2 khách | 2/2 video, 4/4 bản phân tích hoàn tất |

#### 2.3. Tách 2 phiên khách hàng (30/11)

**Cách làm:**
- Dùng một bản backoffice riêng, cùng phiên bản đang chạy trên AWS, để không ảnh hưởng dữ liệu khách đang dùng.
- Tạo 2 khách với module khác nhau:
  - khách A bật môi trường và hoạt động;
  - khách B bật thương hiệu và số người.
- 2 người chơi tải video lên cùng lúc.

| Kiểm tra | Khách A | Khách B |
|---|---|---|
| Chỉ chạy module đã bật cho khách | Đạt | Đạt |
| Kết quả phân tích | outdoor · court · basketball shooting | 7 thương hiệu (Nike, Spalding, Adidas…), nhiều người |
| Không thấy dữ liệu của khách kia, kể cả khi sửa link | Đạt | Đạt |
| Mở trang của khách kia | Bị chặn (404) | Bị chặn (404) |
| Thời gian từ lúc tải lên đến khi có kết quả | 23 s | 36 s |

**Lỗi phát hiện trong test và đã sửa:**
- Video mã hóa AV1 không đọc được trên máy có OpenCV cũ.
- Cách sửa: dịch vụ tự chuyển video sang H.264 rồi phân tích.
- Có thêm 5 test cho lỗi này. Bản sửa đã push lên repo của khách (`56e8aeb`).

#### 2.4. Chất lượng

Chấm trên 28 video có nhãn do người kiểm, dùng mô hình gpt-6-luna:

| Chỉ số | 13 video gốc | 15 video của khách | Cả 28 video |
|---|---|---|---|
| Precision / recall / F1 | 0,93 / 0,94 / 0,94 | 0,96 / 0,91 / 0,93 | 0,94 / 0,93 / 0,94 |
| Đúng vào/trượt | 88 % | 92 % | 89 % |
| Đúng người ném | 95 % | 82 % | 91 % |
| Sai số thời điểm ném | 0,06 s | 0,06 s | 0,05 s |

**Thương hiệu** (13 video gốc): 75/80 kết quả kiểm được là đúng. Cả 58/58 kết quả có độ tin cậy cao đều đúng.

#### 2.5. Chi phí, token, độ trễ

| Phần | Chi phí mỗi video | Độ trễ |
|---|---|---|
| 4 module | $0,003–0,015 (trung bình $0,008) | 10–45 s |
| Điểm và luật, chạy đầy đủ | khoảng $0,01–0,02 | Trung vị 28 s, tối đa 48 s |
| Điểm và luật, real-time | khoảng $0,015–0,04 | Bắt đầu phát sau trung vị 40 s, tối đa 95 s |

**Token:** trên 15 video của khách, gpt-6-luna dùng 903 603 token vào và 110 051 token ra.

### 3. Tồn tại và hướng xử lý

| Tồn tại | Hướng xử lý |
|---|---|
| Real-time chưa đạt 10 s, vì mỗi request mất khoảng 25 s | Cắt đoạn đầu ngắn hơn, hoặc dùng mô hình nhỏ cho đoạn đầu rồi dùng mô hình chính cho các đoạn sau |
| Sút bóng đá đoán vào/trượt kém hơn bóng rổ | Tạm trả "Không xác định" cho bóng đá. Cần thêm video bóng đá có nhãn |
| Máy AWS chưa tự cập nhật code từ repo của khách | Chờ khách thêm deploy key, sau đó chạy `agonup-ai-update` |

---

## IV. KẾT QUẢ KPI 5: BENCHMARK THỊ GIÁC

### 1. Bảng kết quả theo đầu ra

| # | Đầu ra yêu cầu | Kết quả | Đánh giá |
|---|---|---|---|
| 1 | Liên hệ Roberto về dữ liệu | Khách gửi 20 video ngày 06/11 | Chờ Lead xác nhận |
| 2 | Sửa pilot 13 video (thiếu nhãn chuẩn, chưa so sánh LLM) | Gán nhãn và kiểm lại 13/13 video, so sánh 3 mô hình (27/10) | **Đạt** |
| 3 | Nhãn do người kiểm và ít nhất 2 mô hình/cấu hình (trước 12/11) | 28 video có nhãn đã kiểm (140 cú ném). So sánh 3 mô hình trên cả 2 bộ video | **Đạt** |
| 4 | Báo cáo chất lượng, token, chi phí cho Sport và brand (trước 22/11) | Báo cáo ngày 27/10, cập nhật 06/11 và 30/11 | **Đạt** |
| 5 | Bộ test hình ảnh cho Bread | Tạm dừng theo giao ban 16/11 | Tạm dừng |
| 6 | Manifest, ground truth, script, bảng so sánh, tách khỏi sản phẩm | Đủ. Benchmark và sản phẩm nằm ở 2 repo riêng | **Đạt** |

### 2. Kết quả chi tiết

#### 2.1. Dữ liệu và nhãn

| Bộ | Số video | Nhãn |
|---|---|---|
| Pilot gốc | 13 video TikTok (727 s): bóng rổ, sút bóng đá, tâng bóng | 13/13 đã kiểm. Chia cố định 9 video để chỉnh, 4 video giữ lại |
| Video của khách | 20 video bóng rổ (8–60 s) | 15 đã kiểm, 5 chưa có nhãn |

Nhãn và kết quả mô hình được lưu riêng. Chỉ chấm trên nhãn đã kiểm.

#### 2.2. So sánh mô hình trên video của khách

**Bảng A. Cả 3 mô hình trên cùng 9 video** (31 cú ném):

| Chỉ số | gpt-6-luna | gpt-5-mini | gemini-3.5-flash-lite |
|---|---|---|---|
| F1 phát hiện cú ném | **0,98** | 0,95 | 0,74 |
| Đúng vào/trượt | **90 %** | 58 % | 67 % |
| Đúng người ném | 90 % | 81 % | 95 %* |
| Sai số thời điểm ném | **0,07 s** | 0,14 s | 0,13 s |
| Token vào / ra | 570 134 / 71 854 | 472 701 / 91 197 | 1 222 108 / 16 629 |
| Chi phí cho 9 video | **$0,093** | $0,325 | $0,414 |
| Thời gian xử lý mỗi video (trung vị) | **28 s** | 78 s | — |

\* Gemini chỉ bắt được 21/31 cú ném, và tỉ lệ đúng người ném chỉ tính trên các cú bắt được. Vì vậy con số 95 % không so trực tiếp được với hai mô hình kia.

**Bảng B. gpt-6-luna và Gemini trên đủ 15 video** (54 cú ném):

| Chỉ số | gpt-6-luna | gemini-3.5-flash-lite |
|---|---|---|
| Precision / recall / F1 | **0,96 / 0,91 / 0,93** | 0,85 / 0,76 / 0,80 |
| Đúng vào/trượt | **92 %** | 63 % |
| Đúng người ném | **82 %** | 76 % |
| Sai số thời điểm ném | **0,06 s** | 0,11 s |
| Chi phí cho 15 video | **$0,145** | $0,733 |

**Đánh giá:**
- gpt-6-luna tốt nhất ở hầu hết chỉ số và rẻ nhất: rẻ hơn gpt-5-mini khoảng 3,5 lần và rẻ hơn Gemini khoảng 5 lần.
- Thứ hạng này giống kết quả trên 13 video gốc, nên dịch vụ giữ gpt-6-luna làm mô hình mặc định.
- Trên 13 video gốc, pipeline 3 tầng cuối cùng đạt F1 0,96 và vào/trượt 89 %. Cách một tầng chỉ đạt 62 % vào/trượt.

#### 2.3. Báo cáo và minh chứng

| Tài liệu | Ngày | Nội dung |
|---|---|---|
| `benchmark_results/bao_cao_mentor.pdf` | 27/10 | Phát hiện cú ném: chất lượng, token, chi phí theo mô hình và cấu hình |
| `brand_results/report/bao_cao_thuong_hieu.pdf` | 27/10 | Thương hiệu: hình minh hoạ đúng/sai, chi phí |
| `docs/agonup/DICH_VU_AI.md` | 06/11, 13/11 | Dịch vụ AgonUp trên 24 video |
| Báo cáo này | 30/11 | Tổng hợp và so sánh 3 mô hình trên video của khách |

**Dữ liệu và script:**
- **Manifest:** `ground_truth/manifest.json` (33 video, có mã SHA-256 của từng file).
- **Nhãn:** `ground_truth/annotations/`.
- **Script:** `scripts/eval_analyze.py`, `run_benchmark.py`, `run_comparison.py`, `validate_annotations.py`, `brand_probe.py`.
- **Bảng kết quả:** `benchmark_results/`, `analysis_results*/eval_summary_*.json`.

### 3. Tồn tại và hướng xử lý

| Tồn tại | Hướng xử lý |
|---|---|
| gpt-5-mini mới chạy 9/15 video vì tài khoản OpenAI của nhóm hết credit | Nạp credit nếu cần số đủ 15 video (khoảng $0,2) |
| Thương hiệu mới kiểm trên 13 video gốc | Gán nhãn thương hiệu cho video của khách |
| 5 video của khách chưa có nhãn; mẫu nhỏ, phần lớn bóng rổ | Gán nốt nhãn; xin thêm video bóng đá và tâng bóng |

---

## V. ĐỀ NGHỊ

1. Lead xác nhận các mục đang chờ:
   - chốt use case qua PGS. Sơn;
   - liên hệ Roberto;
   - seminar;
   - biên bản tiếp thu.
2. Nhắc khách thêm deploy key cho repo `agonup_ai` để máy AWS tự cập nhật code.
3. Chọn hướng cải thiện độ trễ real-time nếu khách yêu cầu chỉ tiêu 10 s.

---

## PHỤ LỤC 1. VIDEO DEMO

**Thư mục:** `docs/report/phu_luc_video_2026-11-30/`. Bản nén để tải một lần: `docs/report/phu_luc_video_2026-11-30.zip` (khoảng 21 MB).

**Về các video:**
- Cả 3 video là video của khách, được gắn kết quả của chế độ real-time.
- Lớp hiển thị gồm:
  - bảng điểm từng người, cập nhật sau mỗi cú;
  - banner SHOT, sau đó MADE / MISSED / UNCERTAIN;
  - dòng sự kiện gần nhất;
  - bối cảnh, số người và thương hiệu;
  - bảng tổng kết cuối video, có điểm 0–100 của từng người.
- Video là H.264, giữ âm thanh gốc. Dựng từ kết quả đã có, không gọi thêm API.

| File | Nội dung | Thời lượng | So với nhãn của người |
|---|---|---|---|
| `PL1_phat_song_2_nguoi_lhciz6.mp4` | 2 người ném luân phiên, 6 cú | 30 s | Bắt đủ 6/6 cú, đúng người ném 6/6, đúng vào/trượt 5/6 (cú ở giây 17 vào nhưng AI báo trượt) |
| `PL2_phat_song_1_nguoi_7krzhi.mp4` | 1 người ném 5 cú | 29 s | Bắt đủ 5/5 cú, đúng vào/trượt 5/5, điểm 100 |
| `PL3_phat_song_nhieu_nguoi_qkmaza.mp4` | 5 người, mỗi người ném 1 cú | 42 s | Bắt đủ 5/5 cú, đúng vào/trượt 4/5 (1 cú AI báo "không chắc"). AI gộp 5 người thành 3, nên điểm từng người chưa đúng |
| `PL4_anh_chup_3_video.jpg` | Ảnh chụp từ 3 video: lúc ghi điểm và bảng tổng kết | — | — |

Video PL3 được giữ lại để minh hoạ giới hạn hiện tại: khi nhiều người lần lượt ném, mỗi người một cú, AI có thể nhầm người.

## PHỤ LỤC 2. ĐƯỜNG DẪN MINH CHỨNG

Các đường dẫn dưới đây tính từ thư mục gốc của repo `JD26_AI-Sport`.

| Minh chứng | Đường dẫn |
|---|---|
| Kết quả gpt-6-luna | `analysis_results/` (`eval_summary_data15_gpt-6-luna.json`, `eval_summary_common9_gpt-6-luna.json`) |
| Kết quả gpt-5-mini, Gemini | `analysis_results_models/gpt-5-mini/`, `analysis_results_models/gemini-3.5-flash-lite/` |
| Kết quả real-time (độ trễ, chi phí theo đoạn) | `agonup_results/realtime_bench.json` |
| Script dựng video phát sóng | `scripts/agonup_broadcast.py` |
| Môi trường test trên AWS | `docs/agonup/AWS_TEST_ENV.md` |
| Kế hoạch triển khai production | `docs/agonup/AWS_DEPLOYMENT_PLAN_EN.md` |
| Báo cáo end-to-end | `docs/agonup/E2E_INTEGRATION_REPORT_EN.md` |
