# So sánh ba phương pháp xếp hạng

So sánh Budget120 theo chiều dài tiếp xúc, công thức Min-Max của IOT-Nh-m-3 và Budget120 kết hợp độ sâu/khoảng cách. Ba phương pháp nhận cùng tập ứng viên và cùng đặc trưng chưa làm tròn, gồm đoạn nối đầu/cuối và xử lý vùng chồng lấn.

Min-Max được dẫn từ commit `a42aff0417f61e15e26e7f63f7843fc5d5570e4a` của [IOT-Nh-m-3](https://github.com/leducanh200528112005-ai/IOT-Nh-m-3). Bản đối chứng ở đây giữ công thức điểm, dùng chung phần trích xuất đặc trưng và bỏ lượng tử hóa điểm để so sánh quy tắc xếp hạng. Vì vậy nó không phải bản chạy lại nguyên trạng toàn bộ pipeline của repo nguồn. Budget120 cũ cũng dùng cùng phép đo chính xác; kết quả frozen cũ được kiểm tương thích riêng trong routing_review.

## Giao thức

`protocol.json` cố định phương pháp, tham số, mẫu số và giới hạn trước khi chạy. Hai nhóm dữ liệu được báo riêng:

- 60 kịch bản lịch sử trên hình học đường Hà Nội; giữ nhãn development/evaluation cũ và loại baseline sai snap/đầu cuối bị chặn theo quy tắc đã ghi. Dữ liệu đã được xem từ trước, không phải holdout mới. Mask vàng không có độ sâu riêng: gán rõ giả định 15 cm, ngưỡng 10/20 cm.
- 12 tình huống hình học mô phỏng × 3 loại phương tiện. ETA được giữ cùng nhau để cô lập tác động hệ số phương tiện; không phải đo tốc độ ô tô/đi bộ ngoài thực tế. Các biến thể không độc lập thống kê.

Giữ các ca không tìm được tuyến trong mẫu số hợp lệ. Đếm riêng `zero_exposure` và `no_warning_intersection`: tiếp xúc tại một điểm có chiều dài bằng 0 nhưng vẫn giao ranh giới. Không gọi khoảng cách tới polygon là khoảng cách an toàn thực tế.

Tham số 120 giây, 50 m, 30 giây và hệ số phương tiện là cấu hình thử nghiệm chưa hiệu chuẩn. Kiểm độ nhạy chỉ trên nhóm development, không thay mặc định theo kết quả evaluation. Trần 120 giây tính từ tuyến hợp lệ nhanh nhất sau lọc đỏ, không tính từ tuyến khi chưa có ngập.

## Chạy

Sau khi chạy setup, mở PowerShell tại gốc repo. Bộ 60 ca đầu vào đã có trong `routing_review/evidence`; không cần dữ liệu hoặc đường dẫn ngoài repo:

```powershell
backend/.venv/Scripts/python.exe -m research_route_comparison.run --frozen-dir routing_review/evidence --output research_route_comparison/runs/local
backend/.venv/Scripts/python.exe -m pytest -q research_route_comparison
```

Không gọi dịch vụ định tuyến hoặc sửa DB. `run_lock.json` ghi hash code/giao thức/manifest đầu vào. Nếu code thay đổi phải dùng thư mục kết quả mới, không ghi đè thí nghiệm cũ. Kết quả gồm `inputs.json`, `features.json`, `decisions.csv`, `summary.csv`, `sensitivity_development.csv` và `verification.json`.

Thời gian trong bảng là thời gian CPU của bước xếp hạng; không bao gồm dịch vụ đường, DB, trình duyệt hay phần cứng. Chưa có bằng chứng về an toàn thực địa hoặc ưu thế phổ quát của một phương pháp.

## Kết quả được đóng gói

[Bảng tổng hợp](results/v2_20261202/summary.csv), [quyết định từng ca](results/v2_20261202/decisions.csv), [giao thức](protocol.json) và [đầu vào](results/v2_20261202/inputs.json) đi kèm repo. Thư mục `results/v2_20261202` giữ nguyên artifact của lần chạy đã khóa; dùng `runs/` cho lần chạy mới.

Trên 29 ca evaluation ảnh hưởng vùng vàng, Budget120 cũ và kết hợp v2 cùng chọn 22/29 tuyến không giao vàng, tiếp xúc trung bình 42,658 m và ETA tăng 23,707 s. Min-Max chọn 28/29, tiếp xúc 0,239 m, ETA tăng 102,426 s; 8 ca vượt 120 s. Vì thế chưa có cải thiện so với Budget120 cũ trên tập lịch sử này.

Trên 36 biến thể mô phỏng, mỗi phương pháp chọn được 33 tuyến và từ chối 3 ca chặn hết. Tiếp xúc có trọng số trung bình trên các ca chọn được lần lượt là 23,157 / 10,141 / 10,193 (cũ / Min-Max / kết hợp); ETA tăng 23,182 / 60,637 / 27,485 s; số ca vượt 120 s là 0 / 6 / 0. Kết hợp có thể chọn đoạn dài hơn nhưng nông hơn; đây là chỉ số theo trọng số thiết kế, không phải xác suất an toàn thực địa. 96 biến thể tham số trên development không đổi lựa chọn, chưa đủ phân biệt cấu hình tối ưu.

Xem thêm [mô tả thuật toán và giới hạn](../docs/ROUTE_RANKING_V2.md).
