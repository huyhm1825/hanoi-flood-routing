# Kiến trúc hệ thống

Hệ thống thử nghiệm kết hợp quan trắc ngập, dự báo ngắn hạn và xếp hạng tuyến đường cho khu vực Hà Nội. Dữ liệu nghiên cứu NYC, dữ liệu mô phỏng và dữ liệu thiết bị được phân biệt về nguồn và giới hạn sử dụng.

```mermaid
flowchart TD
    E[ESP32 và cảm biến] -->|Telemetry| M[Mosquitto MQTT]
    S[Bộ phát mô phỏng / phát lại] --> M
    M --> B[FastAPI: kiểm tra và tiếp nhận]
    B --> D[(PostgreSQL: trạm và số đo)]
    D --> H[Trạng thái ngập và chất lượng dữ liệu]
    H --> F[React + Leaflet: bản đồ và lịch sử]
    D --> A[Dự báo trực tuyến trên lịch sử hợp lệ]
    A --> H
    F -->|Điểm đi, điểm đến, nguồn dữ liệu| R[Backend định tuyến]
    V[Valhalla / OSRM] -->|Tuyến ứng viên| R
    H --> R
    R --> K[Lọc vùng đỏ và xếp hạng Budget120]
    K --> F
    H --> J[Cảnh báo giao lộ theo hướng xe]
    J --> F
    N[Bundle nghiên cứu NYC] --> P[API và trang dự báo riêng]
```

## Thành phần

| Thành phần | Trách nhiệm |
|---|---|
| ESP32 và cảm biến | Đo khoảng cách, suy ra mực nước theo hiệu chuẩn, gửi telemetry; phần cứng cần cấu hình riêng |
| Mosquitto | Chuyển bản tin MQTT từ thiết bị/bộ mô phỏng tới backend |
| FastAPI, SQLAlchemy, Alembic | Kiểm dữ liệu, lưu và truy vấn, quản lý schema, cung cấp HTTP API |
| PostgreSQL | Lưu trạm, lịch sử số đo và điểm mô phỏng; dữ liệu tồn tại trong volume Docker |
| React, TypeScript, Vite, Leaflet | Bản đồ, trạng thái, biểu đồ, quản lý điểm, lựa chọn tuyến và các trang dự báo |
| Các mô hình dự báo | Chuyển lịch sử hợp lệ thành độ sâu dự báo hoặc điểm cảnh báo; mỗi bundle có schema và phạm vi riêng |
| Valhalla/OSRM và lớp xếp hạng | Sinh ứng viên; loại tuyến không hợp lệ/giao vùng đỏ; so ETA và mức tiếp xúc vùng vàng |

## Dữ liệu đến giao diện

1. Thiết bị hoặc bộ mô phỏng phát JSON lên `flood/<device_id>/telemetry`. Trạm phải được đăng ký và đang hoạt động.
2. Backend kiểm topic, mã trạm, thời gian và tính nhất quán của phép đo. Khóa `(station_id, boot_id, seq)` chống ghi trùng.
3. Bản ghi hợp lệ được lưu vào PostgreSQL. Backend tính trạng thái ngập từ ngưỡng từng trạm, đồng thời xác định dữ liệu mới, cũ, lỗi hoặc thiếu.
4. Web lấy snapshot qua HTTP; backend cũng có luồng SSE. Lịch sử số đo được truy vấn qua API để vẽ biểu đồ. Cập nhật trên web không thay thế việc lưu trữ trong database.
5. Khi số đo thay đổi hoặc quá hạn, tuyến đã tính được đánh dấu lỗi thời. Người dùng có thể yêu cầu tính lại theo dữ liệu hiện hành.

Trình duyệt xin quyền vị trí để lấy tọa độ điểm đi; backend tra tên đường qua dịch vụ địa chỉ. GPS trình duyệt không phải GPS của ESP32. Tọa độ vẫn dùng được nếu dịch vụ tên đường không trả kết quả.

## Dự báo và định tuyến

AI trên bản đồ chính dùng mô hình huấn luyện mô phỏng với chân trời 15/30 phút. Hai trang `/forecast` và `/forecast/rain` dùng bundle nghiên cứu riêng; không lấy chỉ số NYC gán cho model trực tuyến. Xem [luồng dự báo](research-integration.md).

Budget120 lấy tuyến hợp lệ nhanh nhất sau lọc đỏ làm mốc, giới hạn phần ETA tăng thêm ở 120 giây rồi ưu tiên giảm tiếp xúc vùng vàng. Đây là tối ưu trong tập ứng viên sẵn có. Hình học ngập và thời gian di chuyển đều có giới hạn; kết quả không bảo đảm an toàn thực địa.

Biển cảnh báo web sử dụng 5 giao lộ lớn và hướng tiếp cận để tổng hợp các điểm ngập phía trước. Nội dung mang tính cảnh báo, người tham gia giao thông tự lựa chọn hướng đi. Hình học giao lộ chưa thay thế kiểm chứng làn đường/luật rẽ tại chỗ. Thiết bị GPS/LCD thật cần kiểm tra kết nối và vận hành riêng.

## Cấu hình bản cài đặt

Chạy theo [README](../README.md): web `5184`, API `8011`, PostgreSQL `5443`, MQTT `1894`. PostgreSQL/Mosquitto chạy trong Docker; API và frontend chạy trên Windows. Cổng database/broker mặc định chỉ mở trên loopback máy chủ.

Tệp `.env` và mật khẩu được tạo khi cài đặt, không nằm trong repo. Dừng bằng `TAT_PROJECT.bat` giữ dữ liệu. Giao thức chi tiết xem [giao tiếp hệ thống](GIAO_TIEP_HE_THONG.md); phạm vi đã kiểm xem [PORTABLE_VERIFICATION.json](../PORTABLE_VERIFICATION.json).
