# Hanoi Flood Routing

**Hanoi Flood Routing** là hệ thống thử nghiệm hỗ trợ quan trắc ngập, cảnh báo sớm và lựa chọn tuyến đường tại Hà Nội. Hệ thống kết hợp dữ liệu IoT, mô hình học máy và bản đồ WebGIS; so sánh các tuyến theo thời gian di chuyển và mức tiếp xúc vùng ngập.

Dự án phát triển từ [IOT-Nh-m-3](https://github.com/leducanh200528112005-ai/IOT-Nh-m-3), với các mở rộng về xếp hạng tuyến, tích hợp dự báo và kiểm thử. Xem [nguồn kế thừa và phạm vi đóng góp](PROVENANCE.md).

## Phần định tuyến

Valhalla/OSRM sinh tuyến ứng viên. Backend loại tuyến không hợp lệ hoặc giao vùng đỏ rồi xếp hạng. Mặc định `budget_depth_clearance_v2` giữ ETA tăng tối đa 120 giây **so với ứng viên hợp lệ nhanh nhất sau lọc đỏ**, ưu tiên không chạm vùng vàng, tiếp xúc có trọng số độ sâu thấp hơn, rồi thời gian có phạt khoảng cách gần vùng cảnh báo. Xếp hạng dùng số thô, chỉ làm tròn khi hiển thị. Đây là lựa chọn trong tập ứng viên, không thay thế engine tìm đường toàn mạng.

Bộ so sánh chung đầu vào gồm Budget120 cũ, công thức Min-Max tham chiếu upstream và bản kết hợp v2. Trên 29 ca lịch sử có tuyến gốc ảnh hưởng vùng vàng:

| Phương pháp | Tiếp xúc trung bình (m) | ETA tăng trung bình (s) | Không giao vàng | Vượt 120 s |
|---|---:|---:|---:|---:|
| Budget120 cũ |42.658|23.707|22/29|0|
| Min-Max |0.239|102.426|28/29|8|
| Kết hợp v2 |42.658|23.707|22/29|0|

V2 chưa cải thiện lựa chọn so với bản cũ trên tập lịch sử này; các tình huống mô phỏng độ sâu khác nhau kiểm tra thêm hành vi chọn tuyến. Các tham số chưa hiệu chuẩn thực địa. Xem [thuật toán và giới hạn](docs/ROUTE_RANKING_V2.md) và [bộ so sánh có thể chạy lại](research_route_comparison/README.md). Bảng frozen cũ thuộc các chính sách trước v2, không tự trở thành kết quả của v2.

## Kiểm chứng nhanh không cần server

```sh
python routing_review/verify_frozen.py
```

Python 3.10+; không thư viện ngoài. Kiểm 60 ca đã lưu × 3 chính sách = 180 lựa chọn. Đây là tái kiểm kết quả đã khóa, không phải 180 thử nghiệm thực địa mới. Hình học đường lấy từ OSM qua dịch vụ định tuyến; ghi công [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

## Clone và chạy trên Windows

Máy cần cài **Git, Python 3.14 x64 (có Python Launcher `py`), Node.js 24.x/npm và Docker Desktop chạy Linux containers**. Mở Docker Desktop trước. Các thư viện được khóa theo môi trường đã dùng để xuất model; không phải tải hàng triệu dòng FloodNet hoặc huấn luyện lại.

```powershell
git clone https://github.com/huyhm1825/hanoi-flood-routing.git
cd hanoi-flood-routing
.\CAI_DAT_LAN_DAU.bat
.\MO_PROJECT.bat
```

Lần đầu tải thư viện cần Internet và có thể mất vài phút. Sau đó mở **http://127.0.0.1:5184**. Những lần sau chỉ cần Docker Desktop và `MO_PROJECT.bat`. Dừng bằng `TAT_PROJECT.bat`; không xóa dữ liệu. Nếu máy báo thiếu `docker/node/npm/py`, cài chương trình tương ứng, thêm vào PATH và mở lại terminal. Hỗ trợ chạy qua các script này trên Windows; chưa kiểm chứng cài đặt macOS/Linux.

| Thành phần | Đã có sau setup |
|---|---|
| Bản đồ và tìm đường | 17 điểm mô phỏng ban đầu; Budget120 kết hợp v2; Valhalla công khai, không cần khóa ORS |
| Quan trắc mô phỏng | Feeder MQTT tạo dữ liệu theo thời gian, lưu PostgreSQL; có nhãn mô phỏng |
| AI online | Các joblib mô phỏng đi kèm; không cần train lại |
| AI ngập mưa `/forecast/rain` | Bundle 10/15/30 phút và 4 ví dụ validation, chạy ngay |
| Nghiên cứu độ sâu `/forecast` | Bundle đi kèm; chọn `demo/forecast-replay-local.json` trong trang |
| Biển giao lộ `/signs` | Danh mục giao lộ và hình học nằm trong mã nguồn |
| Log phần cứng | `demo/real_hardware_logs.csv`, 439 mẫu lịch sử; không phải số đo trực tiếp hiện tại |
| Kiểm chứng routing | `python routing_review/verify_frozen.py` không cần server |

Mở trang demo: http://127.0.0.1:5184/?from=20.957,105.748&to=20.98,105.787&v=car&src=demo

Sau khi chạy, kiểm tra bằng `backend\.venv\Scripts\python.exe VERIFY.py`. Script kiểm hash artifact, DB sẵn sàng, các model và một tuyến thực qua dịch vụ. Nếu Internet/Valhalla bị gián đoạn, phép thử tuyến sẽ báo lỗi; các model và dữ liệu cục bộ vẫn có thể dùng.

Setup tự tạo mật khẩu mới trên máy clone, migrate DB và seed không ghi đè các điểm đã sửa. Cổng riêng: web5184/API8011/DB5443/MQTT1894; tên Docker project `hanoi-flood-routing`. Không chạy đồng thời hai clone trên cùng các cổng này.

## Thành phần và dữ liệu

`backend` chứa FastAPI, MQTT, model và xếp hạng; `frontend` chứa WebGIS và trang nghiên cứu; `infra` chứa PostgreSQL/Mosquitto; `research*` chứa pipeline; `research_revision/output` chỉ chứa bundle cần cho suy luận; `demo` chứa dữ liệu khởi tạo/replay. `runtime-artifacts.json` lưu checksum.

Dữ liệu gốc FloodNet: [bản phát hành NYC 2020–2023](https://doi.org/10.5281/zenodo.10211443). Các bundle và ví dụ là artifact dẫn xuất dùng cho nghiên cứu, không phải dữ liệu Hà Nội thực đo. Không đóng gói toàn bộ kho dữ liệu huấn luyện, cache hoặc lịch sử DB cá nhân. Muốn chạy lại nghiên cứu quy mô đầy đủ phải lấy dữ liệu gốc theo giao thức, không chỉ chạy demo.

Phạm vi ứng dụng hướng tới Hà Nội. Mốc 10 phút chính, 15 so sánh, 30 nghiên cứu. Bộ 17 biến phát hiện 31/133 sự kiện; thêm raw/tuổi mẫu/tốc độ chưa giảm bỏ sót. Không gán số liệu FloodNet cho model online huấn luyện mô phỏng. Không dùng ứng dụng như bảo đảm an toàn đi qua ngập. Các thiết bị ESP32/LCD thật còn cần phần cứng, hiệu chuẩn và cấu hình riêng; clone không thay các bước đó.

## Kiểm tra

Lần kiểm tra clone mới ngày **02/12/2026** trên Windows: setup từ đầu thành công; **193 backend** đạt với cả database/MQTT; **134 research** đạt và **2 test artifact lịch sử tùy chọn bị bỏ qua** vì không đóng gói dữ liệu đầy đủ; **12 logic + 26 component frontend** đạt; TypeScript/build 115 modules đạt. Chạy lại bộ ba phương pháp khớp **288/288 quyết định** và mọi trường kết quả ngoài thời gian CPU; đầu vào và lựa chọn kiểm độ nhạy khớp bản khóa. Các model đi kèm, 17 điểm mô phỏng và tuyến v2 hoạt động trên clone. Đã mở web clone để kiểm tuyến ô tô và không thấy lỗi console. Chi tiết ở [PORTABLE_VERIFICATION.json](PORTABLE_VERIFICATION.json) và [điều kiện kiểm artifact nghiên cứu đầy đủ](research_v2/README.md).

Clone mới dùng môi trường Python và Docker riêng trên cùng máy Windows; chưa kiểm máy vật lý thứ hai hoặc phần cứng thật. Không dùng số lượng test để suy ra độ chính xác AI hay an toàn thực địa.

Nguồn mã, dữ liệu và điều kiện sử dụng được ghi tại [PROVENANCE.md](PROVENANCE.md). Kiến trúc và luồng xử lý nằm trong [tài liệu hệ thống](docs/KIEN_TRUC_TONG_QUAN.md).

## Vị trí hiện tại
Bấm nút Vị trí hiện tại để cấp quyền lấy tọa độ trình duyệt; chọn điểm đến để tính tuyến. Tên đường lấy qua Photon bằng tọa độ đó; có thể không tìm được tên. Độ chính xác phụ thuộc thiết bị/mạng, không phải GPS ESP32. Có thể chọn điểm thủ công. Bản địa phương localhost hỗ trợ quyền vị trí; truy cập HTTP qua LAN có thể bị trình duyệt từ chối.

Yêu cầu vị trí cũ sẽ bị bỏ qua khi chọn điểm đi thủ công, đổi chiều, xóa hoặc chọn lịch sử. Dịch vụ tên đường bị lỗi không làm mất tọa độ đã lấy được. Khi dữ liệu ngập thay đổi hoặc không còn hợp lệ, tuyến vẫn hiển thị kèm cảnh báo lỗi thời ngay; hệ thống không tự gọi tìm đường liên tục.

## Hoàn thiện tiếp và xử lý lỗi cài đặt

Xem [lộ trình kỹ thuật và tiêu chí kiểm chứng](KE_HOACH_HOAN_THIEN.md). Đây là danh sách công việc còn lại, không phải các tính năng đều đã hoàn thành. Phạm vi kiểm tra bản cài đặt nằm trong [PORTABLE_VERIFICATION.json](PORTABLE_VERIFICATION.json).

| Hiện tượng | Xử lý |
|---|---|
| Không tìm thấy `py`, `docker` hoặc `npm` | Cài công cụ tương ứng, thêm vào PATH và mở terminal mới; kiểm `py -3.14 --version`, `docker info`, `node --version`, `npm --version` |
| Docker chưa sẵn sàng | Mở Docker Desktop ở chế độ Linux containers, chờ engine chạy rồi mở lại project |
| Cổng bị chiếm | Dừng clone đang chạy bằng `TAT_PROJECT.bat`; không chạy hai bản portable cùng bốn cổng mặc định |
| DB báo sai mật khẩu sau khi xóa/clone lại thư mục | Volume Docker có thể còn dữ liệu/mật khẩu cũ. Khôi phục file `.env` đúng của bản đó; không tự xóa volume có dữ liệu cần giữ |
| Không lấy được vị trí | Kiểm quyền vị trí của trình duyệt/hệ điều hành; dùng localhost; có thể chọn điểm đi thủ công |
| Không tìm được tên đường hoặc tuyến | Kiểm Internet và thông báo dịch vụ; tọa độ và mô hình cục bộ không phụ thuộc việc dịch tên đường thành công |

Khi cần **kiểm thử trên dữ liệu Docker riêng**, có thể đặt `$env:COMPOSE_PROJECT_NAME='hanoi-flood-test'` trong cùng PowerShell trước khi gọi `SETUP.ps1` và `CHAY_PROJECT.ps1`. Cả setup và launcher dùng cùng tên này. Cổng vẫn giữ nguyên, nên phải dừng bản portable khác trước. Dữ liệu giữa hai tên project khác nhau không được tự chuyển qua lại. Người dùng thông thường không cần tùy chọn này.

## Kiểm thử giao diện

Trong thư mục `frontend`, chạy `npm ci` rồi `npm run check` (Node24). Lệnh kiểm tra 12 ca logic, 26 ca component/hook React, TypeScript và build. Không cần chip/Docker/GPS thật cho bộ test frontend. Xem [TESTING.md](frontend/TESTING.md) về phạm vi và giới hạn.

Bản này đã sửa việc lỗi tìm địa chỉ bị ẩn, tự tìm lại sau khi chọn, popup mở lại khi phản hồi đến muộn, thao tác xóa lỗi khi storage bị chặn và lịch sử tuyến hỏng. Các test cũng bảo vệ thao tác GPS/đổi chiều/xóa trước callback cũ. Kiểm thử component không thay thế kiểm tra bố cục mobile hoặc phần cứng thật.
