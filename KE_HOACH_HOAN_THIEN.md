# Lộ trình phát triển kỹ thuật

Phạm vi: hỗ trợ cảnh báo ngập và lựa chọn tuyến ở Hà Nội. Dữ liệu FloodNet NYC là nguồn nghiên cứu ngoài; không coi đó là dữ liệu ngập Hà Nội. Giữ 10 phút chính, 15 phút so sánh, 30 phút nghiên cứu. Nguồn kế thừa được ghi tại `PROVENANCE.md`.

## Trạng thái nghiệm thu bản chia sẻ

T01: setup lặp lại đã đạt ngày 29/11; ngày 30/11 kiểm thêm một clone mới trên cùng máy Windows, đạt 179 test backend + 12 test logic và 24 test component frontend; 1 test gửi MQTT chủ động chưa bật; build 115 modules, model và tuyến Budget120 hoạt động. Thông tin chi tiết nằm trong `PORTABLE_VERIFICATION.json`. T03 đã bổ sung hướng dẫn và xử lý lỗi thường gặp; kiểm trên máy thứ hai chưa thực hiện. Các task khác dưới đây là việc tiếp theo, không tự coi là đã làm xong.

## Cập nhật 30/11/2026

T02 đã bổ sung 24 test React component/hook và sửa các lỗi tái hiện được; hướng dẫn chạy bằng `npm run check` có trong frontend/TESTING.md. Bản clone mới đạt 36 test frontend, backend/DB và kiểm runtime. T02 vẫn còn kiểm thử browser/mobile và CRUD end-to-end; không coi jsdom là đã kiểm GPS thật hoặc layout.

## Hiện trạng và quyết định

| Hạng mục | Đã có | Quyết định |
|---|---|---|
| Web/IoT | MQTT, PostgreSQL, API, bản đồ, biểu đồ, CRUD, dữ liệu mô phỏng/replay | Giữ; ưu tiên kiểm hồi quy và hướng dẫn chạy |
| AI | Baseline, RF, hai mục tiêu XGBoost, luật lai, các chân trời, thử raw | Giữ số liệu cả tốt và xấu; không thêm mô hình chỉ để đủ số lượng |
| Xếp hạng tuyến | fastest, min_exposure, Budget120; cùng tập ứng viên, lọc đỏ | Đây là trọng tâm đóng góp; cần tập ca mới để củng cố bằng chứng |
| Biển cảnh báo | 5 giao lộ lớn, hướng tiếp cận, nhiều điểm ngập, demo web | Cần duyệt hình học từng hướng; không nhận đã xác thực làn/luật rẽ ngoài đường |
| GPS/LCD | GPS trình duyệt; phần mềm/contract LCD | Không đồng nghĩa GPS chip hoặc ESP màn hình độc lập đã chạy thật |

AI 17 đặc trưng phát hiện 31/133 đợt, bỏ sót 102. Các bộ 19/24/26 đặc trưng lần lượt phát hiện 25/23/25 đợt: chưa có cải thiện. Precision theo ô thời gian của bản 17 là 12,50%; không trộn recall theo ô với recall theo đợt. Năm cấu hình/phương pháp so sánh không phải năm thuật toán học máy độc lập.

Trên 29 ca tuyến nền ảnh hưởng vùng vàng, Budget120 giảm tiếp xúc trung bình từ 126,33 m xuống 42,66 m, ETA tăng trung bình 23,71 s; min_exposure còn 0,24 m nhưng tăng 93,22 s. Budget120 cân bằng trong tập ứng viên, không tối ưu toàn mạng. Benchmark chính dùng Valhalla; chưa chứng minh đóng góp riêng của các thành phần tùy biến OSRM.

## P0 — Hoàn thiện bản có thể chia sẻ

### T01. Đồng bộ và kiểm tra bản clone

