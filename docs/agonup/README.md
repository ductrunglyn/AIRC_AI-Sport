# AgonUp: ghi chép yêu cầu khách hàng

Nhận ngày 04/11/2026 qua thư mục `YauCau/`, thư mục này sẽ bị xoá sau khi đọc xong. Mọi thứ cần giữ đã được chép sang đây:

| Tệp | Nội dung |
|---|---|
| [spec/AgonUp_Backoffice_Operational_Specification_v1.0_EN.md](spec/AgonUp_Backoffice_Operational_Specification_v1.0_EN.md) | Đặc tả chức năng backoffice v1.0 (12/10/2026), chuyển từ docx sang Markdown, chỉ giữ chữ |
| [spec/DEVELOPMENT_PLAN.md](spec/DEVELOPMENT_PLAN.md) | Kế hoạch và trạng thái backoffice Laravel do khách tự làm |
| [spec/MOBILE_API_PLAN.md](spec/MOBILE_API_PLAN.md) | Kế hoạch dựng lại API mobile (.NET cũ → Laravel), cũng do khách làm |
| [spec/API_SCREENS_README.md](spec/API_SCREENS_README.md) | Màn hình app mobile và API mỗi màn gọi |
| [spec/DESIGN_SYSTEM.md](spec/DESIGN_SYSTEM.md) | Hệ thiết kế backoffice (nền tối, nhấn màu vàng) |
| [spec/agonup_mysql_schema.sql](spec/agonup_mysql_schema.sql) | Schema MySQL 8.4 bản đầu, 34 bảng (giải nén từ `agonup_mysql_schema.sql.zip`) |
| [REVIEW_2026-11-04.md](REVIEW_2026-11-04.md) | Rà bảo mật và lỗi repo `agonup-backoffice`: lượt 1 đọc code + lượt 2 chạy test trong Docker |
| [review-tests/](review-tests/) | 32 test chứng minh các lỗi (bản sao của `tests/Feature/Review/` trong repo khách); tất cả PASS |
| [SECURITY_REVIEW_EN.md](SECURITY_REVIEW_EN.md) | Báo cáo rà bảo mật bằng tiếng Anh để gửi khách (06/11), chưa gửi |
| [DE_XUAT_DIEM_KY_NANG_VA_LUAT.md](DE_XUAT_DIEM_KY_NANG_VA_LUAT.md) | Đề xuất điểm kỹ năng và luật (đã duyệt 05/11) |
| [DICH_VU_AI.md](DICH_VU_AI.md) | Dịch vụ AI (4 module, worker, điểm/luật, real-time) và kết quả trên 24 video: 9 cũ + 15 video Data của khách (06/11); demo public qua tunnel |
| [BAO_CAO_YEU_CAU_VA_LAM_THEM.md](BAO_CAO_YEU_CAU_VA_LAM_THEM.md) | Báo cáo tổng hợp (06/11): việc khách yêu cầu (rà bảo mật, 4 module, worker) và phần làm thêm (điểm/luật, demo real-time, đánh giá 24 video). Cùng nội dung với bản Claude Docs |
| [E2E_INTEGRATION_REPORT_EN.md](E2E_INTEGRATION_REPORT_EN.md) | Chạy thử đầu–cuối backoffice + API + AI (13/11): giả lập app tải video qua S3, kết quả AI hiện trong backoffice, 8 lỗi mới R1–R8 (nhạy cảm, chưa gửi) |
| [SECURITY_FIXES_EN.md](SECURITY_FIXES_EN.md) | Bản sửa lỗi bảo mật (17/11) theo yêu cầu khách "solve the vulnerabilities and update on git": nhánh `security-fixes` trên repo khách (commit 61578ed + 8322d1c), 29 mục đã sửa, 7 mục cần khách quyết định; bản gốc ở `docs/SECURITY_FIXES.md` trong repo khách |
| [VIDEO_STREAMING_REPORT_EN.md](VIDEO_STREAMING_REPORT_EN.md) | Tăng tốc timeline và phát video (19/11) theo yêu cầu khách "stream videos from S3 → CloudFront": poster + preview 6 s + HLS 2 s trên nhánh `security-fixes` của repo khách (commit 20db344 + bbb967e), đã chạy trên EC2, số đo 4G giả lập, template CloudFront ở `deploy/aws/` |
| [TIMELINE_EXAMPLE_EN.md](TIMELINE_EXAMPLE_EN.md) | Trả lời khách "how to get the timeline" (24/11): endpoint feed (`items/feed`, `items/feedParent`, `V2/feed/publicList`), lệnh curl đã chạy thử trên EC2, app SwiftUI mẫu (poster + preview tự phát + pool AVPlayer + tải trước + HLS toàn màn hình; mới kiểm tra cú pháp bằng swiftc 6.0, chưa chạy trên iPhone) |
| [TIMELINE_REPORT_EN.md](TIMELINE_REPORT_EN.md) | Timeline theo SQL cũ của khách (25/11): điểm viral, lượt xem `item_views`, chặn hai chiều, feed có cả video tham gia (commit 9a58400 trên security-fixes, đã chạy trên EC2); đánh giá ElastiCache với số đo 5,5k/55k/420k mục (41 ms/420 ms/3,3 s) → chưa cần Redis lúc ra mắt |
| [AWS_DEPLOYMENT_PLAN_EN.md](AWS_DEPLOYMENT_PLAN_EN.md) | Kế hoạch triển khai AWS (13/11): S3 Transfer Acceleration, CloudFront, ECS Fargate, SQS, RDS; số worker và chi phí cho 5.000 video/ngày |
| `local/` (không đưa lên git) | Bản gốc: file docx đặc tả và `agonup-screens.pdf` (15 trang ảnh màn hình app kèm API, 20 MB) |

