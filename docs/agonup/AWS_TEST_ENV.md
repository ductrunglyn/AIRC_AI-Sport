# Môi trường test AgonUp trên AWS (EC2)

Cài ngày 18/11/2026. Tài khoản AWS của khách, region `ap-southeast-1` (Singapore). **Không có mật khẩu hay khóa nào trong file này.**

## 1. Máy chủ

| Mục | Giá trị |
|---|---|
| Máy | EC2 `agonup-test`, t3.large (2 vCPU, 8 GB), Ubuntu 24.04, ổ 60 GB gp3 |
| IP cố định (Elastic IP) | `13.229.7.173` |
| Tên miền + HTTPS (24/11) | `apipre.agonup.com` → 13.229.7.173 (DNS do khách tạo). Chứng chỉ Let's Encrypt qua certbot (không email), hạn 22/02/2027, tự gia hạn bằng `certbot.timer` (`sudo certbot renew --dry-run` để thử). Vhost `agonup-apipre.conf` + `agonup-apipre-le-ssl.conf`; http→https cho tên miền này. Vhost IP (`agonup.conf`) giữ HTTP cho API và cho CloudFront lấy `/stream`; trang web mở bằng IP chuyển sang https (302, chỉ GET). `.env`: `APP_URL=https://apipre.agonup.com`, `SESSION_SECURE_COOKIE=true` |
| SSH | `ssh -i ~/.ssh/agonup_test_key_pair.pem ubuntu@13.229.7.173` |
| Security group `agonup-test-sg` | SSH 22 chỉ từ `113.178.52.173/32` (văn phòng); HTTP 80, HTTPS 443 mở; **MySQL 3306 không mở** |
| Mật khẩu (MySQL root, MySQL app, Workbench, backoffice) | Trên máy chủ: `~/agonup-credentials.txt` (chmod 600) |

Đổi IP văn phòng hoặc dùng mạng khác: EC2 → Security Groups → `agonup-test-sg` → Edit inbound rules → thêm SSH với Source "My IP".

## 2. Đã cài gì

| Thành phần | Chi tiết |
|---|---|
| Apache 2.4 + PHP 8.4 (FPM) | Vhost `/etc/apache2/sites-available/agonup.conf`, cổng 80, thư mục `/var/www/agonup/public` |
| MySQL 8.4.13 (kho MySQL chính thức) | Chỉ nghe `127.0.0.1`, giờ UTC, DB `agonup`, user `agonup` (app) và `workbench` |
| Backoffice + API mobile của khách | `/var/www/agonup`, commit `8322d1c` (nhánh `security-fixes` = bản đã sửa lỗi bảo mật). `APP_ENV=production`, `MEDIA_DISK=local`, `MEDIA_PROCESSING=true`, `AI_WORKER=external`, `STAFF_TWO_FACTOR=false` (môi trường test) |
| Queue worker | systemd `agonup-queue` (xử lý video bằng ffmpeg) |
| Scheduler | crontab của `ubuntu`: `php artisan schedule:run` mỗi phút |
| Dịch vụ AI (repo `agonup_ai`, thư mục `JD26_AI-Sport`, từ 01/12) | `/var/www/agonup/JD26_AI-Sport`, Python 3.12 venv `.venv`, gói `bball-bench[agonup]` (không có phần tâng bóng/torch) |
| Worker AI | systemd `agonup-ai-worker`, chạy bằng `www-data` (đọc được file video Laravel lưu với quyền 600), đọc video từ `/var/www/agonup/storage/app/media` |
| Trang demo real-time | systemd `agonup-demo` (127.0.0.1:8791, chế độ public có khóa) + `agonup-demo-tunnel` (cloudflared quick tunnel, HTTPS) |
| Bản stream (19/11) | Nhánh `video-streaming`: worker systemd `agonup-streams` (www-data, hàng đợi `streams`) tạo poster + preview 6 s + HLS 2 s cho mỗi video; Apache phục vụ `/stream/` (`/etc/apache2/conf-available/agonup-stream.conf`, Range, cache 1 năm). `.env`: `MEDIA_STREAMING=true`, `MEDIA_STREAM_URL=https://d3w1o7da3qgyvr.cloudfront.net` (CloudFront, stack CloudFormation tạo 20/11 (tên đề xuất `agonup-media-cdn-test`, region Singapore) từ `deploy/aws/media-cdn-test-ec2.yaml`; xoá stack = xoá distribution), `DB_QUEUE_RETRY_AFTER=1800`. Tạo lại: `sudo -u www-data php artisan media:prepare-streams --force` |
| Video | Chỉ 20 video mẫu của khách (`/var/www/agonup/JD26_AI-Sport/videos/Data`). 13 video nghiên cứu KHÔNG đưa lên |
| Khóa API AI | Key OpenAI của mình, trong `/var/www/agonup/JD26_AI-Sport/.env` (chmod 640) |

