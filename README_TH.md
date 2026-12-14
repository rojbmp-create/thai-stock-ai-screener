# Thai Stock AI Screener — Smart Stock Decision Engine V5

## ภาพรวม
V5 เพิ่มชั้นตัดสินใจเชิงกฎ (deterministic decision layer) เหนือ Dual-Engine เดิม โดยแยก

1. **Stock Quality** — คุณภาพพื้นฐานและข่าว (ถ้าไม่มีงบการเงินจะไม่สร้างคะแนน Fundamental ขึ้นเอง)
2. **Trend Strength** — EMA alignment, ราคาเทียบ EMA, CMF20, OBV slope, Volume และ Breakout
3. **Accumulation Quality** — CMF20, OBV slope 15 วัน, Float Absorption proxy, Money Flow Volume proxy 20 วัน และ Up/Down Volume Ratio 15 วัน
4. **Entry Quality** — ราคาปัจจุบันเทียบ Entry ที่เสนอ, ระยะห่าง EMA10/20, ATR, แนวต้าน, Stop Loss, Take Profit และ Risk/Reward ที่คำนวณจากราคาปัจจุบัน
5. **Smart Decision** — BUY / WAIT / AVOID พร้อมเหตุผลและคำเตือน

AI Confidence แสดงเป็นข้อมูลประกอบเท่านั้น ไม่ใช่เงื่อนไข BUY และไม่มีการส่งคำสั่งซื้อขายจริง

## Weight เริ่มต้น
แก้ไขได้ที่ `decision_config.json` และผลรวม Weight ต้องเท่ากับ 100

| องค์ประกอบ | Weight |
|---|---:|
| Fundamental Quality | 20% |
| News Catalyst | 5% |
| Trend Strength | 25% |
| Accumulation Quality | 15% |
| Entry Quality | 20% |
| Risk/Reward | 10% |
| Data Quality | 5% |

## Threshold เริ่มต้น

- BUY: Trend Strength >= 60, Entry Quality >= 65, Risk/Reward >= 1.5:1, Stock Quality >= 45, Data Quality >= 60 และไม่มี Failed Breakout
- WAIT: แนวโน้ม/Setup ยังน่าสนใจแต่รอราคา, R/R หรือ Breakout follow-through
- AVOID: Downtrend ที่ยืนยันจากราคาใต้ EMA10/20/50/200 พร้อม CMF/OBV ติดลบ, Failed Breakout หรือข้อมูลไม่พอประเมินอย่างน่าเชื่อถือ

ค่าทั้งหมดปรับได้ใน `decision_config.json`

## Breakout Confirmation และ Look-ahead

- แนวต้านใช้ `High.shift(1).rolling(20).max()` จึงไม่รวม High ของแท่งปัจจุบัน
- Breakout ต้องปิดเหนือแนวต้านและผ่าน Volume ratio รวมถึง EMA10 > EMA20, CMF20 > 0 และ OBV slope > 0
- หากยังไม่มีแท่งวันถัดไปที่ปิดแล้ว สถานะเป็น `Breakout Pending Confirmation`
- Follow-through จะถูกประเมินเมื่อมีข้อมูลแท่งวันถัดไปที่ปิดแล้วเท่านั้น
- Backtester เดิมยังคงใช้สัญญาณ ณ วัน t และราคาเปิดวัน t+1 ตามโค้ดเดิม ไม่ใช้ข้อมูลอนาคตเพื่อสร้างสัญญาณ ณ วัน t
- การทดสอบ V5 ยืนยันว่าหากไม่ส่งข้อมูล follow-through สถานะต้องยัง Pending
- Backtester เดิมยังไม่ได้เปลี่ยนเป็นกลยุทธ์ V5 ที่ใช้ follow-through เพื่อไม่เปลี่ยนผลลัพธ์ของกลยุทธ์เดิม; หากต้องการผล Backtest ของ V5 โดยตรง ต้องเพิ่มโหมด backtest แยกที่เข้าเทรดหลังแท่งยืนยันปิดแล้ว (โดยทั่วไปคือเปิดวัน t+2)

