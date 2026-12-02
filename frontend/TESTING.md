# Kiểm thử frontend

Môi trường đã kiểm: Node.js 24.x và npm. Trong thư mục `frontend`:

```powershell
npm ci
npm run check
```

`check` chạy 12 test logic, test component/hook bằng Vitest + jsdom, rồi kiểm TypeScript và build production. Có thể chạy riêng `npm run test:unit` hoặc `npm run test:ui`. Các test không cần backend/Docker/chip; chúng không dùng GPS thật hoặc gọi dịch vụ định tuyến/địa chỉ bên ngoài.

## Phạm vi hiện có

| Nhóm | Tình huống |
|---|---|
| GPS | Không hỗ trợ, từ chối quyền, fallback khi timeout, lỗi sau fallback, địa chỉ lỗi nhưng tọa độ còn dùng được |
| Yêu cầu trả muộn | Xóa/chọn thủ công/đổi chiều/lịch sử/unmount hủy hiệu lực GPS cũ; dùng callback mới; địa chỉ cũ không ghi đè điểm mới |
| Tìm địa chỉ | Hiện lỗi upstream, không tìm lại sau chọn, bỏ kết quả đến sai thứ tự, ẩn gợi ý cũ trong debounce, giữ đóng sau Escape/click ngoài |
| Tuyến | Xóa ngăn kết quả cũ khôi phục tuyến/cache; lỗi yêu cầu cũ không ghi đè tuyến mới; chặn tính khi offline; cảnh báo dữ liệu lỗi thời |
| Hiển thị rủi ro | Tiếp xúc dương nhỏ hơn 1 m không hiển thị thành 0; phân biệt chạm ranh giới; giải thích mốc trần thời gian |
| Lịch sử | Bỏ bản ghi hỏng, giữ bản ghi hợp lệ và giá trị 0; thao tác xóa vẫn cập nhật giao diện nếu storage không cho xóa |
| Nghiên cứu | Kiểm hợp đồng replay, dữ liệu thiếu, thứ tự thời gian, ngưỡng và quy tắc làm tròn |

Các test mới đã chạy trên code trước sửa để ghi nhận 4 lỗi, sau đó đạt khi sửa. Log trước/sau được lưu trong hồ sơ phát triển; xem `PORTABLE_VERIFICATION.json` ở gốc repo cho lần kiểm tra bản clone. Không cần thư mục riêng trên máy tác giả để chạy test.

## Khi thêm test

- Test hành vi nhìn thấy hoặc callback/API boundary, không so chuỗi mã nguồn.
- Dùng promise điều khiển được để kiểm kết quả đến sai thứ tự; không sleep ngẫu nhiên.
- Dùng fake timers cho debounce, trả timers/mocks về trạng thái sạch sau test.
- `setup.ts` chặn fetch thật. Mỗi test phải khai báo mock cho API nó dùng.
- Giữ ít nhất một ca thành công bên cạnh ca lỗi để tránh sửa bằng cách vô hiệu hóa tính năng.
- Chạy lại `npm run check` sau đổi hành vi; không sửa số liệu benchmark/model để làm test qua.

## Chưa thay thế được

jsdom kiểm DOM và lifecycle React, không kiểm bố cục/pixel, trình duyệt thật, độ chính xác GPS, mạng thật hoặc LCD. Bộ này chưa phải end-to-end toàn hệ thống. Còn cần browser test trên desktop/mobile, CRUD với API/DB, các tình huống tín hiệu thiết bị và thử trên máy khác. Không cộng số test vào tỷ lệ chính xác AI hoặc tỷ lệ an toàn định tuyến.
