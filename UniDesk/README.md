# UniDesk – One Portal, Every University Service

**UniDesk** is a centralized university student services, document request, and complaint management portal built with Python Django, SQLite, Bootstrap 5, Lucide Icons, and the Google Gemini API (`google-genai`).

Students submit requests online once, receive a unique tracking number (`UNI-2026-0001`), and monitor real-time internal departmental routing and status timelines without carrying paper applications from office to office.

## Quick Setup

1. **Create & activate a virtual environment with Python 3.12 or newer**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   Copy `.env.example` to `.env`. Leave the Gemini API key blank to use the local FAQ assistant. Add your organizer-provided key and model when ready:
   ```env
   SECRET_KEY=your-secret-key
   DEBUG=True
   GEMINI_API_KEY=
   GEMINI_MODEL=gemini-4-hydrogen
   ```
   *(Never commit `.env` or expose `GEMINI_API_KEY` in frontend code.)*

3. **Run migrations & seed initial university data**
   ```bash
   python manage.py migrate
   python manage.py seed_unidesk
   ```
   Optional: Pass `--demo-apps` (or use the button in Admin Dashboard) to preload 3 sample applications.

4. **Start the server**
   ```bash
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/`.

## Pre-Seeded Demo Accounts (Password: `password123`)

| Role | Email | Notes |
|---|---|---|
| Student | `student@unidesk.edu` | Sample BS CS student (`REG-2026-0101`) |
| University Administrator | `admin@unidesk.edu` | Central assignment, categories, departments, staff, FAQs |
| Examination Department Staff | `exam.staff@unidesk.edu` | Reviews transcripts, degrees, exam cases |
| Registrar Approver | `registrar.approver@unidesk.edu` | Designated approver for forwarded requests |
| Finance Staff | `finance.staff@unidesk.edu` | Handles fee vouchers, payments, scholarships |
| Student Affairs Staff | `affairs.staff@unidesk.edu` | Handles facility & general complaints |

## Running Tests

```bash
python manage.py test
```
