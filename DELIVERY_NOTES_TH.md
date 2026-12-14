# บันทึกการส่งมอบ Smart Stock Decision Engine V5

- ชุดนี้เป็น Source Project สำหรับคัดลอกทับ/รวมเข้ากับ `C:\thai-stock-ai-screener`
- ไม่รวม `.env` และ `.venv` โดยตั้งใจ เพื่อไม่แตะต้อง API Key และ Python Environment เดิม
- `stock_list.py`, `backtester.py`, `launch_scanner.bat`, `create_desktop_icon.py` คงไฟล์เดิมจากชุดที่ผู้ใช้ส่งมา
- ไม่มีไฟล์ Desktop Shortcut `.lnk` อยู่ใน Archive ต้นฉบับ จึงไม่มีการสร้างหรือแทนที่ Shortcut
- ผลรายงานกรณีศึกษา `output/daily_report_v5_case_study.html` ใช้ snapshot เดิมวันที่ 10/12/2026 เท่านั้น ไม่ใช่การสแกนตลาดสด
- การทดสอบ V5: `14 passed`; Python compile ผ่าน
- Backtester เดิมไม่ได้ถูกรันแบบ Live เพราะ runtime นี้ไม่มี yfinance/mplfinance และไม่มีการเชื่อมต่อ Yahoo Finance; โค้ด Backtester เดิมไม่ถูกแก้ไข