- Đồng bộ parser/cache địa chỉ, xử lý GPS trả chậm và cảnh báo tuyến lỗi thời.
- Giữ các đường dẫn artifact/cổng riêng của bản portable; không chép `.env`, venv, node_modules, DB cá nhân hoặc dữ liệu huấn luyện lớn.
- Clone vào thư mục mới, tạo venv mới, `npm ci`, migrate/seed trên DB kiểm thử riêng; chạy web/API và VERIFY.
- Chạy lại setup để kiểm tính lặp lại; không nhân đôi 17 điểm, không đổi mật khẩu đã tạo.
- Kiểm hash model, ví dụ suy luận, Budget120 và 60 ca/180 lựa chọn đã khóa.
- Đạt khi các kiểm tra thành công và HEAD trên GitHub trùng bản đã xuất; không tuyên bố hỗ trợ OS chưa thử.

### T02. Hồi quy giao diện tự động

- Bổ sung test cấp component/browser cho GPS thành công, từ chối, timeout rồi fallback; callback cũ sau thao tác xóa/đổi chiều/chọn lịch sử.
- Mock vị trí và dịch vụ địa chỉ trong test để không gửi vị trí cá nhân ra ngoài; không ép cấp quyền trên máy người dùng.
- Bao phủ CRUD: 0 cm, tọa độ nhập dấu phẩy theo locale, ngưỡng đỏ phải lớn hơn vàng, hủy sửa, mất mạng, lỗi 422/502.
- Kiểm màn hình 390 px và desktop: không che nút lưu/xóa, không tràn ngang, bàn phím và nhãn đọc được.
- Đạt khi các luồng trên có test lặp lại, không chỉ ảnh chụp một lần. Hiện đã có test logic và lượt thử web, chưa có bộ browser regression đầy đủ này.

### T03. Tài liệu và khả năng cài đặt

- README chỉ một quy trình chuẩn: cài lần đầu → mở → kiểm tra → dừng; ghi rõ bốn điều kiện Git/Python/Node/Docker và phụ thuộc Internet của bản đồ/tìm đường.
- Thêm bảng lỗi thường gặp: sai PATH, Docker chưa mở, cổng bị chiếm, thiếu quyền vị trí, dịch vụ đường/địa chỉ gián đoạn.
- Ghi rõ map chính dùng AI synthetic 15/30, `/forecast` và `/forecast/rain` là hai bundle nghiên cứu riêng.
- Kiểm clone trên máy thứ hai. Đạt khi người khác chạy theo README mà không cần đường dẫn máy tác giả.

## P1 — Đánh giá định tuyến và dự báo

### T04. Chốt protocol định tuyến mới trước khi chạy

- Giữ nguyên kết quả cũ. Xây tập mới theo giao lộ/hướng, khoảng cách O–D, mức độ phủ ngập, một/nhiều vùng, đầu/cuối bị chặn, sai snap và không có tuyến hợp lệ.
- Tách ca phát triển và đánh giá theo nhóm giao lộ/kịch bản; không chọn ngân sách theo kết quả đánh giá.
- Lưu cùng tập ứng viên cho cả ba chính sách, thời điểm gọi, phiên bản engine, giới hạn số ứng viên, tọa độ snap và nguồn bản đồ.
- Báo riêng affected/không affected; loại ca sai có lý do, không loại ca thất bại để nâng tỷ lệ.
- Đạt khi có manifest/protocol khóa, người khác đọc biết mẫu số của từng bảng.

### T05. Đánh giá định tuyến bổ sung

- So exposure vùng vàng, tỷ lệ tránh đỏ trên nhóm thực sự affected, detour, ETA tăng, số lần từ chối, latency baseline/safe/tổng và số ứng viên.
- Báo phân bố/median/P95, không chỉ trung bình; nếu ước lượng bất định thì lấy mẫu lại theo nhóm O–D/kịch bản, không coi các biến thể cùng một tuyến là độc lập.
- Kiểm đường nối sau snap cũng giao vùng cấm hay không; không chọn tuyến trái điều kiện vehicle hoặc không đúng chiều.
- Ngân sách ETA chỉ tính trên tuyến hợp lệ sau lọc đỏ. Báo min_exposure có thể tránh vàng tốt hơn nhưng chậm hơn.
- Đạt khi script tái lập được bảng và các ca lỗi có ví dụ giải thích. Chỉ cập nhật số liệu khi có artifact kiểm chứng tương ứng.

