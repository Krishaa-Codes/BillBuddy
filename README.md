# BillBuddy

A student-friendly group expense app built with Flask and PostgreSQL.

## What works right now

### Authentication and profile
- Public homepage with BillBuddy branding
- Registration and login with securely hashed passwords
- Logout
- Protected dashboard/profile/groups/history pages
- Preferred currency saved in the database (default INR)

### Post-login experience
- Dashboard with real, user-specific data (groups, split count, recent splits, open balances)
- Prominent "New split" button
- Groups: create groups, add members by name/registered email, see group splits
- New split sessions:
  - Create a split with name, date, currency, optional group, participants, and notes
  - Attach a receipt photo using camera capture (where supported)
  - Upload receipt screenshots/images
  - Add manual expenses
  - One split session can contain multiple receipts/bills and payment proofs
  - Each receipt can record who paid, and items can be split as:
    - Everyone (equal)
    - Selected people (equal)
    - Custom amounts
  - Per-person paid/share/net summary is calculated from database records
  - Participants can be marked settled/unsettled; split can be marked open/settled
- Payment proof attachments:
  - Screenshots are stored as proof only
  - Payment status is recorded separately (`pending`, `marked_paid`, `not_paid`)
  - Uploaded screenshots are **not verified payment**
- History page lists saved split sessions with date, group, people, receipts, total, and status
- Opening a previous split shows receipts, items, per-person shares, and proofs

### Not implemented yet (clearly marked in the UI)
- OCR text extraction from receipt images is **not implemented**
  - You can attach receipt photos and enter/edit details manually
  - OCR status is stored as `not_run`
- Live exchange-rate conversion is **not implemented**
  - Currency is stored per user and per split; no conversion is done
- Real payment gateway integration is **not implemented**
  - Screenshots are proof attachments only; they are never treated as verified payment

## Setup (Windows PowerShell)

1. Open a terminal in the project folder:
   ```powershell
   cd D:\billbuddy
   ```

2. Create and activate a virtual environment:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```

4. Make sure PostgreSQL is running and create a database (in psql):
   ```sql
   CREATE DATABASE billbuddy;
   ```

5. Set the database connection (and optional secret key) in your shell:
   ```powershell
   $env:DATABASE_URL = "postgresql://postgres:YOUR_PASSWORD@localhost:5432/billbuddy"
   $env:BILLBUDDY_SECRET_KEY = "dev-secret-change-me"
   ```
   (`DATABASE_URL` defaults to `postgresql://postgres:postgres@localhost:5432/billbuddy` if not set.)

6. Run the app:
   ```powershell
   python app.py
   ```

7. Open http://127.0.0.1:5000 in your browser.

The app creates its tables automatically on startup (`init_db()` runs `schema.sql`).

## How to test stage 1: authentication

1. On the homepage, click **Sign Up**.
2. Register with a name, email and a password of at least 8 characters.
   - Try a short password or mismatched passwords first: you should see an error.
   - Successful registration logs you in and opens `/dashboard`.
3. Confirm the dashboard shows your name and `INR` as the preferred currency.
4. Open **Profile**, change the currency to (for example) USD, and save.
   - Reload the page: your choice should still be there.
   - Reload `/dashboard`: it should show USD too.
5. Click **Log out** in the header.
6. Try to open http://127.0.0.1:5000/dashboard directly.
   - You should be sent to `/login` because the dashboard is protected.
7. Log back in with the same email and password.
   - Try a wrong password first: you should see "Invalid email or password."

## How to test stage 2: dashboard with real data

1. Log in. You should land on `/dashboard`.
2. The four summary cards should show:
   - **You are owed** / **You owe** from open split sessions where you are a participant
   - **Groups** count from groups you created or belong to
   - **Splits** count from split sessions you created or participate in
3. If you have no splits yet, the Recent splits panel shows an empty state.
4. Change currency in **Profile**, then start a new split: the split form should default to that currency.

## How to test stage 3: groups

1. From the dashboard or header, open **Groups**.
2. Create a group, e.g. `Friends`.
3. Open the group and add a member:
   - Add by name only (no account needed), or
   - Add by registered email to link their account.
