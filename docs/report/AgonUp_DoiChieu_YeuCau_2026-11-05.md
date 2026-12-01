# Đối chiếu yêu cầu khách hàng AgonUp — còn gì chưa xử lý

Ngày lập: 05/11/2026. Người lập: bên mình (rà soát).

Mục đích: rà lại toàn bộ yêu cầu khách đã gửi (trong `YauCau/`, nay đã chép sang `docs/agonup/`) và đánh dấu từng việc **xong / đang làm / chưa xử lý / chờ quyết định**. Nguồn đối chiếu: `docs/agonup/README.md` (§1 lời khách, §4 checklist bảo mật, §5–6 module AI) và `docs/agonup/REVIEW_2026-11-04.md` (kết quả rà).

Quy ước dấu: ✅ xong · 🟡 đang làm / một phần · ⬜ chưa xử lý · ⏸ chờ bạn hoặc chờ khách quyết định · ⛔ không thuộc phần mình.

---

## A. Yêu cầu cấp cao (khách nói thẳng)

| # | Khách yêu cầu | Trạng thái | Ghi chú |
|---|---|---|---|
| 1 | Rà **bảo mật và lỗi** code backoffice + API mobile ("mostly done with Claude, so we have to check security and bugs") | 🟡 đang làm | Lượt 1 đọc code + lượt 2 chạy test đã xong (3 lỗi Cao, 9 Trung bình, 7 Thấp; 29 test chứng minh đều PASS). Còn vài vùng chưa đọc kỹ và báo cáo tiếng Anh chưa viết — xem mục C. |
| 2 | **Không** làm backoffice và API ("don't do backoffice and api because I am doing them") | ✅ đang tuân thủ | Chỉ đọc và viết test chứng minh, không sửa code sản phẩm của khách. |
| 3 | Nhận mã nguồn từ GitHub (`qrsimpleinc/agonup-backoffice`) | ✅ xong | Đã clone về `/home/hoangtrung/hdtrungoi/agonup-backoffice` (commit `ef51230`). |
| 4 | Module **AI phân tích video** (đặc tả §10) | ⏸ chờ khách xác nhận | Khách **chưa nói thẳng** giao việc này. 7 câu hỏi xác nhận đã soạn (README §6) nhưng **chưa gửi khách**. |
| 5 | NexEER (công cụ Rust quản lý MySQL/EER) | ⛔ không cần | Khách chỉ giới thiệu, không yêu cầu làm gì. Đã có schema dạng SQL nên không dùng; không chạy file nhị phân. |

**Kết luận mục A:** yêu cầu chính (số 1) đã làm phần lớn nhưng **chưa khép lại**; số 4 **chưa khởi động** vì còn chờ khách trả lời.

---

## B. Checklist rà bảo mật (từ chính tài liệu khách — README §4), từng mục

