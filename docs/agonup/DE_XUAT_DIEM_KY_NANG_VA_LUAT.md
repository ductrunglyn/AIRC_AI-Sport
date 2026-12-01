# Đề xuất: chấm điểm kỹ năng và kiểm tra luật

Ngày lập: 05/11/2026. Trạng thái: **đã duyệt hết ngày 05/11 (xem mục 7). Bộ đếm tâng bóng đã có bản đầu và đang chờ nhãn; phần điểm bóng rổ và phần luật chưa viết code.**

Phạm vi: phần này chạy trong dịch vụ AI riêng của mình và hiện trên trang demo riêng (bên phải video). Nó **không** nằm trong 4 module của khách (`environment`, `products_brands`, `people`, `activity`) và không đụng tới hệ thống của khách.

---

## 1. Nguyên tắc

1. **Điểm AI không quyết định thứ hạng.** Đặc tả của khách ghi xếp hạng challenge dùng bình chọn cộng đồng ("AI analysis is separate from ranking"), và ở bản đầu cách đánh giá cố định là bình chọn. Vì vậy điểm AI chỉ để tham khảo: hiện trên trang demo và cho nhân viên AgonUp xem.
2. **Chỉ chấm trên sự kiện đếm được và kiểm lại được**, gồm cú ném, vào hay trượt, và thời điểm. Mỗi con số đi kèm giây xuất hiện, để người xem tua lại kiểm.
3. **Hiện các thành phần trước, điểm tổng sau.** Nếu có điểm tổng thì công thức phải công khai.
4. **Mỗi luật có 3 kết quả: Đạt, Không đạt, Không xác định.** AI không tự loại bài.
5. **Chỉ bật chấm điểm cho loại video đã đo được là đủ đúng.** Khi chưa đủ, trả "Không xác định" thay vì đoán.
6. **Không lập hồ sơ người.** Trong một video, người được gọi là "Người 1", "Người 2" theo thứ tự xuất hiện. Không nối một người qua nhiều video, không suy tuổi hay giới tính.

---

## 2. Hiện trạng: tín hiệu nào đủ tin

Nguồn: lượt chạy thật ngày 27/10 (gpt-6-luna, pipeline 3 bước), so với nhãn người đã kiểm của 13 video.

**Toàn bộ 13 video:**
- Phát hiện cú ném: F1 0,94.
- Vào hay trượt: đúng 87,5 %.
- Nhận đúng người ném: 95 %.
- Thời điểm ném lệch trung bình 0,06 giây.

**Theo từng loại video:**

| Loại video | Số video | Pipeline làm được gì | Sai lệch so với nhãn |
|---|---|---|---|
| Bóng rổ, ném rổ | 7 | Đếm cú ném, vào/trượt, thời điểm, người ném | Số cú ném lệch tối đa 1 mỗi video. Số cú vào lệch tối đa 2. Tỉ lệ vào lệch 0–10 điểm phần trăm |
| Bóng đá, sút | 2 | Như trên | **Lệch lớn.** Một video có nhãn 7 cú vào nhưng máy đếm 3 (70 % so với 30 %); video còn lại 4 so với 3 |
| Bóng đá, tâng bóng | 4 | **Không đếm được.** Pipeline chỉ tìm cú dứt điểm, không đếm lần chạm bóng | Chưa có nhãn số lần chạm |

**Chi tiết 7 video bóng rổ (nhãn so với máy):**

| Video | Cú ném | Cú vào | Tỉ lệ vào |
|---|---|---|---|
| c5m6nb | 5 / 5 | 1 / 1 | 20 % / 20 % |
| cq65de | 2 / 2 | 2 / 2 | 100 % / 100 % |
| ch0h30 | 25 / 24 | 17 / 16 | 68 % / 67 % |
| ci5g55 | 24 / 24 | 15 / 17 | 62 % / 71 % |
| co9tos | 7 / 6 | 4 / 4 | 57 % / 67 % |
| cvg9l7 | 7 / 8 | 4 / 4 | 57 % / 50 % |
| ctcr7k | 2 / 2 | 2 / 2 | 100 % / 100 % |

**Kết luận:**
- Bóng rổ đủ để bật ngay.
- Bóng đá sút vẫn tính điểm nhưng trả "Không xác định" cho tới khi sửa xong.
- Tâng bóng để sang giai đoạn 2.

Đây là số của 1 lượt chạy trên 13 video, chọn một phần bằng tay, nên chỉ mang tính tham khảo.

---

## 3. Điểm kỹ năng đề xuất

### 3.1 Bóng rổ, thử thách ném rổ (bật ngay)

