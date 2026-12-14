THAI STOCK AI SCREENER — DUAL-ENGINE UPGRADE
============================================

ไฟล์ในชุดนี้เป็นไฟล์ที่ต้องเพิ่ม/แทนที่ในโปรเจกต์เดิม C:\thai-stock-ai-screener

ไฟล์ที่อยู่ในชุดอัปเกรด
- daily_trend_radar.py  (ไฟล์ใหม่: Top-Down Daily Trend Radar)
- app.py                (ปรับลำดับการทำงานเป็น Dual-Engine)
- screener.py           (126 sessions, EMA10/20/50/200, OBV, CMF20, Float Absorption)
- news_fetcher.py       (ข่าวบริษัท + ข่าวอุตสาหกรรม 7 วัน)
- analyzer.py           (Gemini Structured Output ที่แก้ Schema entry_price แล้ว, Confluence, ATR trade plan)
- notifier.py           (Dashboard HTML: Hot Trends + Top 10 AI cards)

วิธีติดตั้ง
1. สำรองโฟลเดอร์ C:\thai-stock-ai-screener ก่อนทุกครั้ง
2. แตกไฟล์ ZIP นี้ลงใน C:\thai-stock-ai-screener และอนุญาตให้แทนที่ไฟล์ Python 5 ไฟล์เดิม
   (เพิ่ม daily_trend_radar.py ใหม่)
3. ห้ามลบหรือแทนที่ .venv, .env, data, charts, stock_list.py, backtester.py,
   launch_scanner.bat หรือ Desktop Shortcut เดิม
4. ตรวจสอบว่า .env เดิมมี GEMINI_API_KEY ที่ใช้งานได้
5. ดับเบิลคลิก verify_and_run.bat หรือเปิด CMD แล้วรัน:

   cd /d C:\thai-stock-ai-screener
   .venv\Scripts\python.exe -m py_compile app.py screener.py analyzer.py news_fetcher.py notifier.py daily_trend_radar.py
   .venv\Scripts\python.exe app.py --no-browser

6. เมื่อทำงานสำเร็จ รายงานจะอยู่ที่ output\daily_report.html
   เปิดด้วยเบราว์เซอร์ได้เอง หรือใช้ Desktop Shortcut เดิมเพื่อรันรอบถัดไป

หมายเหตุการแก้ไขรุ่นนี้ (V2)
- แก้ Pydantic Schema ของ entry_price: เอา Field(gt=0) ออกจาก JSON Schema
  ที่ส่งให้ Google GenAI เพราะตัวแปลง Schema ปฏิเสธ exclusiveMinimum
  แต่ยังตรวจสอบ entry_price > 0 ด้วย Pydantic validator หลังรับคำตอบ
- หากพบ HTTP 401 / Invalid Crumb จาก Yahoo Finance จะเป็นปัญหาการดึงข้อมูล
  จาก Yahoo แยกต่างหาก ไม่ใช่ Gemini API Key; อาจทำให้ข้อมูลข่าวหรือ Float บางส่วน
  ไม่ครบ ควรทดลองรันใหม่และตรวจว่ารุ่น yfinance ใน .venv เป็นรุ่นปัจจุบัน

หมายเหตุสำคัญ
- ชุดอัปเกรดนี้ไม่บรรจุ .venv และ .env เพื่อไม่เขียนทับ Environment และ API Key เดิม
- ไม่แก้ไข stock_list.py, backtester.py, launch_scanner.bat หรือ Desktop Shortcut
- Gemini จะวิเคราะห์หุ้นไม่เกิน 15 ตัวต่อรอบ และพัก 7 วินาทีระหว่างคำขอ
- Screener ใช้ Yahoo Finance สำหรับ OHLCV และ floatShares; หากไม่มี floatShares
  จะประมาณจาก sharesOutstanding x 35% และระบุแหล่งที่มาบนผลวิเคราะห์
- การสแกนทั้ง SET/mai อาจใช้เวลามาก เพราะต้องดาวน์โหลดข้อมูลย้อนหลังและตรวจสอบ Float
  ของแต่ละหลักทรัพย์ก่อนประเมิน Silent Accumulation
- ราคา Entry/SL/TP และกำไรคาดการณ์เป็นการคำนวณเชิงระบบ ไม่ใช่การรับประกันผลตอบแทน


การปรับปรุง V3: เปลี่ยนโมเดล Gemini เริ่มต้นเป็น gemini-3.5-flash-lite ทั้ง Daily Trend Radar และ Stock Analyzer เนื่องจาก API ตอบกลับว่า gemini-2.5-flash ไม่พร้อมใช้งานสำหรับโปรเจกต์ใหม่แล้ว สามารถกำหนดโมเดลอื่นที่บัญชีมีสิทธิ์ใช้งานได้ผ่านตัวแปร GEMINI_MODEL ในไฟล์ .env (ไม่ต้องใส่เครื่องหมายอัญประกาศ)