### T06. Ablation OSRM chỉ khi đưa vào đóng góp

- Để đo đóng góp của Tangent Waypoints/Spur Pruning: thử cùng O–D và cấu hình OSRM với từng thành phần bật/tắt; ghi số lần gọi dịch vụ, độ trễ, tuyến hợp lệ và tránh ngập.
- Nếu không có thời gian/dữ liệu: chỉ mô tả như nhánh triển khai, giữ ba chính sách xếp hạng làm so sánh chính.
- Giữ phạm vi xếp hạng tập ứng viên; engine tìm đường toàn mạng là hạng mục phát triển riêng.

### T07. Phân tích nguyên nhân AI bỏ sót

- Phân nhóm sự kiện: chưa có tín hiệu nước tăng, lịch sử thiếu/cũ, tăng đột ngột trong ô 5 phút, đổi trạm/mùa, sai nhãn hoặc không có hàng dự báo đủ điều kiện.
- Vẽ cùng trục thời gian: số đo raw, đầu/cuối ô, đặc trưng khả dụng tại lúc dự báo, score, ngưỡng, thời điểm ngập. Không đưa nhãn tương lai vào input.
- So 17/19/24/26 trên cùng hàng và sự kiện; lưu cả TP/FP/FN/TN theo quy tắc chọn trước.
- Đạt khi có bảng nguyên nhân và số lượng từng nhóm. Không suy ra nguyên nhân chỉ từ một biểu đồ hoặc tương quan.

### T08. Dữ liệu và thí nghiệm AI tiếp theo

- Tìm nguồn mưa có thời gian/độ phủ phù hợp, quyền sử dụng và thời điểm dữ liệu thực sự khả dụng; phân biệt mưa quan trắc với dự báo thời tiết.
- Dành thời kỳ/trạm chưa xem để đánh giá; dữ liệu đã xem vẫn ghi exploratory. Nếu chưa có holdout mới, không tuyên bố kiểm định độc lập.
- Chọn threshold/loss/class weight trên validation theo chi phí bỏ sót và báo giả; sau đó đóng băng. Luật OR có thể tăng cảnh báo nhưng không chắc tăng chất lượng tổng thể.
- Báo event recall, precision, số báo giả/ngày vận hành, lead time và độ phủ; không dùng accuracy do đa số mẫu khô để chứng minh hiệu quả.
- Chỉ cân nhắc mô hình chuỗi khi có đủ dữ liệu và giả thuyết rõ; thêm LSTM không bảo đảm tốt hơn.
- Đạt khi có protocol, dữ liệu được phép dùng, bản baseline và kết quả tái lập. Chưa hứa model mới sẽ thắng.

## P2 — Giao diện và khả năng sử dụng

### T09. Rà soát giao diện theo nhiệm vụ

- Giữ thao tác đã quen; ưu tiên lỗi và khả năng đọc trước khi đổi bố cục lớn.
- Bản đồ chính: nhóm chọn nguồn dữ liệu → điểm đi/đến → kết quả; nhãn nguồn Live/Simulation/Replay rõ nhưng gọn.
- Khi có nhiều tuyến, đặt cạnh nhau khoảng cách, ETA, mức tiếp xúc vùng vàng và lý do xếp hạng; dùng cùng đơn vị và quy tắc làm tròn.
- Phân biệt đang ngập, có nguy cơ, bình thường bằng chữ và biểu tượng cùng màu; tình trạng dữ liệu cũ/mất kết nối là thông tin chất lượng riêng, không tự đổi thành an toàn.
- Hiển thị độ chính xác và thời điểm vị trí nếu lấy được từ trình duyệt; không hiện quá nhiều chữ số như thể chính xác tuyệt đối.
- Trang nghiên cứu: tách dữ liệu tham chiếu quan sát sau này khỏi dự đoán; có ví dụ bỏ sót/báo giả và chú thích mẫu số của chỉ số.
- Đạt khi desktop/mobile đọc và thao tác được, có ảnh trước/sau và lượt kiểm hồi quy; không đổi nội dung khoa học để giao diện trông tốt hơn.