Không chép NexEER (`NexEER-Setup-0.15.0-x64.exe.zip` cho Windows, `NexEER-Mac.zip` là ứng dụng macOS). Đây là công cụ viết bằng Rust mà khách tự làm để quản lý MySQL và sơ đồ EER, thay cho MySQL Workbench. Mình không cần nó vì đã có schema dạng SQL, và cũng chưa chạy thử.

## 1. Khách đã gửi gì, theo thứ tự

1. "Here there is the project description. I am preparing the backoffice and the api and I will share with you. It is mostly done with Claude, so we have to check security and bugs." Kèm theo đặc tả backoffice (docx).
2. "This is the actual app how it works, that will be done by agonup directly." Kèm `API_SCREENS_README.md`.
3. "This is the db schema." Kèm `agonup_mysql_schema.sql.zip`, `DESIGN_SYSTEM.md`, `DEVELOPMENT_PLAN.md`, `MOBILE_API_PLAN.md` và `agonup-screens.pdf`.
4. "Don't do backoffice and api because I am doing them and will share with you."
5. NexEER: công cụ quản lý MySQL/EER, khách tự viết lại vì các bản MySQL Workbench mới đã bỏ nhiều chức năng.
6. Mã nguồn được đưa lên https://github.com/qrsimpleinc/agonup-backoffice.git. Ngày 04/11 đã clone được bằng tài khoản của mình, bản clone ở `/home/hoangtrung/hdtrungoi/agonup-backoffice`.

## 2. AgonUp là gì

App mobile (iOS, Android) cho thi thử thách bằng video:
- Một người đăng **challenge** kèm một video gốc (parent).
- Người khác nộp **submission**, mỗi người 1 video cho mỗi challenge.
- Cộng đồng bình chọn để xếp hạng.

Mô hình kinh doanh mới:
- **Khách hàng tổ chức**, tức các nhãn hàng, sở hữu các **Arena** chạy theo **chu kỳ tháng**.
- Mỗi chu kỳ có hạn mức số submission (quota).
- Hai backoffice dùng chung dữ liệu:
  - **AgonUp Admin**: toàn nền tảng.
  - **Client Backoffice**: từng tổ chức.
- Có màn hình **AI Intelligence** cho khách hàng.

Công nghệ: Laravel 13, Livewire 4, MySQL 8.4 trên Amazon RDS, video lưu trên S3. API mobile cũ viết bằng .NET và không có mã nguồn, nên khách dựng lại theo kiểu hộp đen trong cùng codebase Laravel. Trạng thái ngày 28/10:
- Backoffice xong phase 0–7, 143 test.
- API mobile có 174 test.
- Đã có worker AI "Claude vision trên frame thumbnail".

## 3. Phân chia việc

| Phần | Ai làm | Ghi chú |
|---|---|---|
| App mobile iOS/Android | AgonUp | Không liên quan tới mình |
| Backoffice và API mobile (Laravel) | Khách | **Không làm.** Chỉ nhận code |
| Rà bảo mật và lỗi trong code backoffice và API | **Mình** | Khách nói rõ: "mostly done with Claude, so we have to check security and bugs". Đang chờ quyền vào repo |
| Phân tích video bằng AI (đặc tả mục 10) | **Mình, cần khách xác nhận** | Khách chưa nói thẳng. Nhưng đây đúng là sản phẩm hiện tại của repo này, và DEVELOPMENT_PLAN §12 ghi phần này còn mở: "Analyzers other than Claude, and OCR/video-level analysis beyond the thumbnail frame" |