| Hạng mục khách nêu | Trạng thái | Bằng chứng / ghi chú |
|---|---|---|
| IDOR `/o/{organization}` bằng ID tổ chức khác | ✅ kiểm | `ResolveOrganization` chặn; test phân quyền của khách + của mình xanh. |
| Staff bị giới hạn theo `organization_id` | ✅ kiểm | Middleware kiểm đúng; staff phạm vi tổ chức không vào được tổ chức khác. |
| Kiểm quyền lại ở **mọi action Livewire**, không chỉ `mount()` | 🟡 một phần | **Phát hiện T9**: thao tác GHI có kiểm lại (an toàn), nhưng thao tác ĐỌC/EXPORT trên tab đang mở vẫn chạy sau khi đã bị thu hồi quyền. |
| Thuộc tính public của Livewire bị sửa từ trình duyệt | ✅ kiểm | **T2** chứng minh sửa `allowedIds` để moi username. |
| Thu hồi quyền có hiệu lực ngay | 🟡 một phần | **T9**: không tức thì với thao tác đọc (do `org/staff/staff.2fa` không là persistent middleware). Đã thử bản vá chạy đúng. |
| Staff bắt buộc 2FA | 🟡 một phần | Middleware `RequireStaffTwoFactor` có tồn tại; nhưng **trang bật/quản lý 2FA chưa đọc kỹ**, và T9 cho thấy `staff.2fa` không persistent. |
| API cũ nhận `email`/`pass` trên **query string** → phải xoá khỏi log | ⬜ **chưa xử lý** | `/user/login` đọc được credential từ query (`$request->input` gồm cả query). App tự nó không ghi log credential, **nhưng** `?email=&pass=` sẽ lọt vào log của ALB/CloudFront/web server. Chưa viết thành finding, chưa kiểm cấu hình log của tầng proxy. |
| JWT: cách ký, thời hạn, khoá bí mật | ✅ kiểm | **T8**: `JWT_SECRET` mặc định = `APP_KEY`; token không bị thu hồi khi đổi/đặt lại mật khẩu (sống 6h). |
| Hash mật khẩu ASP.NET v2/v3 nâng cấp khi đăng nhập | ✅ kiểm | Có `verifyAndUpgrade`; test `ImportTest`/legacy của khách phủ. |
| Giới hạn tần suất login / recoverpass / join | ✅ kiểm | Có throttle; **T4** ghi nhận riêng `/V2/discovery` **không** throttle. |
| CSV xuất cho khách **không** chứa email/PII | ✅ kiểm | Xác nhận CSV chỉ có số liệu tổng hợp + tên tổ chức (`Metrics::LABELS`, `byClient`), không có email người tham gia. |
| `.env` / khoá bị commit vào repo | ✅ kiểm | `.env` nằm trong `.gitignore`; quét mã tracked + lịch sử git không thấy khoá AWS/Anthropic/private key. |
| Presigned URL lộ khoá IAM (khách tự ghi nhận) | 🟡 một phần | Xác nhận đúng: `temporaryUploadUrl` ký bằng IAM key tĩnh (`AWS_ACCESS_KEY_ID`), nên Access Key ID lộ trong `X-Amz-Credential` (secret thì không). Khuyến nghị dùng IAM role/STS — đúng như ghi chú production trong `.env.example`. Chưa viết thành finding. |
| Mã truy cập challenge `code_hash BINARY(32)`: SHA-256 không salt mã ngắn → vét cạn; validate cần throttle | 🟡 một phần | Đường validate **có** throttle 10/phút. Hash là `sha256(code)` **không salt**. Chưa đánh giá độ dài/entropy mã để kết luận có vét cạn được không — **cần phân tích thêm**, chưa viết finding. |
| Upload: kiểm MIME + kích thước | ✅ kiểm | **C3**: đường API không giới hạn (vấn đề); đường form backoffice có `mimetypes`+`max`. |
| Khoá lưu trữ không tạo từ tên file người dùng | ✅ kiểm | **L4**: đuôi file lấy từ tên client đặt. |
| URL ký ở môi trường local | ✅ kiểm | `receiveLocalUpload` kiểm chữ ký + chặn `..`. |
| Giao dịch quota: `FOR UPDATE`, lũy đẳng, không hoàn quota khi ẩn | ✅ kiểm | 4 test `concurrency` của khách xanh; đã đọc `AcceptSubmission`. |
| SQL injection trong analytics viết tay | ✅ kiểm | Không thấy; truy vấn dùng tham số ràng buộc. |
| XSS `{!! !!}` trong Blade | ✅ kiểm | Chỉ 1 chỗ, in mã QR, không nhận dữ liệu người dùng. |
| CSRF / CSP / security headers | ✅ kiểm | Có `SecurityHeaders`, test header của khách xanh. |
| Mass assignment với cột generated | ⬜ **chưa kiểm riêng** | Chưa dựng ca test riêng cho cột generated; `password_hash` có `guarded` (tốt). |
| Endpoint test công khai `/test/mail/*`, `/user/test` không dựng lại | ✅ kiểm | Không có route tương ứng (ghi chú trong `routes/legacy-api.php` xác nhận cố ý bỏ). |
| Worker AI: prompt injection + kiểm schema đầu ra | ✅ kiểm | **T6**: không kiểm schema; chữ do model/video chọn hiện thẳng lên dashboard khách. |
| Chạy `composer audit` và `npm audit` | ✅ kiểm | `symfony/mime` v8.1.7 dính CVE-2026-45070 (nâng ≥ 8.1.10); `npm audit` sạch. |