4. The member should appear on the group detail page.
5. Group splits will appear there after you create splits tied to that group.

## How to test stage 4: new split workflow

1. On the dashboard, click the prominent **+ New split** button.
2. Fill in split name, date, currency, optional group, and participants (one per line).
   - Your name is added automatically.
3. Click **Create split & add receipts**.
4. On the split detail page, add receipts/expenses in three ways:
   - **Scan / capture receipt**: choose an image with your device camera (when supported) and set total + payer.
   - **Upload images / screenshots**: choose an image file and set total + payer.
   - **Add manual expense**: enter a label, total, and payer without an image.
5. Notice the message: OCR is not enabled yet; receipt data must be entered manually.
6. For each receipt:
   - Click **+ Add item to this receipt**.
   - Enter item name and amount.
   - Choose split mode:
     - `Everyone` — equal share across all participants
     - `Selected people (equal)` — equal share across checked participants
     - `Custom amounts` — enter a share amount for each person; they must add to the item amount
   - Add several items and receipts to confirm the per-person balances update.
7. Confirm the right-side balance table shows `Paid`, `Share`, and `Gets/Owes` values based on real records.

## How to test stage 5: payment proof and settlement

1. On a split detail page, use **Payment proof** to upload a screenshot.
2. Choose a person (optional), a payment status, and an optional note.
3. Confirm the message that the screenshot is **not verified payment**.
4. Change the status from `Pending` to `Marked paid` or `Not paid` and save it.
5. In the participants panel, click **Mark settled** / **Mark unsettled**.
6. In the split header, mark the split `settled` or `open`.
7. Reload the page: all statuses should persist.

## How to test stage 6: history

1. Create several split sessions.
2. Open **History** from the dashboard or header.
3. Confirm the list shows date, split name, group, people count, receipt count, total, and status.
4. Click **Open** on any row to revisit the full split detail.

## Files changed / added in this build

- `schema.sql`: PostgreSQL source of truth for all tables (users, groups, members, invitations, splits, receipts, items, shares, proofs).
- `db.py`: PostgreSQL connection via `psycopg2`/`DATABASE_URL`, with a small adapter so the app's `?` SQL parameters and `lastrowid` keep working.
- `app.py`: Kept registration/login/logout/profile intact; added dashboard data queries, groups, new split workflow, receipt/item/shares logic, payment proof handling, settlement status updates, user-specific access checks, and history. No fake data or untested OCR/payment claims.
- `templates/base.html`: Added Groups/History links for logged-in users.
- `templates/dashboard.html`: Rebuilt dashboard with prominent New split button and real data panels.
- `templates/new_split.html`: New split creation form and clear notes about OCR/payment proof limitations.
- `templates/split_detail.html`: Full split workspace (receipts, items, shares, balances, proofs, statuses).
- `templates/groups.html`, `templates/group_detail.html`, `templates/history.html`: Added real, user-specific pages.
- `templates/login.html`, `templates/register.html`, `templates/home.html`, `static/css/style.css`: From the previous visual-design stage; kept the lavender/lilac/cream identity and extended CSS for the new pages.

## Database / access notes

- Data is stored in PostgreSQL (connection via `DATABASE_URL`). `init_db()` runs `schema.sql` on startup with `CREATE TABLE IF NOT EXISTS`, so it is safe to run on every start. To migrate existing SQLite data, export/import it manually (no automatic migration is included).
- Uploaded images are stored under `static/uploads/receipts` and `static/uploads/proofs`.
- Access control:
  - Dashboard/history show only splits created by or involving the logged-in user.
  - Split detail pages return 403 if the user is not the creator, participant, or group member.
  - Group detail pages return 403 for non-members/non-creators.
- Image uploads are limited to common image extensions; max request size is 8 MB.
- State changes use POST requests. For a public deployment, CSRF protection should be added before going live.

## Design palette
- Soft cream — overall page background
- Lavender — important sections and highlights
- Deep plum — headings and text
- Butter yellow — buttons and highlights
- Lilac — secondary cards and surfaces