**Các thành phần, tính cho từng người trong video:**
- Số cú ném.
- Số cú vào.
- Tỉ lệ vào, bằng số cú vào chia số cú ném.
- Chuỗi vào liên tiếp dài nhất.
- Nhịp ném: số cú mỗi phút, tính từ cú đầu tới cú cuối.

**Điểm tổng (0–100):**

> Điểm = 100 × số cú vào ÷ max(số cú ném, số cú luật yêu cầu)

- Nếu luật không yêu cầu số cú, điểm bằng tỉ lệ vào.
- Ví dụ: luật "ném 10 cú", người chơi ném 8 cú và vào 6. Điểm là 100 × 6 ÷ 10 = **60**, không phải 75. Như vậy ném ít cú hơn yêu cầu không được lợi.

**Tổng điểm ghi được (đã duyệt):**
- Hiện cạnh điểm 0–100, cho từng người.
- Bằng số cú vào. Trên trang demo, con số này **tăng thêm 1 ngay lúc mỗi cú vào** khi video đang phát, và chỉ tăng chứ không giảm.
- Khác với điểm 0–100: nếu luật không yêu cầu số cú, điểm 0–100 có thể giảm sau mỗi cú trượt.

**Khi nào trả "Không xác định":**
- Hơn 20 % số cú có kết quả "không chắc".
- Hoặc rổ không nằm trong khung hình.

**Chưa đưa vào:** cộng điểm theo vị trí ném (vạch 3 điểm, ném phạt). Nhãn vị trí mới có ở 2/7 video, và pipeline chưa đoán vị trí.

### 3.2 Bóng đá, thử thách sút (tính nhưng chưa hiện)

- Dùng cùng công thức như bóng rổ, với cú vào là bóng vào khung thành.
- Hiện "Không xác định" cho tới khi độ đúng vào/trượt của bóng đá bằng bóng rổ.
- Việc cần làm: xem lại 2 video bị lệch (cidhbc, d61mb0) và chỉnh prompt riêng cho bóng đá.

### 3.3 Bóng đá, tâng bóng (đã duyệt: làm ngay, trên 4 video có sẵn)

Bốn video: d44ar8 (79 giây, ngoài trời), cs6inh (68 giây, ngoài trời), d4afq9 (45 giây, trong nhà), d9urcu (22 giây, ngoài trời).

**Các thành phần, tính cho từng người:**
- Số lần chạm bóng. Đây cũng là **tổng điểm ghi được**: trên trang demo, con số tăng thêm 1 mỗi lần chạm.
- Chuỗi chạm dài nhất trước khi bóng chạm đất.
- Thời gian giữ bóng trên không lâu nhất.

**Việc phải làm:**
1. **Nhãn số lần chạm cho 4 video.** Cần thời điểm từng lần chạm và từng lần bóng rơi xuống đất. Nhãn phải do người gán: mình làm một trang nhỏ, phát video chậm, mỗi lần chạm thì bấm một phím để ghi giây. Mình không soạn sẵn bằng model, vì dự án giữ nguyên tắc không để đầu ra của model lọt vào nhãn đúng.
2. **Bộ đếm chạm bóng.** Các lần chạm cách nhau chưa tới 1 giây, nên phải xem video dày hơn nhiều so với 2 khung mỗi giây hiện nay. Xem mục 3.4.
3. **Đánh giá:** so số lần chạm và chuỗi dài nhất giữa máy và nhãn, như với bóng rổ.

### 3.4 Cách đếm chạm bóng: hai hướng

| Tiêu chí | Hướng A: gọi API (gpt-6-luna) | Hướng B: theo dõi quả bóng trên máy mình |
|---|---|---|
| Cách làm | Gửi khung hình dày (khoảng 8 khung/giây) cho model, nhờ liệt kê từng lần chạm | Dùng bộ nhận diện vật thể có sẵn (đã học sẵn, không train thêm) để tìm quả bóng ở từng khung. Mỗi lần bóng đổi chiều từ rơi xuống sang bay lên là 1 lần chạm; bóng chạm sàn là rơi |
| Đúng với quyết định của leader | Đúng ("gọi API, không train") | Không train, nhưng không phải gọi API, nên **cần leader đồng ý** |
| Tốc độ | Chậm. Mỗi request 10–48 giây, khó đạt real-time | Nhanh hơn thời gian thực trên RTX 5090. Env `Soccer` đã có sẵn các gói cần dùng |
| Chi phí | Có, nhưng nhỏ | Không tốn tiền API |
| Rủi ro | Model đếm sự việc lặp nhanh thường hay đếm sai | Bóng bị chân hay người che, hoặc bị nhòe khi bay nhanh |

