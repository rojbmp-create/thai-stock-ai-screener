# ตั้งค่า Thai Stock AI Screener บนมือถือและ GitHub Actions

คู่มือนี้ตั้งค่าให้ GitHub สแกนหุ้นทั้งตลาดวันจันทร์–ศุกร์ เวลา 09:15 และ 17:20 น. เวลาไทย แล้วเผยแพร่รายงานล่าสุดไป Firebase Hosting โดยอัตโนมัติ สามารถสั่งรันทดสอบจากแอป GitHub บนมือถือได้ด้วย

## 1. เตรียมโปรเจกต์และส่งขึ้น GitHub

1. สร้าง repository ใหม่บน GitHub เลือก **Private** เพื่อเก็บโค้ดและข้อมูลการตั้งค่าให้เป็นส่วนตัว
2. เปิด PowerShell ในโฟลเดอร์ `C:\thai-stock-ai-screener` แล้วตรวจว่า `.gitignore` อยู่ในโฟลเดอร์นี้ก่อนเริ่ม
3. เริ่ม Git และส่งไฟล์ขึ้น repository (แทน `YOUR_GITHUB_REPO_URL` ด้วย URL จากหน้า GitHub):

   ```powershell
   git init
   git add .
   git status
   git commit -m "Set up daily Thai stock screener"
   git branch -M main
   git remote add origin YOUR_GITHUB_REPO_URL
   git push -u origin main
   ```

4. ก่อน `git commit` ตรวจ `git status` ว่า `.env`, `.venv/`, `charts/*.png` และ `output/` ไม่อยู่ในรายการไฟล์ที่จะ commit
5. หากมี repository อยู่แล้ว ให้คัดลอกไฟล์ workflow และ Firebase ที่เพิ่มมานี้เข้า repository นั้น แล้ว commit/push ตามปกติ

## 2. สร้าง Firebase Hosting

1. เข้า [Firebase Console](https://console.firebase.google.com/) สร้าง Firebase project หรือเลือก project ที่มีอยู่
2. เปิดเมนู **Hosting** แล้วเริ่มตั้งค่าเว็บไซต์ Hosting ใน project นั้น
3. จด **Project ID** จาก Project settings หรือ Firebase Console; URL เว็บจะเป็น `https://PROJECT_ID.web.app/`
4. สร้าง service account สำหรับ GitHub Actions ที่มีสิทธิ์ deploy Firebase Hosting แล้วดาวน์โหลด JSON key ตาม [คู่มือ Firebase Hosting GitHub Action](https://github.com/FirebaseExtended/action-hosting-deploy/blob/main/docs/service-account.md)
5. เก็บไฟล์ key ให้ปลอดภัย ห้าม commit ไฟล์ JSON key เข้า repository

## 3. เพิ่ม GitHub Secrets

ใน repository ไปที่ **Settings → Secrets and variables → Actions → New repository secret** แล้วเพิ่ม:

| Secret | ค่า |
|---|---|
| `GEMINI_API_KEY` | Gemini API key |
| `PORTFOLIO_SIZE_THB` | ขนาดพอร์ต เช่น `10000`; ปรับเป็น `20000` เมื่อพอร์ตโตขึ้น |
| `MAX_POSITIONS` | จำนวนสถานะพร้อมกัน เช่น `2` |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token; เว้นว่างได้ถ้าไม่ต้องการแจ้งเตือน |
| `TELEGRAM_CHAT_ID` | Telegram chat ID; เว้นว่างได้ถ้าไม่ต้องการแจ้งเตือน |
| `WEB_REPORT_URL` | ลิงก์เว็บ เช่น `https://YOUR_FIREBASE_PROJECT_ID.web.app/` |
| `FIREBASE_SERVICE_ACCOUNT` | เนื้อหา JSON ทั้งชุดของ service account key |
| `FIREBASE_PROJECT_ID` | Firebase Project ID |

การแจ้งเตือน Telegram จะส่งลิงก์เว็บเมื่อกำหนดทั้ง bot token, chat ID และ `WEB_REPORT_URL` ครบ

## 4. ทดสอบรันจากมือถือ

1. ติดตั้ง/เปิดแอป **GitHub Mobile** และเข้าสู่ระบบบัญชีที่เข้าถึง repository นี้ได้
2. เปิด repository → **Actions** → workflow **Thai Stock AI Daily Scan**
3. แตะ **Run workflow** เพื่อเริ่มสแกนแบบ manual แล้วเปิด run ล่าสุดเพื่อตรวจ log
4. เมื่อขั้น Deploy สำเร็จ ให้เปิด `https://PROJECT_ID.web.app/` ตรวจรายงานและกราฟ 1W/1D

Workflow ตั้งเวลาเป็น UTC ตาม cron ของ GitHub Actions: `02:15 UTC` ตรงกับ `09:15 ICT` และ `10:20 UTC` ตรงกับ `17:20 ICT` วันจันทร์ถึงศุกร์ เวลาเริ่มจริงอาจคลาดเคลื่อนเล็กน้อยตามคิวของ GitHub Actions

## 5. เพิ่มเว็บไว้บนหน้าจอมือถือ

- **Android / Chrome:** เปิด `https://PROJECT_ID.web.app/` → เมนู ⋮ → **Add to Home screen** หรือ **Install app**
- **iPhone / Safari:** เปิดเว็บ → ปุ่ม Share → **Add to Home Screen** → **Add**

ไอคอนจะเปิดรายงานล่าสุดที่ Firebase Hosting เผยแพร่ โดย `index.html` ตั้งค่า `no-cache` เพื่อขอข้อมูลฉบับใหม่ทุกครั้ง

## หมายเหตุด้านเวลาและข้อมูล

กำหนดการใช้วันจันทร์ถึงศุกร์ตามเขตเวลาไทย แต่ไม่ได้เชื่อมปฏิทินวันหยุดตลาดหลักทรัพย์ไทย รายงานจะสร้างเมื่อ workflow ทำงานสำเร็จและข้อมูลจากแหล่งราคาข่าว/API พร้อมใช้งาน
