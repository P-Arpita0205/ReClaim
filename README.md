# ReClaim — AI-Based Campus Lost & Found System

> **"Lost it? ReClaim it."**

ReClaim is a campus Lost & Found web application built for college students using **Python, Flask, Firebase Cloud Firestore, Cloudinary, Bootstrap 5**, and **sentence-transformers (CLIP + MiniLM)**. It runs locally on a regular laptop without a GPU.

---

## Tech Stack
- **Backend:** Python 3, Flask 3, Flask-Login, Flask-WTF (CSRF)
- **Database:** **Firebase Cloud Firestore** (`firebase-admin`) — collections: `users`, `categories`, `items`, `matches`, `claims`, `messages`, `notifications` *(automatically falls back to `instance/local_firestore.json` until you add your Firebase JSON key)*
- **Image Storage:** **Cloudinary** (`cloudinary`) — Pillow-validated JPEG uploads with EXIF/GPS stripped; served via permission-checked `/image/<item_id>` so sensitive ID/bank card photos are never exposed publicly
- **AI Matching:** CPU-only `all-MiniLM-L6-v2` (English text) + `clip-ViT-B-32` (photos + cross-modal text↔photo)

---

## Setup Steps

### 1. Create virtual environment & install dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

### 2. Connect Firebase Cloud Firestore
1. Go to [Firebase Console](https://console.firebase.google.com/) and create (or open) a project.
2. In the left sidebar, open **Build → Firestore Database** → click **Create database** (start in Production mode).
3. Go to **Project Settings (gear icon) → Service accounts → Generate new private key**.
4. Save the downloaded JSON file inside the `ReClaim/` folder as **`firebase-service-account.json`** *(it is already listed in `.gitignore` so it will never be committed)*.

### 3. Connect Cloudinary (Image Storage)
1. Sign in to [Cloudinary](https://cloudinary.com/) and open your **Dashboard**.
2. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Fill in these 4 lines in `.env`:
   ```env
   FIREBASE_CREDENTIALS=firebase-service-account.json
   CLOUDINARY_CLOUD_NAME=your_cloud_name
   CLOUDINARY_API_KEY=your_api_key
   CLOUDINARY_API_SECRET=your_api_secret
   ```

### 4. Seed Faculty Admins & Default Accounts
Once your Firebase JSON key and `.env` are in place, run:
```powershell
.\.venv\Scripts\python.exe seed_admin.py --default-accounts
```
This creates:
- **4 Faculty Admins** (`Admin@123`):
  - Praveen (`AI-DS`, Cabin 201) — `praveen@college.edu.in`
  - Piyush (`AI-ML`, Cabin 204) — `piyush@college.edu.in`
  - Rohan (`ISE`, Cabin 108) — `rohan@college.edu.in`
  - Abhi (`CSE`, Cabin 302) — `abhi@college.edu.in`
- **Office Admin** (`Admin@123`): `admin@college.edu.in`
- **4 Student Logins** (`Student@123`): `ananya@college.edu.in`, `rahul@college.edu.in`, `priya@college.edu.in`, `karthik@college.edu.in`

*(Optional: run `.\.venv\Scripts\python.exe seed_sample_data.py` if you also want sample lost/found items uploaded to Cloudinary and matched by AI.)*

### 5. Run the App
```powershell
.\.venv\Scripts\python.exe app.py
```
Open **http://127.0.0.1:5000** in your browser.

---

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v -k "not real_ai_models"
```
Run with real MiniLM + CLIP models too:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
