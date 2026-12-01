# Backend FastAPI

Backend tiếp nhận telemetry MQTT, lưu PostgreSQL, tính trạng thái ngập, phục vụ dự báo và xếp hạng tuyến. Schema được quản lý bằng Alembic; các chức năng chính gồm trạm, lịch sử đo, điểm mô phỏng, GeoJSON, tìm địa chỉ, định tuyến và biển cảnh báo.

## Cài đặt và chạy

Dùng quy trình tại [README gốc](../README.md): Python 3.14 x64, Node.js 24 và Docker Desktop. Chạy `CAI_DAT_LAN_DAU.bat` rồi `MO_PROJECT.bat` từ gốc repo. Setup tạo môi trường Python, cấu hình kết nối, migration và dữ liệu ban đầu.

API mặc định ở `http://127.0.0.1:8011`; Swagger ở `/docs`, liveness ở `/api/health`, readiness ở `/api/ready`. Chạy một worker vì MQTT subscriber nằm trong tiến trình ứng dụng. Không chạy thêm instance dùng cùng MQTT client ID.

Cổng database/broker của bản cài đặt là `5443/1894`; dùng cấu hình `.env` do setup tạo. Đổi mật khẩu trong `.env` không tự đổi mật khẩu đã lưu trong volume database hoặc file hash broker.

## Luồng xử lý

1. Subscribe `flood/+/telemetry` với QoS 1.
2. Kiểm payload, topic, trạm hoạt động, thời gian và giá trị cảm biến.
3. Ghi số đo, chống trùng theo `(station_id, boot_id, seq)`; sắp lịch sử theo thời gian đo.
4. Trả trạng thái ngập theo ngưỡng từng trạm và chất lượng dữ liệu riêng biệt. Giá trị 0 cm hợp lệ; dữ liệu cũ/thiếu không được coi là bình thường.
5. Tạo vùng ngập phục vụ hiển thị, định tuyến và cảnh báo. Backend kiểm các tuyến ứng viên trước khi áp dụng chính sách xếp hạng.

Xem [giao thức JSON và API](../docs/GIAO_TIEP_HE_THONG.md), [kiến trúc](../docs/KIEN_TRUC_TONG_QUAN.md) và [các nhánh dự báo](../docs/research-integration.md).

## Cấu hình

- `DEMO_ENABLED`, `STATIONS_ENABLED`, `RESEARCH_ENABLED`: bật các chức năng tương ứng; setup bật cho bản chạy local.
- `ROUTE_RANKING_POLICY=budget`, `ROUTE_DETOUR_BUDGET_SECONDS=120`: cấu hình xếp hạng mặc định của setup.
- `ORS_FALLBACK_TO_VALHALLA=true`: setup cho phép dùng Valhalla khi không có khóa ORS; các dịch vụ đường/địa chỉ cần Internet.
- `ADMIN_API_KEY`: tùy chọn bảo vệ các thao tác quản trị. Đây không phải hệ thống đăng nhập/phân quyền nhiều người dùng.
- Cấu hình cụ thể và giá trị mặc định ở `app/config.py`. Hình học ngập, ngưỡng và dữ liệu mô phỏng là giả định thử nghiệm, không phải tiêu chuẩn an toàn giao thông.

## Kiểm thử

Tại thư mục `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Test database và test gửi MQTT thật là tùy chọn: `RUN_DATABASE_TESTS=1`, `RUN_MQTT_TESTS=1`. Chỉ bật trên database/broker kiểm thử đã migrate; test tích hợp có tạo dữ liệu. Không chạy đồng thời subscriber trùng client ID. Phạm vi đã kiểm nằm ở [PORTABLE_VERIFICATION.json](../PORTABLE_VERIFICATION.json).

MQTT ACK không xác nhận database đã ghi bền thành công; hệ thống chưa có đầy đủ cơ chế lưu bền/gửi bù của thiết bị. Cấu hình phần cứng và thử nghiệm mất kết nối là bước riêng của tích hợp thiết bị.