**Kết luận mục B:** đa số đã kiểm. **Chưa xử lý trọn vẹn** 5 mục: (1) credential trên query string lọt log, (2) hash mã truy cập challenge, (3) presigned lộ Access Key ID, (4) mass assignment cột generated, (5) trang 2FA. (1)–(3) nên trở thành finding mới trong `REVIEW`.

---

## C. Tổng hợp việc CHƯA xử lý (gộp lại cho dễ theo dõi)

### C1. Vùng code chưa đọc kỹ (thuộc việc rà của mình)
- `ManageCommercial` (kích hoạt gói, gia hạn), `ManageArenas`, `ExpireCycles`.
- `ImportLegacy` (lệnh artisan nhập dữ liệu cũ).
- `Insights`, `Ranking`, trang bật/quản lý **2FA**.
- Cấu hình **upload tạm của Livewire** (`LIVEWIRE_TEMPORARY_FILE_UPLOAD_DISK`).

### C2. Phát hiện mới cần bổ sung vào `REVIEW_2026-11-04.md`
- **T10 (đề xuất):** `/user/login` chấp nhận `email`/`pass` trên query string → lọt vào log tầng proxy/ALB/CloudFront. Khắc phục: chỉ nhận trong body, hoặc chặn ghi query ở tầng hạ tầng.
- **T11 (đề xuất):** `code_hash` là SHA-256 không salt của mã truy cập challenge; cần xác định độ dài mã để đánh giá rủi ro vét cạn ngoại tuyến nếu DB bị lộ.
- **T12 (đề xuất):** presigned PUT ký bằng IAM access key tĩnh → Access Key ID lộ trong URL; nên dùng IAM role/STS (đúng ghi chú production của khách).

### C3. Việc chờ **bạn** quyết (không phải khách)
- ⏸ Gửi **7 câu hỏi xác nhận module AI** (README §6) cho khách.
- ⏸ Viết **báo cáo tiếng Anh** gửi khách (kèm bảng mức độ, cách tái hiện = các test review, bản vá gợi ý cho C1/C2/T1/T6/T9 và nâng `symfony/mime`).
- ⏸ **Commit** `docs/agonup` + `docs/report` trong repo JD26 (không kèm dòng `Co-Authored-By` theo ý bạn).
- ⏸ Xoá thư mục `YauCau/` — mọi thứ cần giữ đã chép sang `docs/agonup/`; xoá được an toàn khi bạn đồng ý.

### C4. Việc chờ **khách**
- Trả lời 7 câu hỏi module AI (quyết định có giao phần AI cho mình không).
- Nếu giao AI: gửi video mẫu thật kèm quyền sử dụng và nhãn đúng (để đo độ chính xác).

---

## D. Việc KHÔNG thuộc phần mình (ghi rõ để khỏi nhầm)

- ⛔ App mobile iOS/Android — AgonUp tự làm.
- ⛔ Code backoffice và API mobile — khách tự viết; mình chỉ rà, không sửa.
- ⛔ NexEER — công cụ nội bộ của khách.

---

## Tóm tắt một dòng

Yêu cầu **duy nhất khách nói thẳng** (rà bảo mật + lỗi) đã làm phần lớn nhưng còn **5 hạng mục trong checklist + 4 vùng code** chưa khép và **báo cáo tiếng Anh chưa gửi**; yêu cầu **module AI chưa khởi động** vì đang chờ khách trả lời 7 câu hỏi xác nhận.