## 3. Đường dẫn và tài khoản

- **Lấy link hiện tại:** `ssh ... 'agonup-links'`. Link demo đổi mỗi khi tunnel khởi động lại.
- **Backoffice:** `https://apipre.agonup.com/login` (mở bằng `http://13.229.7.173/login` cũng tự chuyển sang đây)
  - `admin@agonup.test` (AgonUp administrator), `client@agonup.test` (Demo Sports Brand).
  - User app: `alice|bob|carol|dave@api.test`, `load01…load20@api.test`.
  - Chung một mật khẩu: dòng `BACKOFFICE_PASSWORD` trong `~/agonup-credentials.txt`.
- **Trang AI:** admin → `/admin/administration/ai`; khách hàng → `/o/1/ai` (AI Intelligence).
- **API mobile:** gốc `https://apipre.agonup.com` (không có tiền tố `/api`), ví dụ `POST /user/login`. `http://13.229.7.173` vẫn chạy cho API (không chuyển hướng) để các bài thử cũ không hỏng.

## 4. MySQL Workbench

New connection → **Standard TCP/IP over SSH**:

| Ô | Giá trị |
|---|---|
| SSH Hostname | `13.229.7.173:22` |
| SSH Username | `ubuntu` |
| SSH Key File | file `agonup_test_key_pair.pem` trên máy của bạn |
| MySQL Hostname / Port | `127.0.0.1` / `3306` |
| Username | `workbench` |
| Password | dòng `MYSQL_WORKBENCH_PASSWORD` trong `~/agonup-credentials.txt` |

User `workbench` có toàn quyền trên DB `agonup` (đọc/ghi). Cẩn thận khi sửa dữ liệu tay.

## 5. Vận hành

```bash
sudo systemctl status agonup-queue agonup-streams agonup-ai-worker agonup-demo agonup-demo-tunnel apache2 php8.4-fpm mysql
journalctl -u agonup-ai-worker -f            # log worker AI
tail -f /var/www/agonup/storage/logs/laravel-*.log
```

**Cập nhật (từ 01/12 chiều): một repo duy nhất `qrsimpleinc/agonup_ai`.**

- `/var/www/agonup` là bản git của `agonup_ai` (nhánh `main`): backoffice ở gốc, dịch vụ AI ở `/var/www/agonup/JD26_AI-Sport` (venv `.venv`, `.env`, `videos/Data`, `agonup_results/`, `frames/` nằm trong đó, git bỏ qua).
- Deploy key read-only: `~/.ssh/agonup_ai_deploy`, Host `github-agonup-ai`. Key `agonup_backoffice_deploy` không còn dùng.
- Lệnh `agonup-update` (hoặc `agonup-update <nhánh>`). `agonup-ai-update` và `agonup-backoffice-update` là tên khác của lệnh này.
  - Chỉ fast-forward: dừng nếu máy có sửa tay hoặc nhánh không chứa commit đang chạy.
  - Các bước: bật bảo trì, checkout, `composer install` (khi `composer.lock` đổi), `migrate --force`, cache, ghi `REVISION`, cài lại gói AI (khi `JD26_AI-Sport/pyproject.toml` đổi), kiểm tra import, khởi động lại `agonup-queue agonup-streams agonup-ai-worker agonup-demo`, reload php-fpm, tắt bảo trì.
- `agonup-ai-worker` và `agonup-demo` chạy trong `/var/www/agonup/JD26_AI-Sport`. File unit cũ sao lưu ở `/root/*.service.bak-20261201`, script cũ ở `/root/*.old-20261201`.
- `/opt/agonup-ai` (bản AI cũ) không còn dùng, để lại phòng khi cần quay lại. Bản sao code backoffice trước khi chuyển sang git: `~/agonup-backoffice-code-backup-20261201-0729.tgz` (có `.env`, chmod 600).

Tất cả dịch vụ tự chạy lại sau khi khởi động lại máy.

## 6. Chi phí ước tính

| Khoản | Giá |
|---|---|
| t3.large chạy 24/7 | 0,1056 USD/giờ ≈ 77 USD/tháng |
| Ổ 60 GB gp3 | ≈ 5 USD/tháng |
| Elastic IP gắn vào máy đang chạy | ≈ 3,6 USD/tháng |
| API AI | ≈ 0,0035 USD/video (4 module) |

Tắt máy khi không dùng (Stop, không Terminate) thì chỉ còn tiền ổ đĩa và Elastic IP.

## 7. Khác với production (theo kế hoạch AWS)

- Một máy duy nhất, không có RDS, S3, CloudFront, WAF hay HTTPS riêng cho backoffice (chỉ trang demo có HTTPS qua tunnel).
- Video lưu trên ổ EC2 (`MEDIA_DISK=local`), chưa dùng S3.
- `STAFF_TWO_FACTOR=false` và cài cả gói dev của Composer (để chạy seeder dữ liệu mẫu).