### T10. Hoàn thiện biển theo hướng xe

- Duyệt 5 giao lộ, từng hướng vào, đường phía trước, khoảng cách theo đường thay vì suy từ khoảng cách thẳng nếu chưa có đường đi.
- Quy tắc khi có nhiều điểm: ưu tiên đang ngập, mức nguy hiểm, gần trước; gộp điểm trùng đường/hướng; tránh nội dung thay đổi liên tục.
- Mẫu câu ngắn: “HƯỚNG … — ĐƯỜNG … NGẬP, CÁCH … m. CÂN NHẮC HƯỚNG KHÁC / MỞ WEB”. Không ép rẽ.
- Chứng minh đường song song, nhánh đối diện, cầu vượt/hầm không bị gán nhầm; nếu mô hình chưa đủ thì ghi giới hạn demo.
- Đạt khi có ma trận giao lộ × hướng × tình huống và kết quả mong đợi, không chỉ một màn hình đẹp.

## P2 — Tích hợp phần cứng

### T11. ESP màn hình riêng và GPS

- Chốt module GPS có bắt buộc trên chip hay không. Biển cố định có thể cấu hình tọa độ một lần; GPS trình duyệt không thay phép thử GPS ESP.
- Chọn LCD I2C 1602 cho demo đơn giản; xác nhận điện áp, chân nối và module thật trước lắp. Nội dung dài luân phiên dòng, dùng ASCII nếu bộ ký tự không hỗ trợ tiếng Việt.
- Backend phát payload cho `sign_id`/hướng gồm version, generated_at, expires_at, đường, khoảng cách, trạng thái; ESP riêng nhận qua HTTP polling hoặc MQTT có quyền phù hợp.
- Test mất Wi-Fi, khởi động lại, gói cũ/trùng/đảo thứ tự, backend lỗi, màn hình không cập nhật; không giữ thông tin cũ như thể mới.
- Đạt khi có log/ảnh/video cảm biến → backend → thiết bị màn hình riêng; ghi rõ MQTT QoS/đường truyền thực. Chưa có board thì chỉ nghiệm thu contract/simulator.

### T12. Thu dữ liệu phần cứng mới

- Bảo toàn 439 mẫu cũ; thu vào phiên mới có tên/mốc thời gian và thông tin hiệu chuẩn.
- Ghi mực nước tham chiếu, cấu hình cảm biến, nhịp gửi, seq/boot_id, mất gói và độ trễ từng tầng.
- Tạo chuỗi đủ dài và nhiều đợt lên/xuống cho chân trời nghiên cứu; một chuỗi hơn 30 phút cũng chưa đủ để khẳng định model tổng quát.
- Đạt khi dữ liệu và nhật ký mô tả phép đo khớp; không gọi dữ liệu mô phỏng/replay là thử thực địa.

## Thứ tự triển khai

1. Duy trì T01–T03: khả năng cài đặt, kiểm thử hồi quy và tài liệu vận hành.
2. T04–T06: kiểm chứng định tuyến trên tập ca mới và đo từng thành phần khi cần.
3. T07–T08: phân tích lỗi AI trước khi thêm mô hình hoặc nguồn dữ liệu.
4. T09–T10: khả năng đọc giao diện và cảnh báo theo hướng xe.
5. T11–T12: tích hợp, đo kiểm phần cứng và thu dữ liệu mới.

Mỗi kết quả cần truy được về dữ liệu, cấu hình và phương pháp tính. Giữ cả kết quả chưa cải thiện và các giới hạn chuyển miền NYC → Hà Nội. Đây là công việc còn lại; xem `PORTABLE_VERIFICATION.json` cho phạm vi đã kiểm. Kiểm thử phần mềm không thay thế kiểm định ngoài thực địa.
