# PostgreSQL và Mosquitto

Hạ tầng gồm PostgreSQL 17 và Eclipse Mosquitto 2.0.22, chạy bằng Docker Compose. Dùng [quy trình cài đặt ở gốc repo](../README.md); `SETUP.ps1` gọi các bước hạ tầng, backend và frontend theo thứ tự.

## Kết nối mặc định

| Dịch vụ | Host trên máy Windows | Cổng host | Cổng trong container |
|---|---|---:|---:|
| PostgreSQL | `127.0.0.1` | 5443 | 5432 |
| MQTT | `127.0.0.1` | 1894 | 1883 |

Tên Compose mặc định là `hanoi-flood-routing`. Các cổng hiện chỉ bind loopback: ESP32 qua Wi-Fi không kết nối được vào cấu hình này nếu chưa thiết lập riêng bind mạng, firewall và thông tin broker. Thiết bị từ xa dùng địa chỉ máy chủ trên mạng, không dùng `localhost` của chính thiết bị. Bridge chạy trên cùng máy có thể dùng loopback.

## Tài khoản

`setup.ps1` tạo `.env` và file hash MQTT `mosquitto/config/passwords`; không đưa các file này lên Git. Backend dùng tài khoản MQTT `backend`, thiết bị/bộ phát dùng `station`; mật khẩu nằm trong cấu hình cục bộ. Database/user được xác định trong `infra/.env`.

ACL cho phép tài khoản thiết bị gửi vào topic trạm; tài khoản dùng chung hiện chưa cô lập quyền theo từng trạm. QoS gửi phụ thuộc client/firmware; backend subscribe QoS 1. Bản cấu hình hiện chưa cung cấp TLS cho MQTT.

## Dữ liệu và vận hành

- `postgres_data` lưu lịch sử database; `mosquitto_data` lưu trạng thái broker cần thiết. Dữ liệu broker không thay thế lịch sử đo trong PostgreSQL.
- `TAT_PROJECT.bat` ở gốc repo dừng ứng dụng và dịch vụ, giữ volume.
- Đổi mật khẩu trong `.env` không tự cập nhật mật khẩu database đã khởi tạo hoặc file hash MQTT. Cần đồng bộ đúng cấu hình trước khi kết nối lại.
- Không xóa volume nếu còn dữ liệu cần giữ. Volume không thay thế bản sao lưu.
- Biến `COMPOSE_PROJECT_NAME` cho phép tách bộ volume kiểm thử; các cổng vẫn giữ nguyên nên không chạy hai bộ trên cùng cổng.

Để xem trạng thái và log, mở PowerShell tại `infra`:

```powershell
docker compose ps
docker compose logs --tail=100 postgres mosquitto
```

Đặt cùng `COMPOSE_PROJECT_NAME` đã dùng lúc setup nếu kiểm một bộ dữ liệu riêng. Các thiết lập trên dành cho môi trường thử nghiệm local; cấu hình kết nối thiết bị hoặc triển khai nhiều người dùng cần được kiểm tra riêng.