## 4. Việc 1: rà bảo mật và lỗi (chờ repo)

Danh sách cần kiểm, rút ra từ chính tài liệu của khách:

- **Phân quyền và tách tenant:**
  - `/o/{organization}`: truy cập trực tiếp bằng ID của tổ chức khác, tức IDOR.
  - Staff bị giới hạn theo `staff_assignments.organization_id`.
  - Quyền phải được kiểm lại ở mọi action Livewire, không chỉ ở `mount()`.
  - Các thuộc tính public của Livewire có thể bị sửa từ phía trình duyệt.
  - Khi thu hồi quyền phải có hiệu lực ngay.
- **Đăng nhập:**
  - Staff bắt buộc 2FA.
  - API cũ nhận `email`/`pass` trên query string, phải bị xoá khỏi log.
  - JWT: cách ký, thời hạn, khoá bí mật.
  - Hash mật khẩu ASP.NET v2/v3 được nâng cấp khi đăng nhập.
  - Giới hạn tần suất cho login, recoverpass, join.
- **Dữ liệu nhạy cảm:**
  - File CSV xuất cho khách không được chứa email hay dữ liệu riêng tư.
  - Có file `.env` hay khoá nào bị commit vào repo không.
  - Presigned URL hiện lộ khoá của IAM user (khách tự ghi nhận).
- **Mã truy cập challenge:** `code_hash BINARY(32)`. Nếu là SHA-256 không salt của mã ngắn thì vét cạn được. Đường validate cũng cần giới hạn tần suất.
- **Upload:**
  - Kiểm MIME và kích thước file.
  - Khoá lưu trữ không được tạo từ tên file người dùng đặt.
  - URL ký ở môi trường local.
- **Giao dịch quota:**
  - `SELECT … FOR UPDATE` trên `arena_cycles`.
  - Tính lũy đẳng nhờ `request_key` và `publish_request_key`.
  - Không hoàn quota khi ẩn submission.
- **Lỗi web thông thường:** SQL injection trong truy vấn analytics viết tay, XSS (`{!! !!}` trong Blade), CSRF, CSP, mass assignment với các cột generated.
- **Endpoint test công khai:** `/test/mail/*`, `/user/test` không được dựng lại ở chế độ public.
- **Worker AI:**
  - Chữ trong video người dùng có thể chứa prompt injection.
  - Đầu ra của model phải được kiểm theo schema trước khi ghi vào DB.
- **Phụ thuộc:** chạy `composer audit` và `npm audit`.

Môi trường cần có để chạy: PHP 8.4, Composer, MySQL 8.4 (Docker), Pest. Chỉ chạy với dữ liệu seed, không dùng dữ liệu production.

## 5. Việc 2 (cần xác nhận): module AI phân tích video

Yêu cầu trong đặc tả mục 10, so với những gì repo này đã có:

| Yêu cầu | Hiện trạng repo |
|---|---|
| Sản phẩm và thương hiệu nhìn thấy | Có `scripts/brand_probe.py`: 75/80 phát hiện kiểm được là đúng, khoảng $0,0074 mỗi video |
| Môi trường (trong nhà/ngoài trời, sân bóng/phòng gym) | Chưa có; dễ gộp vào cùng lượt gọi |
| Người xuất hiện (một người hay nhiều người) | Chưa có |
| Hoạt động đang làm | Chưa có. Pipeline phát hiện cú ném, vào/trượt thì có, nhưng chấm điểm kỹ năng và kiểm luật thuộc bản phát hành sau (mục 13) |
| Trả `Unknown` khi không xác định được | Cần thêm vào đầu ra |

Các quy định bắt buộc:
- **Trạng thái:** `queued`, `processing`, `completed`, `failed`, `not_analyzable`.
- **Chạy lại:** kết quả mới thay kết quả cũ, không đếm trùng.
- **Lưu kèm kết quả:** `model_version`, `analyzed_at`, độ tin cậy.
- **Video gốc:** phân tích riêng và loại khỏi số liệu tổng hợp của người tham gia.
- **Module tắt:** không được tạo ra giá trị 0.
- **Không suy đoán:** không suy đặc điểm nhân khẩu từ khuôn mặt, không lập hồ sơ AI cho từng người.
- **Vị trí:** vị trí suy ra từ video tách riêng khỏi quốc gia của tài khoản.
- **Ai thấy gì:** khách hàng chỉ thấy số liệu tổng hợp. Kết quả từng video chỉ dành cho nhân viên AgonUp duyệt.