**Đã chọn hướng B (05/11).** Bản đầu đã chạy:
- Code: `scripts/juggle_count.py` (đếm) và `scripts/juggle_eval.py` (so với nhãn).
- Trang gán nhãn: `scripts/juggle_label.html`.
- Tốc độ: ×1,3–1,4 thời gian thực, trong lúc GPU còn chạy việc khác.

**Số đếm bản đầu (chưa có nhãn, chưa kiểm được):**

| Video | Nội dung thật | Máy đếm |
|---|---|---|
| d4afq9 | Một bé tâng bóng tennis trong nhà | 68 chạm, chuỗi dài nhất 65 |
| d9urcu | 3 người chuyền bóng trên không bằng đầu, gót, gối, mu bàn chân, vai | 12 chạm. Bảng tích trên video cho thấy ít nhất khoảng 14 |
| cs6inh | Cầu thủ vừa tâng vừa đố tên cầu thủ, video cắt ghép, có ảnh mặt người dán vào | 37 chạm. **Bị tách thành 9 "người"** vì ảnh dán và việc cắt cảnh |
| d44ar8 | **Không phải tâng bóng.** Đây là thử thách khống chế bóng bổng: bóng ném từ ngoài vào, phải dập chết, ✅/❌ cho từng loại bóng | Không áp dụng (2 chạm) |

**Hai việc rút ra:**
- Cần một loại thử thách riêng cho khống chế bóng bổng, chấm theo từng lần thử: làm được hay hỏng.
- Các thông số được chỉnh khi nhìn chính 4 video này, nên kết quả trên chúng sẽ lạc quan hơn thực tế.

### 3.5 Các loại khác (nhảy, âm nhạc, mỹ thuật…)

Không chấm điểm, ghi "Không áp dụng".

---

## 4. Các loại luật đề xuất

Theo đặc tả, luật của challenge do nhãn hàng viết bằng chữ tự do và bị khoá sau khi đăng. Vì vậy mỗi challenge chỉ cần "dịch" luật một lần:
1. Model chuyển phần chữ thành các mẫu luật trong bảng dưới.
2. Nhân viên xác nhận bản dịch một lần.
3. Sau đó áp bản dịch cho mọi bài nộp.

Phần chữ không khớp mẫu nào được ghi "Không kiểm tự động".

| # | Mẫu luật | Ví dụ chữ của nhãn hàng | Dựa vào | Đợt |
|---|---|---|---|---|
| 1 | Đúng môn, đúng hoạt động | "Video phải là ném rổ" | Module `activity` | Ngay |
| 2 | Một người thực hiện | "Tự thực hiện một mình" | Module `people` | Ngay, nhưng cần nhãn `people` để đo |
| 3 | Số cú tối thiểu hoặc đúng N | "Ném đúng 10 cú" | Số cú ném | Ngay |
| 4 | Số cú vào tối thiểu | "Vào ít nhất 5 cú" | Số cú vào | Ngay với bóng rổ |
| 5 | Giới hạn thời gian | "Trong 60 giây" | Thời điểm cú ném và độ dài video | Ngay |
| 6 | Thấy được kết quả | "Phải thấy rổ trong khung hình" | Tỉ lệ cú "không chắc" | Ngay. Đây cũng là điều kiện để chấm điểm |
| 7 | Vị trí ném | "Ném từ vạch 3 điểm" | Cần đoán vị trí ném | Giai đoạn 2 |
| 8 | Tâng bóng tối thiểu | "Tâng 20 lần không rơi" | Đếm lần chạm | Ngay (đã duyệt làm tâng bóng ngay) |

**Không đề xuất:** phát hiện cắt ghép hay gian lận. Đặc tả để phần này cho bản sau; nó khó đo và dễ quy oan người chơi.

### Cách ra kết quả: có vùng xám theo sai số đã đo

- **Đạt:** giá trị máy đo vẫn vượt ngưỡng sau khi trừ sai số.
- **Không đạt:** giá trị máy đo vẫn dưới ngưỡng sau khi cộng sai số.
- **Không xác định:** giá trị nằm trong vùng sai số, hoặc thiếu bằng chứng.

**Ví dụ:** luật "vào ít nhất 5 cú". Ở bóng rổ, số cú vào máy đếm lệch tối đa 2 cú, nên:
- Máy đếm từ 7 trở lên: Đạt.
- Máy đếm từ 2 trở xuống: Không đạt.
- Máy đếm 3 đến 6: Không xác định.

Với số cú ném (lệch tối đa 1), vùng xám hẹp hơn. Vùng xám rộng nghĩa là sẽ có nhiều kết quả "Không xác định". Đó là cái giá để không quy oan; pipeline tốt hơn thì vùng xám hẹp lại.

