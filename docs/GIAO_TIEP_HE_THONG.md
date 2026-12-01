# Giao tiếp giữa các thành phần

## Thiết bị → MQTT → backend

Topic telemetry: `flood/<device_id>/telemetry`. `device_id` phải khớp topic và mã trạm đang hoạt động trong database. Schema thực thi nằm ở `backend/app/schemas.py` và `backend/app/telemetry.py`.

```json
{
  "device_id": "station-01",
  "boot_id": "boot-example-01",
  "seq": 1,
  "measured_at": "2026-12-01T03:00:00Z",
  "water_depth_cm": 12.5,
  "sensor_ok": true
}
```

Thời gian trên chỉ minh họa định dạng; thiết bị phải gửi thời gian đo thực với timezone. Timestamp quá 30 giây trong tương lai bị từ chối. Khi chưa có thời gian, `measured_at` có thể là `null` nhưng không được coi là số đo mới đủ tin cậy. Khi cảm biến lỗi, gửi `sensor_ok: false` và `water_depth_cm: null`; giá trị `0` là phép đo hợp lệ.

`boot_id` phân biệt phiên khởi động, `seq` là số nguyên không âm. Database chống trùng theo `(station_id, boot_id, seq)`. Backend đăng ký nhận MQTT QoS 1; QoS gửi thực tế phụ thuộc thư viện/client thiết bị, không tự suy rằng mọi firmware đều gửi QoS 1. MQTT ACK không bảo đảm database đã ghi bền thành công.

## Backend → WebGIS

| API | Mục đích |
|---|---|
| `GET /api/health` | Kiểm tiến trình |
| `GET /api/ready` | Kiểm tình trạng sẵn sàng của các thành phần |
| `GET /api/flood-zones` | Snapshot trạm, vùng ngập và độ đầy đủ dữ liệu |
| `GET /api/flood-zones/stream` | Luồng SSE cập nhật snapshot |
| `GET /api/flood-zones/{point_id}/history` | Lịch sử số đo cho biểu đồ |
| `GET /api/geocode`, `GET /api/reverse-geocode` | Tìm địa chỉ và tra tên từ tọa độ |
| `POST /api/routes/safe` | Tính/xếp hạng tuyến theo nguồn dữ liệu đã chọn |

OpenAPI tại `http://127.0.0.1:8011/docs` mô tả đầy đủ endpoint, tham số và schema. GeoJSON dùng `[longitude, latitude]`; Leaflet chuyển sang `[latitude, longitude]` tại lớp hiển thị.

`hazard_state` biểu diễn trạng thái ngập; `data_quality` biểu diễn độ mới/tính hợp lệ của phép đo. Khi dữ liệu thiếu/cũ, không tự đổi trạng thái thành bình thường. Giao diện giữ dữ liệu gần nhất kèm thông báo mất cập nhật và đánh dấu tuyến lỗi thời.

API quản lý điểm mô phỏng/trạm phụ thuộc cờ bật chức năng. Các thao tác quản trị có thể yêu cầu `ADMIN_API_KEY` nếu được cấu hình; xem OpenAPI và `backend/app/security.py`. Bản chạy local không tương đương hệ thống tài khoản nhiều người dùng.

## Backend → dịch vụ đường → giao diện

Yêu cầu chứa điểm đi/đến, phương tiện và nguồn dữ liệu. Backend lấy vùng ngập tương ứng, gọi dịch vụ sinh tuyến, kiểm hình học/snap, lọc tuyến không hợp lệ hoặc giao vùng đỏ, rồi xếp hạng. Nếu không có tuyến đáp ứng điều kiện, trả lỗi/trạng thái phù hợp thay vì gán nhãn an toàn cho tuyến chưa kiểm chứng.

Thời gian di chuyển là ước tính của dịch vụ. Budget120 giới hạn mức tăng so với ứng viên hợp lệ nhanh nhất trong chính tập đang xét. API trả hình học, khoảng cách, thời gian và thông tin cảnh báo để frontend trình bày; frontend không tự thực hiện lại thuật toán xếp hạng.

## Dự báo và biển cảnh báo

API nghiên cứu nhận lịch sử hoặc đặc trưng đúng schema của bundle, không nhận nhãn tương lai làm đầu vào. Sai schema/hash hoặc thiếu model phải báo lỗi. Xem [tích hợp dự báo](research-integration.md).

Biển giao lộ nhận thông tin từ trạng thái backend theo vị trí/hướng đã cấu hình. Bản web là mô phỏng hiển thị; firmware/bridge là phần tích hợp thiết bị riêng. Cần kiểm tra tuổi thông tin, mất kết nối và việc luân phiên nội dung trên LCD trước khi xác nhận thiết bị hoạt động đầy đủ.