Hợp đồng dữ liệu là bảng `ai_analyses`, mỗi cặp (`media_asset_id`, `ai_module_id`) có 1 dòng, với các cột `attributes_json`, `confidence_json`, `attempt_count`, `last_error`. Module nào bật cho tổ chức nào nằm ở `ai_modules` và `organization_ai_modules`.

Bản nháp `attributes_json` dưới đây chưa thống nhất với khách. Phải chỉnh lại sau khi đọc code worker của họ:

```json
{
  "environment": {"setting": "indoor|outdoor|unknown", "venue": "basketball_court|football_pitch|gym|street|home|other|unknown"},
  "brands": [{"brand": "Adidas", "category": "footwear", "first_seen_s": 12.0}],
  "people": {"participation": "solo|multiple|unknown", "max_visible": 2},
  "activity": {"sport": "basketball|football|tennis|other|unknown", "action": "shooting|juggling|dribbling|other|unknown"}
}
```

## 6. Câu hỏi xác nhận module AI (tiếng Việt)

Code của khách đã có worker AI (`app/Domain/Ai/ClaudeVisionAnalyzer.php`):
- **Cách chạy:** dùng Claude xem **một ảnh thumbnail** của mỗi video, gọi 1 lần cho mỗi module.
- **4 module:** `environment`, `products_brands`, `people`, `activity`.
- **Cách gắn analyzer khác:** qua interface `VideoAnalyzer`.

1. Bạn có muốn bên mình làm phần phân tích video bằng AI không, hay chỉ cần rà bảo mật và lỗi code? Nếu có: thay hẳn bộ phân tích hiện tại (Claude, một ảnh thumbnail), hay chạy song song để so sánh?
2. Có giữ nguyên 4 module và định dạng `attributes_json` hiện có không? Hay bên mình được đề xuất định dạng mới, ví dụ thêm loại vật thể mang thương hiệu (giày, áo, bóng, biển quảng cáo) và thời điểm xuất hiện trong video?
3. Dùng model của hãng nào? Bên mình đã thử OpenAI gpt-6-luna trên 13 video, khoảng $0,0074 mỗi video cho riêng phần thương hiệu. Còn code của bạn đang dùng Claude. Ai trả phí API, và chi phí tối đa cho mỗi video là bao nhiêu?
4. Muốn tích hợp theo cách nào?
   - Viết một class PHP cắm vào `VideoAnalyzer` trong repo của bạn,
   - hay một dịch vụ riêng (Python) nhận việc từ hàng đợi, hoặc đọc bảng `ai_analyses`?
   
   Dịch vụ đó lấy video từ S3 bằng cách nào?
5. Yêu cầu về thời gian: kết quả cần có trong bao lâu sau khi người dùng nộp video? Video dài nhất là bao nhiêu (hiện `MEDIA_MAX_SECONDS` = 180 giây)?
6. Bạn có thể gửi video mẫu thật từ các Arena, kèm quyền sử dụng, để bên mình đo độ chính xác không? Nếu có nhãn đúng do người gán thì càng tốt.
7. Các phần thuộc bản sau, như chấm điểm kỹ năng và kiểm tra luật (bên mình đã có pipeline phát hiện cú ném, vào hay trượt), có nằm trong kế hoạch không? Nếu có thì vào lúc nào?

## 7. Câu hỏi gửi khách (tiếng Anh, bản cũ, dán được ngay)

1. Scope: should we build the video-level AI analyzer that fills `ai_analyses` (environment, brands, people, activity), extending or replacing the current Claude thumbnail worker? Which `ai_modules.module_code` values do you use?
2. Provider and cost: which LLM provider should it use (we benchmarked OpenAI gpt-6-luna; your worker uses Claude)? Whose API account pays, and is there a cost ceiling per video?
3. Integration: what is the queue message format (Redis or SQS)? How does the worker read the video (presigned URL or a read role on the bucket)? Does it write `ai_analyses` directly or call an internal endpoint?
4. Security review: what is in scope (backoffice and the mobile API)? What output do you want (a written report, GitHub issues or pull requests)? We will run it locally on seeded data only.
5. Test data: can you share sample Arena submission videos, with permission to use them, so we can measure accuracy for environment, people and activity?
