# Kiểm tra nghiên cứu độ sâu v2

Các test đặc trưng, trọng số và phép cộng delta chạy với dữ liệu nhỏ tạo tại chỗ. Test đối chiếu model lịch sử đầy đủ cần các artifact huấn luyện không nằm trong bản cài đặt:

- `research_revision/output/floodnet_v1/windows.npz`;
- `research_revision/output/floodnet_v2/models/selection_lock.json`;
- thư mục model được lock chọn, gồm `model.joblib`, `validation.json`, `validation_predictions.npz`.

Khi có đúng bộ artifact từ pipeline, bật kiểm tra tại gốc repo:

```powershell
$env:RUN_FULL_RESEARCH_ARTIFACT_TESTS='1'
backend/.venv/Scripts/python.exe -m pytest -q research_v2
Remove-Item Env:RUN_FULL_RESEARCH_ARTIFACT_TESTS
```

Khi chưa bật, test này được ghi rõ là skipped, không tính là đạt. Khi đã bật, thiếu hoặc sai artifact vẫn làm test thất bại. Không thay model huấn luyện cũ bằng bundle khác để vượt kiểm tra. Các model phục vụ ứng dụng được kiểm riêng qua `VERIFY.py`, không phụ thuộc kho huấn luyện đầy đủ.
