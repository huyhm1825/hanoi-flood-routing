# Xếp hạng tuyến có giới hạn thời gian, độ sâu và khoảng cách

API mặc định dùng `ranking_version=budget_depth_clearance_v2`. Valhalla/OSRM cung cấp tuyến; lớp này chọn trong tập ứng viên đã có, không chứng minh tối ưu toàn mạng.

1. Loại tuyến không hợp lệ hoặc giao vùng đỏ, tính cả đoạn nối từ vị trí chọn tới đường. Ngưỡng đỏ thuộc từng trạm.
2. Lấy thời gian nhỏ nhất trong tập hợp lệ, giữ các tuyến không vượt mốc này quá 120 giây.
3. Ưu tiên tuyến không giao vùng vàng, kể cả ranh giới; tiếp theo là tiếp xúc có trọng số độ sâu thấp hơn.
4. Khi mức tiếp xúc bằng nhau, xét `thời gian tăng + 30 × hệ số phương tiện × exp(-khoảng cách/50)`; sau đó thời gian, chiều dài, mã ứng viên để phân định ổn định.

Giữ toàn bộ độ chính xác khi xếp hạng. Tiếp xúc dương dưới một mét được hiển thị `< 1 m`; chạm ranh giới có thể có chiều dài bằng 0 nhưng không được gọi là không giao. Khoảng cách tới polygon không phải khoảng cách bảo đảm an toàn thực tế.

Trần 120 giây lấy mốc sau lọc đỏ và trước giới hạn số tuyến hiển thị; không so với đường khi chưa có ngập. Các hệ số 120 s / 50 m / 30 s và phương tiện 1,00 / 1,15 / 1,30 chưa được hiệu chuẩn. Hệ số phương tiện nhân đồng đều vào độ sâu không tự đổi thứ tự các tuyến khác mức tiếp xúc; nó có thể đổi tiêu chí phạt khoảng cách khi mức tiếp xúc bằng nhau. Profile tìm đường theo phương tiện vẫn có tác động riêng.

## So sánh và tái lập

[Bộ so sánh](../research_route_comparison/README.md) giữ ba quy tắc: Budget120 cũ, Min-Max và kết hợp. Các quy tắc dùng chung ứng viên, đặc trưng chưa làm tròn, đoạn nối và cách xử lý vùng chồng lấn. Min-Max giữ công thức tham chiếu nhưng không chạy nguyên trạng toàn bộ pipeline upstream.

Dữ liệu gồm 60 ca hình học Hà Nội đã được xem trong phát triển (8 development, 39 evaluation hợp lệ) và 12 tình huống mô phỏng × 3 phương tiện. Ca hợp lệ nhưng không có tuyến không bị loại khỏi mẫu số. Mask vàng lịch sử thiếu độ sâu riêng nên gán giả định 15 cm với ngưỡng 10/20 cm. Các hình học mô phỏng không phải tuyến thực địa đã khảo sát; các biến thể phương tiện không độc lập thống kê.

Trên 29 ca evaluation bị ảnh hưởng vàng, kết hợp và Budget120 cũ chọn giống nhau. Min-Max tránh vàng nhiều hơn nhưng 8 ca đi vòng quá 120 giây. Trong mô phỏng sâu/nông, kết hợp có thể chọn đoạn dài hơn nhưng nông hơn và vẫn giữ trần. Không kết luận một phương pháp thắng tuyệt đối hoặc an toàn thực địa.

96 phép thử độ nhạy trên development không thay đổi lựa chọn: tập hiện tại chưa phân biệt được tham số, không chứng minh cấu hình tối ưu. Thời gian CPU trong kết quả chỉ là thời gian xếp hạng, không phải độ trễ toàn hệ thống.

## Các chính sách khác

- `fastest_admissible_v1`: nhanh nhất trong tập hợp lệ.
- `depth_clearance_unbounded_v2`: thứ tự ưu tiên độ sâu/khoảng cách nhưng không có trần thời gian.
- `exposure_proximity_legacy_v1`: chính sách cũ, giữ lượng tử hoá cũ để tương thích.

`routing_review/verify_frozen.py` tái kiểm bảng lịch sử đóng gói; nó không xác nhận ưu thế của v2. Các artifact model AI giữ nguyên; không gán số liệu AI hoặc tỷ lệ an toàn mới cho thay đổi xếp hạng này.