**"Không xác định" nghĩa là gì:** máy không dám kết luận, vì con số nó đếm nằm quá sát ngưỡng so với sai số của chính nó. Đây không phải lỗi. Trên trang demo, kết quả này hiện màu vàng kèm các giây cần xem, để người xem tự xác nhận.

**Thử trên 7 video bóng rổ**, với luật "vào ít nhất K cú" (K từ 1 đến 20) và "ném ít nhất N cú" (N từ 1 đến 25):

| Vùng xám | "Vào ít nhất K cú": không xác định / kết luận sai | "Ném ít nhất N cú": không xác định / kết luận sai |
|---|---|---|
| Không có (±0) | 0 % / 2 % | 0 % / 2 % |
| ±1 cú | 10 % / 1 % | 8 % / 0 % |
| ±2 cú | 19 % / 0 % | 15 % / 0 % |

Ví dụ với K = 5 và vùng xám ±2: 2/7 video (co9tos, cvg9l7, máy đếm 4 cú vào) ra "Không xác định", dù thực tế cả hai đều không đạt. Thử thách thật thường đặt ngưỡng sát mức người chơi làm được, nên tỉ lệ "Không xác định" thực tế có thể cao hơn bảng này. Mẫu thử chỉ có 7 video từ 1 lượt chạy, nên con số chỉ để tham khảo.

Mình đã thử thay vùng xám cố định bằng độ tin cậy model tự báo cho từng cú, nhưng cách này không dùng được. Cú báo "trung bình" đúng 85 %, trong khi cú báo "thấp" lại đúng 7/7.

Mỗi kết quả luật kèm: giá trị đo, ngưỡng, các giây làm bằng chứng và một câu lý do ngắn.

---

## 5. Định dạng kết quả (tách khỏi 4 module)

```json
{
  "performance": {
    "applicable": true,
    "challenge_type": "basketball_shooting",
    "status": "scored",
    "people": [
      {
        "person": "Người 1",
        "attempts": 12, "made": 8, "accuracy": 0.67,
        "longest_streak": 3, "shots_per_minute": 9.1,
        "score": 67,
        "evidence_seconds": [2.1, 7.4, 11.0]
      }
    ],
    "formula_version": "score-v1",
    "model_version": "gpt-6-luna"
  },
  "rules": [
    {
      "rule": "min_made", "params": {"n": 5},
      "verdict": "pass",
      "measured": 8, "margin": 2,
      "evidence_seconds": [2.1, 7.4, 11.0],
      "reason": "Đếm được 8 cú vào, vượt ngưỡng 5 kể cả khi trừ sai số 2 cú."
    }
  ]
}
```

- `status` nhận một trong ba giá trị: `scored`, `unknown`, `not_applicable`.
- `verdict` nhận một trong ba giá trị: `pass`, `fail`, `unknown`.
- **Nơi hiện:** khung bên phải trang demo, và trang nội bộ cho nhân viên.
- Kết quả **không** ghi vào 4 module của khách và **không** ảnh hưởng xếp hạng.
- Nếu sau này khách muốn đưa phần này vào hệ thống của họ, có thể thêm module mới (ví dụ `performance`, `rules`). Việc đó do khách quyết.

---

## 6. Cách đánh giá trên 13 video

- **Điểm:** so số cú ném, số cú vào và tỉ lệ vào giữa máy và nhãn, theo từng video và từng người, rồi báo sai số trung bình.
- **Luật:** 13 video không có luật thật. Mình sẽ đặt một bộ luật thử cho từng video và ghi rõ đó là luật giả lập. Kết quả được tính hai lần, một lần từ nhãn và một lần từ máy, rồi đo tỉ lệ khớp và tỉ lệ "Không xác định".
- **Nhãn cần thêm (mình soạn sẵn, bạn kiểm):**
  - `people` cho 13 video.
  - `activity` cho 13 video.
  - `context` theo từ vựng của khách cho 13 video.
  - Số lần chạm bóng cho 4 video tâng bóng, nếu làm giai đoạn 2.

---

## 7. Kết quả duyệt (05/11)

1. **Công thức điểm:** ✅ duyệt như mục 3.1.
2. **Điểm tổng:** ✅ hiện cả điểm 0–100 lẫn **tổng điểm ghi được**, con số này tăng mỗi lần vào (bóng rổ, bóng đá sút) hoặc mỗi lần chạm (tâng bóng).
3. **Video nhiều người:** ✅ chấm theo từng người.
4. **Vùng xám:** ✅ ±1.
5. **Tâng bóng:** ✅ làm ngay trên 4 video có sẵn (mục 3.3), theo hướng B (mục 3.4). Bản đầu đã chạy; đang chờ nhãn để đo.
6. **Bộ 8 mẫu luật:** ✅ giữ nguyên.