## Data Quality / ข้อควรระวัง

- หากไม่มี `floatShares` จากแหล่งข้อมูล จะแสดง Float Absorption เป็น `N/A` ไม่แทนด้วย 0% และไม่ใช้ sharesOutstanding x 35% อีกต่อไป
- Float Absorption ที่มีอยู่คำนวณจาก Money Flow Volume proxy หารด้วย Float Shares จึงเป็น **ตัวชี้วัดเชิงประมาณ** ไม่ใช่ข้อมูลการซื้อขายสุทธิจริงของผู้ลงทุนรายใด
- `Net_Accumulated_Shares_20d` เป็นชื่อฟิลด์เดิมเพื่อความเข้ากันได้กับ Backtester แต่ค่าจริงเป็น Money Flow Volume proxy; V5 จึงแสดงชื่อ proxy และห้ามตีความเป็นหลักฐานการสะสมของนักลงทุนรายใหญ่
- หากข้อมูล Fundamental ไม่ได้ถูกส่งเข้าระบบ Fundamental Quality จะเป็น `N/A`; Stock Quality จะถูกลดตาม coverage แทนการเติมค่าคาดเดา
- Expected Net Profit เป็นสถานการณ์จำลองเมื่อราคาไปถึง Take Profit หักค่าธรรมเนียม Round-trip ที่กำหนดไว้ ไม่ใช่ผลตอบแทนที่รับประกัน
- แหล่ง OHLCV / Float / ข่าวยังอิง Yahoo Finance และ Google News RSS ตามระบบเดิม อาจขาดช่วงหรือเปลี่ยนแปลงได้

## ไฟล์หลัก

- `decision_engine.py` — Breakout, Accumulation, Entry, BUY/WAIT/AVOID และ Ranking
- `decision_config.json` — Weight และ Threshold
- `screener.py` — เพิ่ม Resistance 20 วัน, Volume Ratio, breakout context และแก้ Float missing
- `analyzer.py` — ผสานผล V5 หลัง Gemini; Confidence ไม่ได้กำหนด BUY
- `app.py` — Pre-rank candidates ด้วย V5
- `notifier.py` — Dashboard แยก BUY / WAIT / AVOID พร้อมเหตุผลและ Data Warnings
- `tests/test_decision_engine.py` — Synthetic / Unit Tests
- `backtester.py` — คง logic เดิมไว้

## วิธีติดตั้งบน Windows

สำรองโฟลเดอร์เดิมก่อน จากนั้นคัดลอกไฟล์ที่ส่งมาทับเฉพาะไฟล์ Source/Config/Tests ที่ระบุ ห้ามนำ `.env`, `.venv`, `stock_list.py`, Desktop Shortcut หรือ `launch_scanner.bat` จากชุดอื่นมาทับ

```bat
cd /d C:\thai-stock-ai-screener
.venv\Scripts\python.exe -m py_compile app.py screener.py analyzer.py daily_trend_radar.py news_fetcher.py notifier.py backtester.py decision_engine.py
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q tests
.venv\Scripts\python.exe app.py --no-browser
```

Backtest เดิม:

```bat
.venv\Scripts\python.exe app.py --backtest
```

## ขอบเขตการทดสอบ

Synthetic tests ทดสอบ RBF-like overextended breakout (WAIT), strong pullback (BUY), failed breakout (WAIT/AVOID), downtrend (AVOID), missing float (N/A + coverage warning), follow-through และการคำนวณ R/R จากราคาปัจจุบัน

การทดสอบด้วย Synthetic Data ไม่ใช่ผล Backtest ของตลาดจริง การรัน Daily Pipeline ต้องใช้ Internet, Yahoo Finance และ Gemini API ที่ตั้งค่าไว้ใน `.env` บนเครื่องผู้ใช้
