# Tích hợp dự báo và phát lại

## Mở ứng dụng

Từ gốc repo, cài bằng `CAI_DAT_LAN_DAU.bat`, sau đó chạy `MO_PROJECT.bat`. Web: `http://127.0.0.1:5184`; API: `http://127.0.0.1:8011`. Xem [README](../README.md) để biết điều kiện cài đặt.

| Luồng | Đầu vào và model | Phạm vi |
|---|---|---|
| Bản đồ chính | Lịch sử trạm; GradientBoosting huấn luyện mô phỏng, 7 đặc trưng, +15/+30 phút | Dự báo online thử nghiệm; không dùng chỉ số NYC để chứng minh chất lượng |
| `/forecast` | File `demo/forecast-replay-local.json`; bundle `floodnet_v1/model_bundle_v1` | Phát lại lịch sử validation NYC và đối chiếu suy luận |
| `/forecast/rain` | Bundle `release_20261129/bundle`, mô hình 10/15/30 phút và 4 ví dụ validation | Nghiên cứu cảnh báo ngập mưa; 10 phút chính, 15 phút so sánh, 30 phút khảo sát |

Các đường dẫn bundle nằm dưới `research_revision/output`. Checksum tài nguyên phát hành nằm trong `runtime-artifacts.json`; manifest từng bundle ghi schema, đơn vị và cấu hình. `RESEARCH_ENABLED=true` được setup bật cho các endpoint nghiên cứu. Thiếu bundle/sai hash phải báo lỗi, không thay ngầm bằng model khác.

## Phát lại chuỗi độ sâu

1. Mở `/forecast`, nhập `demo/forecast-replay-local.json`.
2. Chọn ca cảnh báo đúng, báo giả, bỏ sót, dưới ngưỡng hoặc thiếu cửa sổ.
3. Tính lại bằng model: API nhận sáu độ sâu và sáu timestamp lịch sử; không nhận nhãn tương lai.
4. Dùng phát/dừng và thanh thời gian để đối chiếu quan trắc với dự báo. Ca thiếu cửa sổ không được giữ dự báo cũ như kết quả mới.
5. Đóng file và quay lại bản đồ; phát lại không ghi đè trạm hoặc các điểm mô phỏng.

Nhánh độ sâu chọn persistence theo bMAE validation trong các phương pháp so sánh. Classifier XGBoost bổ sung điểm cảnh báo ≥10 cm; luật lai OR kết hợp dự báo vượt ngưỡng và điểm classifier ≥0,2. Điểm này chưa hiệu chuẩn thành xác suất thực tế.

Đầu vào gồm 6 ô 5 phút `(t−30,t]`, 17 đặc trưng; mục tiêu là số đo processed cuối ô `(t+5,t+10]`. Đây không phải cực đại toàn bộ 10 phút hoặc phép đo chính xác tại t+10. Không trộn định nghĩa mục tiêu này với nhánh ngập mưa.

## Diễn giải kết quả

Bộ 17 biến của nghiên cứu ngập mưa phát hiện 31/133 sự kiện; các bộ bổ sung raw/tuổi mẫu/tốc độ chưa cải thiện số sự kiện phát hiện. Số sự kiện, số ô thời gian và độ phủ đầu vào là các mẫu số khác nhau. Không dùng tỷ lệ mẫu khô lớn để diễn giải accuracy thành khả năng cảnh báo ngập.

Budget120 đã được tích hợp vào bản web với cấu hình mặc định 120 giây. Các chỉ số định tuyến được lưu là đánh giá trên tập ứng viên/kịch bản cố định; một lần gọi tuyến mới không tự tái lập đúng các chỉ số đó.

439 mẫu phần cứng là telemetry lịch sử ngắn, không đủ kiểm định dự báo 10–30 phút. Dữ liệu NYC là nguồn nghiên cứu ngoài; khả năng chuyển sang Hà Nội và hiệu năng thiết bị ngoài thực địa chưa được xác nhận.

## Kiểm tra và tái lập

- Sau khi ứng dụng sẵn sàng: `backend\.venv\Scripts\python.exe VERIFY.py` tại gốc repo.
- Kiểm định tuyến đã lưu: `python routing_review/verify_frozen.py`.
- Kiểm nghiên cứu: `backend\.venv\Scripts\python.exe -m pytest -q research/tests`.
- Pipeline đầy đủ cần dữ liệu và artifact trung gian riêng; xem [research/README.md](../research/README.md). Không cần chạy pipeline để dùng các bundle đi kèm.

Phạm vi nghiệm thu clone được lưu trong [PORTABLE_VERIFICATION.json](../PORTABLE_VERIFICATION.json). Kiểm thử phần mềm không thay thế phép đo độ trễ cảm biến–màn hình hoặc thử nghiệm ngoài thực địa.
