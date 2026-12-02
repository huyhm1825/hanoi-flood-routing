# Nguồn kế thừa và phạm vi dự án

## Mã nguồn

Dự án phát triển từ [IOT-Nh-m-3](https://github.com/leducanh200528112005-ai/IOT-Nh-m-3), mốc nền `cf18463f5f902080787031b9a7c82a5efbe08673`. Phần nền cảm biến, MQTT, backend và WebGIS là công việc cộng tác của các thành viên dự án gốc. Các mở rộng trong repo này gồm xếp hạng tuyến, tích hợp các nhánh dự báo, cảnh báo giao lộ và kiểm thử khả năng tái lập.

Valhalla/OSRM cung cấp tuyến ứng viên. Lớp xếp hạng của dự án lọc tuyến không phù hợp rồi lựa chọn trong tập ứng viên; không thay thế engine tìm đường toàn mạng. Git lưu lịch sử các thay đổi được ghi nhận; mốc nhập mã không biểu thị quyền tác giả độc quyền đối với mã kế thừa.

Repo không cấp giấy phép mới thay cho quyền của các tác giả mã nguồn gốc. Khi sử dụng lại, cần kiểm tra điều kiện của từng nguồn và thư viện phụ thuộc.

## Dữ liệu và bản đồ

- [OpenStreetMap contributors](https://www.openstreetmap.org/copyright): dữ liệu bản đồ và hình học đường qua dịch vụ định tuyến. Giữ attribution và tuân thủ điều kiện của nguồn bản đồ/dịch vụ sử dụng.
- [FloodNet NYC 2020–2023](https://doi.org/10.5281/zenodo.10211443): dữ liệu ngoài phục vụ nghiên cứu dự báo. Các kết quả này không xác nhận độ chính xác tại Hà Nội. Kiểm tra thỏa thuận của nguồn trước khi tải, sử dụng hoặc phân phối lại dữ liệu/phái sinh.
- `demo/real_hardware_logs.csv`: 439 mẫu telemetry lịch sử của hệ thống, không phải luồng cảm biến đang trực tuyến; chuỗi ngắn này không đủ đánh giá dự báo 10–30 phút.
- `demo/points.json` và feeder: kịch bản mô phỏng, không phải bản đồ ngập thực địa.

Danh sách tài nguyên suy luận được đóng gói và checksum nằm trong [runtime-artifacts.json](runtime-artifacts.json). Phạm vi repo nằm trong [PROJECT_SCOPE.json](PROJECT_SCOPE.json). Kho dữ liệu huấn luyện đầy đủ và lịch sử database riêng không nằm trong bản cài đặt.

## Tham chiếu xếp hạng v2

Trọng số độ sâu, khoảng cách và đối chứng Min-Max tham chiếu upstream IOT-Nh-m-3 tại commit `a42aff0417f61e15e26e7f63f7843fc5d5570e4a`. Repo này kết hợp các thành phần đó với giới hạn thời gian Budget120, phép đo đoạn nối/vùng chồng lấn, xử lý tiếp xúc ranh giới và bộ kiểm chứng chung đầu vào. Đối chứng giữ công thức Min-Max nhưng dùng chung trích xuất đặc trưng; không tuyên bố tái chạy nguyên trạng mọi thành phần của upstream.
