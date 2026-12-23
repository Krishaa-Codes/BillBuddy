import os
import re
import secrets
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from db import get_db, init_db

# Base folder of the project. Used to build absolute paths.
BASE_DIR = Path(__file__).resolve().parent

# Currency codes shown in the Profile settings.
# The first one (INR) is the default for every new user.
CURRENCIES = {
    "INR": "₹ - Indian Rupee",
    "USD": "$ - US Dollar",
    "EUR": "€ - Euro",
    "GBP": "£ - British Pound",
    "AED": "د.إ - UAE Dirham",
    "AUD": "A$ - Australian Dollar",
    "CAD": "C$ - Canadian Dollar",
    "SGD": "S$ - Singapore Dollar",
    "JPY": "¥ - Japanese Yen",
    "NZD": "NZ$ - New Zealand Dollar",
    "CHF": "CHF - Swiss Franc",
    "CNY": "¥ - Chinese Yuan",
}

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def now_string():
    """Return a simple timestamp string for database records."""
    return datetime.now().isoformat(timespec="seconds")


def today_string():
    return datetime.now().strftime("%Y-%m-%d")


def get_current_user():
    """Look up the logged-in user from the session, or return None."""
    user_id = session.get("user_id")
    if user_id is None:
        return None

    connection = get_db()
    try:
        return connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        connection.close()


def login_required(view_func):
    """Protect a page so only logged-in users can open it."""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if get_current_user() is None:
            flash("Please log in to view that page.", "error")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapper


def validate_registration(name, email, password, confirm_password):
    """Return a list of friendly error messages (empty means valid)."""
    errors = []

    if len(name) < 2 or len(name) > 50:
        errors.append("Name must be between 2 and 50 characters.")
    if not EMAIL_PATTERN.match(email):
        errors.append("Enter a valid email address.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if password != confirm_password:
        errors.append("Passwords do not match.")

    return errors


def parse_amount(value, field_name="Amount"):
    """Parse a money amount from a form field. Returns (amount, error)."""
    raw = (value or "").strip()
    if raw == "":
        return None, f"{field_name} is required."
    try:
        amount = float(raw)
    except ValueError:
        return None, f"{field_name} must be a number."
    if amount < 0:
        return None, f"{field_name} cannot be negative."
    return round(amount, 2), None


def money(value):
    """Format a number for display."""
    return f"{float(value or 0):.2f}"


def save_uploaded_image(file_storage, subfolder):
    """Save an uploaded image and return its relative static path, or (None, error)."""
    if file_storage is None or not file_storage.filename:
        return None, None

    filename = secure_filename(file_storage.filename)
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return None, "Only image files (JPG, PNG, WEBP, GIF) are allowed."

    unique_name = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(4)}{ext}"
    upload_dir = BASE_DIR / "static" / "uploads" / subfolder
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_storage.save(upload_dir / unique_name)
    return f"uploads/{subfolder}/{unique_name}", None


def get_user_groups(connection, user_id):
    """Groups the user created or belongs to."""
    return connection.execute(
        """
        SELECT DISTINCT g.id, g.name, g.created_at,
               (SELECT COUNT(*) FROM group_members gm2 WHERE gm2.group_id = g.id) AS member_count
        FROM groups g
        LEFT JOIN group_members gm ON gm.group_id = g.id
        WHERE g.created_by = ? OR gm.user_id = ?
        ORDER BY g.created_at DESC
        """,
        (user_id, user_id),
    ).fetchall()


def user_is_group_member(connection, group_id, user_id):
    """Return True if the user owns or is a member of the group."""
    group = connection.execute(
        "SELECT id, created_by FROM groups WHERE id = ?", (group_id,)
    ).fetchone()
    if group is None:
        return False
    if group["created_by"] == user_id:
        return True
    member = connection.execute(
        "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
        (group_id, user_id),
    ).fetchone()
    return member is not None


def get_active_invitation(connection, group_id):
    return connection.execute(
        """SELECT * FROM invitations
           WHERE group_id = ? AND is_active = 1
           ORDER BY id DESC LIMIT 1""",
        (group_id,),
    ).fetchone()


def get_or_create_invitation(connection, group_id, user_id):
    invite = get_active_invitation(connection, group_id)
    if invite:
        return invite
    token = secrets.token_urlsafe(8).rstrip("=")
    connection.execute(
        """INSERT INTO invitations (group_id, token, created_by, created_at, is_active)
           VALUES (?, ?, ?, ?, 1)""",
        (group_id, token, user_id, now_string()),
    )
    connection.commit()
    return get_active_invitation(connection, group_id)


def join_group_for_user(connection, group, user):
    """Add a logged-in user to a group (idempotent). Returns (joined, message)."""
    existing = connection.execute(
        "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
        (group["id"], user["id"]),
    ).fetchone()
    if existing:
        return False, f"You are already a member of '{group['name']}'."
    # If they were previously added by name only, link the account.
    by_name = connection.execute(
        """SELECT id FROM group_members
           WHERE group_id = ? AND user_id IS NULL AND lower(display_name) = lower(?)
           ORDER BY id LIMIT 1""",
        (group["id"], user["name"]),
    ).fetchone()
    if by_name:
        connection.execute(
            "UPDATE group_members SET user_id = ? WHERE id = ?",
            (user["id"], by_name["id"]),
        )
    else:
        connection.execute(
            """INSERT INTO group_members (group_id, user_id, display_name, role, joined_at)
               VALUES (?, ?, ?, 'member', ?)""",
            (group["id"], user["id"], user["name"], now_string()),
        )
    connection.commit()
    return True, f"You joined '{group['name']}'."


def get_split_or_404(connection, split_id):
    split = connection.execute("SELECT * FROM splits WHERE id = ?", (split_id,)).fetchone()
    if split is None:
        abort(404)
    return split


def user_can_access_split(connection, split, user_id):
    if split["created_by"] == user_id:
        return True
    participant = connection.execute(
        "SELECT id FROM split_participants WHERE split_id = ? AND user_id = ?",
        (split["id"], user_id),
    ).fetchone()
    if participant:
        return True
    if split["group_id"]:
        member = connection.execute(
            "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
            (split["group_id"], user_id),
        ).fetchone()
        if member:
            return True
        group = connection.execute(
            "SELECT id FROM groups WHERE id = ? AND created_by = ?",
            (split["group_id"], user_id),
        ).fetchone()
        return group is not None
    return False


def get_split_participants(connection, split_id):
    return connection.execute(
        "SELECT * FROM split_participants WHERE split_id = ? ORDER BY id",
        (split_id,),
    ).fetchall()


def compute_split_totals(connection, split_id):
    """Return dicts for per-participant owed/paid totals."""
    participants = get_split_participants(connection, split_id)
    totals = {
        p["id"]: {
            "participant_id": p["id"],
            "name": p["name"],
            "user_id": p["user_id"],
            "is_settled": p["is_settled"],
            "paid": 0.0,
            "owed": 0.0,
        }
        for p in participants
    }

    # What each participant paid (sum of receipts they paid for).
    paid_rows = connection.execute(
        """
        SELECT payer_participant_id AS pid, COALESCE(SUM(total_amount), 0) AS total_paid
        FROM receipts
        WHERE split_id = ? AND payer_participant_id IS NOT NULL
        GROUP BY payer_participant_id
        """,
        (split_id,),
    ).fetchall()
    for row in paid_rows:
        if row["pid"] in totals:
            totals[row["pid"]]["paid"] = float(row["total_paid"])

    # What each participant owes (sum of item shares).
    owed_rows = connection.execute(
        """
        SELECT s.participant_id AS pid, COALESCE(SUM(s.share_amount), 0) AS total_owed
        FROM item_shares s
        JOIN receipt_items ri ON ri.id = s.item_id
        JOIN receipts r ON r.id = ri.receipt_id
        WHERE r.split_id = ?
        GROUP BY s.participant_id
        """,
        (split_id,),
    ).fetchall()
    for row in owed_rows:
        if row["pid"] in totals:
            totals[row["pid"]]["owed"] = float(row["total_owed"])

    for t in totals.values():
        t["paid"] = round(t["paid"], 2)
        t["owed"] = round(t["owed"], 2)
        t["net"] = round(t["paid"] - t["owed"], 2)  # positive = should receive
    return list(totals.values())


def compute_settlements(connection, split_id):
    """Return person-to-person payment obligations based on actual expenses.

    Logic (as requested):
    1. Use each person's individual expense share (stored in item_shares).
    2. Calculate person-to-person obligations from actual expenses:
       for each share, the participant who owes the share pays the receipt payer.
    3. If Person A owes Person B and Person B also owes Person A, offset ONLY
       those two amounts (mutual pair offset).
    4. Display only the remaining net amount between those two people.
    5. Keep other people's obligations separate. Do NOT do global/optimized
       settlement across different people.

    Amounts are handled in integer cents to avoid floating point drift.
    Returns a list of dicts: {"from": debtor_name, "to": payer_name, "amount": float}
    """
    rows = connection.execute(
        """
        SELECT
            r.id AS receipt_id,
            r.payer_participant_id AS payer_id,
            payer.name AS payer_name,
            ish.participant_id AS debtor_id,
            debtor.name AS debtor_name,
            ish.share_amount AS share_amount
        FROM receipts r
        JOIN receipt_items ri ON ri.receipt_id = r.id
        JOIN item_shares ish ON ish.item_id = ri.id
        LEFT JOIN split_participants payer ON payer.id = r.payer_participant_id
        LEFT JOIN split_participants debtor ON debtor.id = ish.participant_id
        WHERE r.split_id = ?
        ORDER BY r.id, ri.id, ish.id
        """,
        (split_id,),
    ).fetchall()

    # Step 1/2: sum same-direction obligations per (debtor, creditor) from actual shares.
    totals_by_pair = {}  # (debtor_id, creditor_id) -> cents
    order = []           # preserve first-seen order of directed pairs
    pair_info = {}       # (debtor_id, creditor_id) -> (debtor_name, creditor_name)
    for row in rows:
        payer_id = row["payer_id"]
        debtor_id = row["debtor_id"]
        # Skip if payer/debtor unknown, or the payer is paying their own share.
        if payer_id is None or debtor_id is None or payer_id == debtor_id:
            continue

        amount_cents = int(round(float(row["share_amount"] or 0) * 100))
        if amount_cents <= 0:
            continue

        key = (debtor_id, payer_id)
        if key not in totals_by_pair:
            totals_by_pair[key] = 0
            order.append(key)
            pair_info[key] = (row["debtor_name"], row["payer_name"])
        totals_by_pair[key] += amount_cents

    # Step 3/4: offset mutual debts ONLY within each unordered pair.
    # Do not merge across different people.
    settlements = []
    seen_pairs = set()
    for key in order:
        debtor_id, creditor_id = key
        pair_key = tuple(sorted((debtor_id, creditor_id)))
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)

        a_to_b = totals_by_pair.get((debtor_id, creditor_id), 0)  # debtor owes creditor
        b_to_a = totals_by_pair.get((creditor_id, debtor_id), 0)  # reverse direction
        net = a_to_b - b_to_a

        if net > 0:
            debtor_name, creditor_name = pair_info.get(
                (debtor_id, creditor_id),
                pair_info.get((creditor_id, debtor_id), ("Unknown", "Unknown"))[::-1],
            )
            settlements.append({
                "from": debtor_name,
                "to": creditor_name,
                "amount": round(net / 100.0, 2),
            })
        elif net < 0:
            # Reverse direction: creditor owes debtor the remaining amount.
            creditor_name, debtor_name = pair_info.get(
                (creditor_id, debtor_id),
                pair_info.get((debtor_id, creditor_id), ("Unknown", "Unknown"))[::-1],
            )
            settlements.append({
                "from": creditor_name,
                "to": debtor_name,
                "amount": round((-net) / 100.0, 2),
            })
        # if net == 0, they cancel out exactly within this pair.

    return settlements


def get_split_total(connection, split_id):
    row = connection.execute(
        "SELECT COALESCE(SUM(total_amount), 0) AS total FROM receipts WHERE split_id = ?",
        (split_id,),
    ).fetchone()
    return float(row["total"] if row else 0)


def build_dashboard_data(connection, user):
    user_id = user["id"]
    groups = get_user_groups(connection, user_id)
    group_count = len(groups)

    recent_splits = connection.execute(
        """
        SELECT s.*, g.name AS group_name,
               (SELECT COUNT(*) FROM receipts r WHERE r.split_id = s.id) AS receipt_count,
               (SELECT COALESCE(SUM(r.total_amount), 0) FROM receipts r WHERE r.split_id = s.id) AS total_amount
        FROM splits s
        LEFT JOIN groups g ON g.id = s.group_id
        WHERE s.created_by = ?
           OR EXISTS (SELECT 1 FROM split_participants sp WHERE sp.split_id = s.id AND sp.user_id = ?)
        ORDER BY s.created_at DESC
        LIMIT 5
        """,
        (user_id, user_id),
    ).fetchall()

    history_count_row = connection.execute(
        """
        SELECT COUNT(*) AS c FROM splits s
        WHERE s.created_by = ?
           OR EXISTS (SELECT 1 FROM split_participants sp WHERE sp.split_id = s.id AND sp.user_id = ?)
        """,
        (user_id, user_id),
    ).fetchone()
    history_count = history_count_row["c"] if history_count_row else 0

    # Net balance for the logged-in user across open splits (based on recorded shares).
    balance_rows = connection.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN r.payer_participant_id = sp.id THEN r.total_amount ELSE 0 END), 0) AS paid,
            COALESCE((SELECT SUM(ish.share_amount)
                      FROM item_shares ish
                      JOIN receipt_items ri ON ri.id = ish.item_id
                      JOIN receipts rr ON rr.id = ri.receipt_id
                      WHERE ish.participant_id = sp.id AND rr.split_id = s.id), 0) AS owed
        FROM splits s
        JOIN split_participants sp ON sp.split_id = s.id AND sp.user_id = ?
        LEFT JOIN receipts r ON r.split_id = s.id
        WHERE s.status = 'open'
        GROUP BY s.id, sp.id
        """,
        (user_id,),
    ).fetchall()
    you_are_owed = 0.0
    you_owe = 0.0
    for row in balance_rows:
        net = float(row["paid"]) - float(row["owed"])
        if net > 0:
            you_are_owed += net
        elif net < 0:
            you_owe += abs(net)

    return {
        "groups": groups,
        "group_count": group_count,
        "recent_splits": recent_splits,
        "history_count": history_count,
        "you_are_owed": round(you_are_owed, 2),
        "you_owe": round(you_owe, 2),
    }
def create_app():
    """Create and configure the Flask application."""
    app = Flask(__name__)

    # Secret key is used by Flask to sign session cookies.
    # For local development we fall back to a simple value.
    # In a real deployment, set BILLBUDDY_SECRET_KEY in the environment.
    app.config["SECRET_KEY"] = os.environ.get("BILLBUDDY_SECRET_KEY", "dev-secret-change-me")

    # Where uploaded pictures will be stored.
    app.config["UPLOAD_FOLDER"] = BASE_DIR / "static" / "uploads"
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB upload limit

    # Make sure the upload folders exist.
    (app.config["UPLOAD_FOLDER"] / "profiles").mkdir(parents=True, exist_ok=True)
    (app.config["UPLOAD_FOLDER"] / "groups").mkdir(parents=True, exist_ok=True)
    (app.config["UPLOAD_FOLDER"] / "receipts").mkdir(parents=True, exist_ok=True)
    (app.config["UPLOAD_FOLDER"] / "proofs").mkdir(parents=True, exist_ok=True)

    # Create database tables (and add missing columns in older databases).
    init_db()

    @app.context_processor
    def inject_common_values():
        # Makes current_user and currencies available in every template.
        return {
            "current_user": get_current_user(),
            "currencies": CURRENCIES,
        }

    @app.template_filter("money")
    def money_filter(value):
        return money(value)

    @app.route("/")
    def home():
        return render_template("home.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        next_url = request.args.get("next", "").strip()

        def safe_next(default_endpoint="dashboard"):
            if next_url.startswith("/") and not next_url.startswith("//"):
                return next_url
            return url_for(default_endpoint)

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")
            next_url = request.form.get("next", "").strip() or next_url

            errors = validate_registration(name, email, password, confirm_password)

            connection = get_db()
            try:
                if not errors:
                    existing = connection.execute(
                        "SELECT id FROM users WHERE email = ?", (email,)
                    ).fetchone()
                    if existing:
                        errors.append("An account with that email already exists.")

                if errors:
                    for error in errors:
                        flash(error, "error")
                    return render_template("register.html", name=name, email=email, next_url=next_url)

                connection.execute(
                    """INSERT INTO users
                       (name, email, password_hash, preferred_currency, created_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        name,
                        email,
                        generate_password_hash(password),
                        "INR",
                        now_string(),
                    ),
                )
                connection.commit()
                new_user = connection.execute(
                    "SELECT id FROM users WHERE email = ?", (email,)
                ).fetchone()
                user_id = new_user["id"]
            finally:
                connection.close()

            session["user_id"] = user_id
            flash("Welcome to BillBuddy, {}!".format(name), "success")
            return redirect(safe_next())

        return render_template("register.html", next_url=next_url)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        next_url = request.args.get("next", "").strip()

        def safe_next(default_endpoint="dashboard"):
            # Only allow local paths to avoid open redirects.
            if next_url.startswith("/") and not next_url.startswith("//"):
                return next_url
            return url_for(default_endpoint)

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            next_url = request.form.get("next", "").strip() or next_url

            connection = get_db()
            try:
                user = connection.execute(
                    "SELECT * FROM users WHERE email = ?", (email,)
                ).fetchone()
            finally:
                connection.close()

            # Same message for wrong email and wrong password.
            # That avoids revealing which emails are registered.
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Invalid email or password.", "error")
                return render_template("login.html", email=email, next_url=next_url)

            session["user_id"] = user["id"]
            flash("Welcome back, {}!".format(user["name"]), "success")
            return redirect(safe_next())

        return render_template("login.html", next_url=next_url)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("home"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        user = get_current_user()
        connection = get_db()
        try:
            data = build_dashboard_data(connection, user)
        finally:
            connection.close()
        return render_template(
            "dashboard.html",
            groups=data["groups"],
            group_count=data["group_count"],
            recent_splits=data["recent_splits"],
            history_count=data["history_count"],
            you_are_owed=data["you_are_owed"],
            you_owe=data["you_owe"],
        )

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        if request.method == "POST":
            currency = request.form.get("preferred_currency", "")

            if currency not in CURRENCIES:
                flash("Please choose a valid currency.", "error")
            else:
                connection = get_db()
                try:
                    connection.execute(
                        "UPDATE users SET preferred_currency = ? WHERE id = ?",
                        (currency, session["user_id"]),
                    )
                    connection.commit()
                finally:
                    connection.close()
                flash("Preferred currency set to {}.".format(currency), "success")

            return redirect(url_for("profile"))

        return render_template("profile.html")
    # -------------------------
    # Groups (real, per-user)
    # -------------------------
    @app.route("/groups", methods=["GET", "POST"])
    @login_required
    def groups():
        user = get_current_user()
        connection = get_db()
        try:
            if request.method == "POST":
                name = request.form.get("name", "").strip()
                if len(name) < 2 or len(name) > 60:
                    flash("Group name must be between 2 and 60 characters.", "error")
                else:
                    cur = connection.execute(
                        "INSERT INTO groups (name, created_by, created_at) VALUES (?, ?, ?)",
                        (name, user["id"], now_string()),
                    )
                    group_id = cur.lastrowid
                    # Creator becomes a member automatically.
                    connection.execute(
                        """INSERT OR IGNORE INTO group_members
                           (group_id, user_id, display_name, role, joined_at)
                           VALUES (?, ?, ?, 'owner', ?)""",
                        (group_id, user["id"], user["name"], now_string()),
                    )
                    connection.commit()
                    flash(f"Group '{name}' created.", "success")
                    return redirect(url_for("groups"))

            all_groups = get_user_groups(connection, user["id"])
        finally:
            connection.close()
        return render_template("groups.html", groups=all_groups)

    @app.route("/groups/<int:group_id>")
    @login_required
    def group_detail(group_id):
        user = get_current_user()
        connection = get_db()
        try:
            group = connection.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
            if group is None:
                abort(404)
            # Access control: creator or member.
            is_member = connection.execute(
                "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
                (group_id, user["id"]),
            ).fetchone()
            if group["created_by"] != user["id"] and not is_member:
                abort(403)

            members = connection.execute(
                "SELECT * FROM group_members WHERE group_id = ? ORDER BY id",
                (group_id,),
            ).fetchall()
            splits = connection.execute(
                """
                SELECT s.*,
                       (SELECT COALESCE(SUM(r.total_amount), 0) FROM receipts r WHERE r.split_id = s.id) AS total_amount
                FROM splits s
                WHERE s.group_id = ?
                ORDER BY s.created_at DESC
                """,
                (group_id,),
            ).fetchall()
            invite = get_or_create_invitation(connection, group_id, user["id"])
            join_url = url_for("join_group", token=invite["token"], _external=True)
        finally:
            connection.close()
        return render_template("group_detail.html", group=group, members=members, splits=splits, invite=invite, join_url=join_url)

    @app.route("/groups/<int:group_id>/members", methods=["POST"])
    @login_required
    def add_group_member(group_id):
        user = get_current_user()
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        connection = get_db()
        try:
            group = connection.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
            if group is None:
                abort(404)
            if group["created_by"] != user["id"]:
                # also allow members to add? keep simple: only owner
                member = connection.execute(
                    "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
                    (group_id, user["id"]),
                ).fetchone()
                if not member:
                    abort(403)

            if len(name) < 2:
                flash("Member name must be at least 2 characters.", "error")
                return redirect(url_for("group_detail", group_id=group_id))

            member_user_id = None
            if email:
                found = connection.execute("SELECT id, name FROM users WHERE email = ?", (email,)).fetchone()
                if found:
                    member_user_id = found["id"]
                    if not name:
                        name = found["name"]
                else:
                    flash("No account found for that email. The member was added by name only. They can also join themselves using the group code after signing up.", "error")

            # avoid duplicate by user_id
            if member_user_id:
                exists = connection.execute(
                    "SELECT id FROM group_members WHERE group_id = ? AND user_id = ?",
                    (group_id, member_user_id),
                ).fetchone()
                if exists:
                    flash("That user is already in this group.", "error")
                    return redirect(url_for("group_detail", group_id=group_id))

            connection.execute(
                """INSERT INTO group_members (group_id, user_id, display_name, role, joined_at)
                   VALUES (?, ?, ?, 'member', ?)""",
                (group_id, member_user_id, name, now_string()),
            )
            connection.commit()
            flash(f"{name} added to the group.", "success")
        finally:
            connection.close()
        return redirect(url_for("group_detail", group_id=group_id))

    @app.route("/groups/join", methods=["GET", "POST"])
    @login_required
    def join_group_page():
        """Let a logged-in user join a group by entering an invite code."""
        code = request.args.get("code", "").strip()
        if request.method == "POST":
            code = request.form.get("code", "").strip()
            # Allow pasting a full invite link.
            if "/invite/" in code:
                code = code.rstrip("/").rsplit("/invite/", 1)[-1].strip()
            if not code:
                flash("Enter a group code to join.", "error")
                return render_template("join_group.html", code=code)

            connection = get_db()
            try:
                invite = connection.execute(
                    """SELECT i.*, g.name AS group_name
                       FROM invitations i
                       JOIN groups g ON g.id = i.group_id
                       WHERE i.token = ? AND i.is_active = 1""",
                    (code,),
                ).fetchone()
                if invite is None:
                    flash("That group code is not valid. Check the code and try again.", "error")
                    return render_template("join_group.html", code=code)

                group = connection.execute("SELECT * FROM groups WHERE id = ?", (invite["group_id"],)).fetchone()
                user = get_current_user()
                joined, message = join_group_for_user(connection, group, user)
                flash(message, "success" if joined else "error")
                return redirect(url_for("group_detail", group_id=group["id"]))
            finally:
                connection.close()

        return render_template("join_group.html", code=code)

    @app.route("/invite/<token>")
    def join_group(token):
        """Invite link: prompt login/register, then join the group."""
        connection = get_db()
        try:
            invite = connection.execute(
                """SELECT i.*, g.name AS group_name
                       FROM invitations i
                       JOIN groups g ON g.id = i.group_id
                       WHERE i.token = ? AND i.is_active = 1""",
                (token,),
            ).fetchone()
            if invite is None:
                flash("This invite link is not valid or has been disabled.", "error")
                return redirect(url_for("home"))

            user = get_current_user()
            if user is None:
                # Send them to login; after login they'll come back here.
                next_url = url_for("join_group", token=token)
                flash(f"Log in or create an account to join '{invite['group_name']}'.", "success")
                return redirect(url_for("login", next=next_url))

            group = connection.execute("SELECT * FROM groups WHERE id = ?", (invite["group_id"],)).fetchone()
            joined, message = join_group_for_user(connection, group, user)
            flash(message, "success" if joined else "error")
            return redirect(url_for("group_detail", group_id=group["id"]))
        finally:
            connection.close()

    @app.route("/groups/<int:group_id>/invite/regenerate", methods=["POST"])
    @login_required
    def regenerate_invite(group_id):
        user = get_current_user()
        connection = get_db()
        try:
            group = connection.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
            if group is None:
                abort(404)
            if group["created_by"] != user["id"] and not user_is_group_member(connection, group_id, user["id"]):
                abort(403)
            # Only owner can regenerate (keeps control simple).
            if group["created_by"] != user["id"]:
                flash("Only the group owner can regenerate the invite code.", "error")
                return redirect(url_for("group_detail", group_id=group_id))
            connection.execute("UPDATE invitations SET is_active = 0 WHERE group_id = ?", (group_id,))
            token = secrets.token_urlsafe(8).rstrip("=")
            connection.execute(
                """INSERT INTO invitations (group_id, token, created_by, created_at, is_active)
                   VALUES (?, ?, ?, ?, 1)""",
                (group_id, token, user["id"], now_string()),
            )
            connection.commit()
            flash("A new group code was created. The old link/code no longer works.", "success")
        finally:
            connection.close()
        return redirect(url_for("group_detail", group_id=group_id))

    @app.route("/groups/<int:group_id>/delete", methods=["POST"])
    @login_required
    def delete_group(group_id):
        user = get_current_user()
        connection = get_db()
        try:
            group = connection.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
            if group is None:
                abort(404)
            if group["created_by"] != user["id"]:
                flash("Only the group owner can delete this group.", "error")
                return redirect(url_for("group_detail", group_id=group_id))

            # Keep splits/history, but detach them from the deleted group.
            connection.execute("UPDATE splits SET group_id = NULL WHERE group_id = ?", (group_id,))
            connection.execute("DELETE FROM invitations WHERE group_id = ?", (group_id,))
            connection.execute("DELETE FROM group_members WHERE group_id = ?", (group_id,))
            connection.execute("DELETE FROM groups WHERE id = ?", (group_id,))
            connection.commit()
            flash(f"Group '{group['name']}' was deleted.", "success")
        finally:
            connection.close()
        return redirect(url_for("groups"))
    # -------------------------
    # New Split workflow
    # -------------------------
    @app.route("/splits/new", methods=["GET", "POST"])
    @login_required
    def new_split():
        user = get_current_user()
        connection = get_db()
        try:
            if request.method == "POST":
                title = request.form.get("title", "").strip()
                participant_names_raw = request.form.get("participants", "").strip()

                # Keep the flow simple: default to today and the user's preferred currency.
                split_date = today_string()
                currency = user["preferred_currency"] if user["preferred_currency"] in CURRENCIES else "INR"

                errors = []
                if not title:
                    # Friendly default so the user doesn't get stuck on naming.
                    title = f"Split on {split_date}"
                if len(title) > 80:
                    errors.append("Split name must be 80 characters or less.")

                # Participants: one per line / comma. Creator is always included.
                names = []
                for chunk in participant_names_raw.replace(",", "\n").splitlines():
                    n = " ".join(chunk.split()).strip()
                    if n:
                        names.append(n)
                # Ensure creator is present.
                creator_name = (user["name"] or "You").strip() or "You"
                if not any(n.lower() == creator_name.lower() for n in names):
                    names.insert(0, creator_name)
                # De-duplicate while preserving order (case-insensitive).
                seen = set()
                unique_names = []
                for n in names:
                    key = n.lower()
                    if key not in seen:
                        seen.add(key)
                        unique_names.append(n)
                names = unique_names[:20]  # keep it simple

                if len(names) < 2:
                    errors.append("Add at least 2 people (including you) so the split can be calculated.")

                if errors:
                    for e in errors:
                        flash(e, "error")
                    return render_template(
                        "new_split.html",
                        form={
                            "title": "" if title.startswith("Split on ") else title,
                            "participants": participant_names_raw,
                        },
                    )

                cur = connection.execute(
                    """INSERT INTO splits (title, group_id, created_by, split_date, currency, notes, status, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'open', ?)""",
                    (title, None, user["id"], split_date, currency, "", now_string()),
                )
                split_id = cur.lastrowid

                # Add participants. Match creator by user_id.
                for n in names:
                    uid = user["id"] if n.lower() == creator_name.lower() else None
                    connection.execute(
                        """INSERT INTO split_participants (split_id, user_id, name, is_settled, created_at)
                           VALUES (?, ?, ?, 0, ?)""",
                        (split_id, uid, n, now_string()),
                    )

                connection.commit()
                flash("Split created. Add an expense to see who owes what.", "success")
                return redirect(url_for("split_detail", split_id=split_id))

            return render_template(
                "new_split.html",
                form={
                    "title": "",
                    "participants": user["name"],
                },
            )
        finally:
            connection.close()
    @app.route("/splits/<int:split_id>")
    @login_required
    def split_detail(split_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)

            participants = get_split_participants(connection, split_id)
            receipts = connection.execute(
                """SELECT r.*, p.name AS payer_name
                   FROM receipts r
                   LEFT JOIN split_participants p ON p.id = r.payer_participant_id
                   WHERE r.split_id = ?
                   ORDER BY r.id DESC""",
                (split_id,),
            ).fetchall()

            # Items + shares per receipt.
            receipt_cards = []
            for r in receipts:
                items = connection.execute(
                    "SELECT * FROM receipt_items WHERE receipt_id = ? ORDER BY id",
                    (r["id"],),
                ).fetchall()
                item_cards = []
                for item in items:
                    shares = connection.execute(
                        """SELECT s.share_amount, p.name
                           FROM item_shares s
                           JOIN split_participants p ON p.id = s.participant_id
                           WHERE s.item_id = ?
                           ORDER BY p.name""",
                        (item["id"],),
                    ).fetchall()
                    item_cards.append({"item": item, "shares": shares})
                receipt_cards.append({"receipt": r, "items": item_cards})

            totals = compute_split_totals(connection, split_id)
            settlements = compute_settlements(connection, split_id)
            split_total = get_split_total(connection, split_id)
            group = None
            if split["group_id"]:
                group = connection.execute("SELECT * FROM groups WHERE id = ?", (split["group_id"],)).fetchone()
        finally:
            connection.close()

        return render_template(
            "split_detail.html",
            split=split,
            group=group,
            participants=participants,
            receipt_cards=receipt_cards,
            totals=totals,
            settlements=settlements,
            split_total=split_total,
        )
    @app.route("/splits/<int:split_id>/receipts/add", methods=["POST"])
    @login_required
    def add_receipt(split_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)

            source = request.form.get("source", "manual")  # manual | upload
            label = request.form.get("label", "").strip()
            total_amount, err = parse_amount(request.form.get("total_amount", "0"), "Total amount")
            payer_raw = request.form.get("payer_participant_id", "").strip()
            notes = request.form.get("notes", "").strip()
            share_mode = request.form.get("share_mode", "everyone")
            selected_ids = request.form.getlist("shared_with")

            if not label:
                label = "Receipt" if source == "upload" else "Expense"

            if err:
                flash(err, "error")
                return redirect(url_for("split_detail", split_id=split_id))
            if (total_amount or 0) <= 0:
                flash("Enter an amount greater than 0.", "error")
                return redirect(url_for("split_detail", split_id=split_id))

            participants = get_split_participants(connection, split_id)
            participant_ids = [p["id"] for p in participants]
            participant_name_by_id = {p["id"]: p["name"] for p in participants}
            if not participant_ids:
                flash("Add participants before adding an expense.", "error")
                return redirect(url_for("split_detail", split_id=split_id))

            payer_participant_id = None
            if payer_raw:
                if not payer_raw.isdigit() or int(payer_raw) not in participant_ids:
                    flash("Select who paid.", "error")
                    return redirect(url_for("split_detail", split_id=split_id))
                payer_participant_id = int(payer_raw)
            else:
                # Default to the current user if they are a participant, else the first participant.
                my_participant = next((p for p in participants if p["user_id"] == user["id"]), None)
                payer_participant_id = my_participant["id"] if my_participant else participant_ids[0]

            image_path = None
            # Two possible inputs: camera capture and file upload.
            for file in request.files.getlist("receipt_image"):
                if file and file.filename:
                    image_path, img_err = save_uploaded_image(file, "receipts")
                    if img_err:
                        flash(img_err, "error")
                        return redirect(url_for("split_detail", split_id=split_id))
                    break

            # Who shares this expense.
            if share_mode not in ("everyone", "selected"):
                share_mode = "everyone"
            if share_mode == "everyone":
                target_ids = participant_ids
            else:
                target_ids = []
                for sid in selected_ids:
                    if sid.isdigit() and int(sid) in participant_ids:
                        target_ids.append(int(sid))
                target_ids = list(dict.fromkeys(target_ids))
                if not target_ids:
                    flash("Select at least one person to split this expense with.", "error")
                    return redirect(url_for("split_detail", split_id=split_id))

            # Equal split with rounding drift handled on the last person.
            shares = {}
            per_person = round((total_amount or 0) / len(target_ids), 2)
            running = 0.0
            for i, pid in enumerate(target_ids):
                if i == len(target_ids) - 1:
                    shares[pid] = round((total_amount or 0) - running, 2)
                else:
                    shares[pid] = per_person
                    running += per_person

            # OCR is a future stage: we store the image and let the user confirm amounts.
            ocr_status = "not_run"

            cur = connection.execute(
                """INSERT INTO receipts
                   (split_id, label, image_path, payer_participant_id, total_amount, ocr_status, notes, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (split_id, label, image_path, payer_participant_id, total_amount or 0, ocr_status, notes, now_string()),
            )
            receipt_id = cur.lastrowid

            # Create a single item representing this expense so totals/settlements work.
            if share_mode == "everyone":
                item_name = label
                item_mode = "everyone"
            else:
                names = [participant_name_by_id[pid] for pid in target_ids]
                # Keep the name readable.
                shown = ", ".join(names[:3]) + ("..." if len(names) > 3 else "")
                item_name = f"{label} (split: {shown})"
                item_mode = "selected_equal"

            cur_item = connection.execute(
                """INSERT INTO receipt_items (receipt_id, name, amount, share_mode, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (receipt_id, item_name, total_amount or 0, item_mode, now_string()),
            )
            item_id = cur_item.lastrowid
            for pid, share_amount in shares.items():
                connection.execute(
                    """INSERT OR REPLACE INTO item_shares (item_id, participant_id, share_amount)
                       VALUES (?, ?, ?)""",
                    (item_id, pid, share_amount),
                )

            connection.commit()
            if image_path:
                flash("Receipt saved. Entered amount was used for the split (OCR not enabled yet).", "success")
            else:
                flash("Expense added and split calculated.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))

    @app.route("/splits/<int:split_id>/receipts/<int:receipt_id>/items/add", methods=["POST"])
    @login_required
    def add_receipt_item(split_id, receipt_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)
            receipt = connection.execute(
                "SELECT * FROM receipts WHERE id = ? AND split_id = ?", (receipt_id, split_id)
            ).fetchone()
            if not receipt:
                abort(404)

            name = request.form.get("item_name", "").strip()
            amount, err = parse_amount(request.form.get("item_amount", ""), "Item amount")
            share_mode = request.form.get("share_mode", "everyone")
            selected_ids = request.form.getlist("shared_with")

            if not name:
                flash("Item name is required.", "error")
                return redirect(url_for("split_detail", split_id=split_id))
            if err:
                flash(err, "error")
                return redirect(url_for("split_detail", split_id=split_id))
            if share_mode not in ("everyone", "selected_equal", "custom"):
                flash("Invalid share mode.", "error")
                return redirect(url_for("split_detail", split_id=split_id))

            participants = get_split_participants(connection, split_id)
            participant_ids = [p["id"] for p in participants]
            if not participant_ids:
                flash("Add participants before adding items.", "error")
                return redirect(url_for("split_detail", split_id=split_id))

            # Determine who shares this item.
            if share_mode == "everyone":
                target_ids = participant_ids
            else:
                target_ids = []
                for sid in selected_ids:
                    if sid.isdigit() and int(sid) in participant_ids:
                        target_ids.append(int(sid))
                target_ids = list(dict.fromkeys(target_ids))
                if not target_ids:
                    flash("Select at least one person for this item.", "error")
                    return redirect(url_for("split_detail", split_id=split_id))

            shares = {}
            if share_mode == "custom":
                total_custom = 0.0
                for pid in target_ids:
                    raw = request.form.get(f"share_amount_{pid}", "").strip()
                    if raw == "":
                        continue
                    val, verr = parse_amount(raw, "Custom share")
                    if verr:
                        flash(verr, "error")
                        return redirect(url_for("split_detail", split_id=split_id))
                    shares[pid] = val or 0.0
                    total_custom += shares[pid]
                # If no custom amounts entered, fall back to equal.
                if not shares:
                    share_mode = "selected_equal"
                else:
                    # Allow small rounding tolerance.
                    if round(total_custom, 2) != round(amount or 0, 2):
                        flash("Custom shares must add up to the item amount.", "error")
                        return redirect(url_for("split_detail", split_id=split_id))

            if share_mode in ("everyone", "selected_equal"):
                per_person = round((amount or 0) / len(target_ids), 2)
                running = 0.0
                for i, pid in enumerate(target_ids):
                    if i == len(target_ids) - 1:
                        shares[pid] = round((amount or 0) - running, 2)  # fix rounding drift
                    else:
                        shares[pid] = per_person
                        running += per_person

            cur = connection.execute(
                """INSERT INTO receipt_items (receipt_id, name, amount, share_mode, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (receipt_id, name, amount or 0, share_mode, now_string()),
            )
            item_id = cur.lastrowid
            for pid, share_amount in shares.items():
                connection.execute(
                    """INSERT OR REPLACE INTO item_shares (item_id, participant_id, share_amount)
                       VALUES (?, ?, ?)""",
                    (item_id, pid, share_amount),
                )

            # If receipt total was 0, keep it in sync with sum of items (helpful for manual entry).
            item_sum = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) AS s FROM receipt_items WHERE receipt_id = ?",
                (receipt_id,),
            ).fetchone()["s"]
            if float(receipt["total_amount"]) == 0.0:
                connection.execute("UPDATE receipts SET total_amount = ? WHERE id = ?", (float(item_sum), receipt_id))

            connection.commit()
            flash(f"Item '{name}' added.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))
    @app.route("/splits/<int:split_id>/items/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_item(split_id, item_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)
            item = connection.execute(
                """SELECT ri.id, ri.receipt_id FROM receipt_items ri
                   JOIN receipts r ON r.id = ri.receipt_id
                   WHERE ri.id = ? AND r.split_id = ?""",
                (item_id, split_id),
            ).fetchone()
            if not item:
                abort(404)
            connection.execute("DELETE FROM item_shares WHERE item_id = ?", (item_id,))
            connection.execute("DELETE FROM receipt_items WHERE id = ?", (item_id,))
            connection.commit()
            flash("Item removed.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))

    @app.route("/splits/<int:split_id>/receipts/<int:receipt_id>/delete", methods=["POST"])
    @login_required
    def delete_receipt(split_id, receipt_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)
            receipt = connection.execute(
                "SELECT id FROM receipts WHERE id = ? AND split_id = ?", (receipt_id, split_id)
            ).fetchone()
            if not receipt:
                abort(404)
            # delete shares/items explicitly for clarity (also cascades).
            item_ids = [row["id"] for row in connection.execute(
                "SELECT id FROM receipt_items WHERE receipt_id = ?", (receipt_id,)
            ).fetchall()]
            for iid in item_ids:
                connection.execute("DELETE FROM item_shares WHERE item_id = ?", (iid,))
            connection.execute("DELETE FROM receipt_items WHERE receipt_id = ?", (receipt_id,))
            connection.execute("UPDATE payment_proofs SET receipt_id = NULL WHERE receipt_id = ?", (receipt_id,))
            connection.execute("DELETE FROM receipts WHERE id = ?", (receipt_id,))
            connection.commit()
            flash("Receipt removed.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))

    @app.route("/splits/<int:split_id>/proofs/add", methods=["POST"])
    @login_required
    def add_payment_proof(split_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)

            file = request.files.get("proof_image")
            if not file or not file.filename:
                flash("Choose a payment screenshot to upload.", "error")
                return redirect(url_for("split_detail", split_id=split_id))

            image_path, img_err = save_uploaded_image(file, "proofs")
            if img_err:
                flash(img_err, "error")
                return redirect(url_for("split_detail", split_id=split_id))

            participant_raw = request.form.get("participant_id", "").strip()
            receipt_raw = request.form.get("receipt_id", "").strip()
            status = request.form.get("payment_status", "pending")
            note = request.form.get("note", "").strip()

            if status not in ("pending", "marked_paid", "not_paid"):
                status = "pending"

            participant_id = None
            if participant_raw.isdigit():
                p = connection.execute(
                    "SELECT id FROM split_participants WHERE id = ? AND split_id = ?",
                    (int(participant_raw), split_id),
                ).fetchone()
                if p:
                    participant_id = p["id"]

            receipt_id = None
            if receipt_raw.isdigit():
                r = connection.execute(
                    "SELECT id FROM receipts WHERE id = ? AND split_id = ?",
                    (int(receipt_raw), split_id),
                ).fetchone()
                if r:
                    receipt_id = r["id"]

            connection.execute(
                """INSERT INTO payment_proofs
                   (split_id, receipt_id, participant_id, image_path, payment_status, note, uploaded_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (split_id, receipt_id, participant_id, image_path, status, note, user["id"], now_string()),
            )
            connection.commit()
            flash("Payment screenshot uploaded. Screenshot is not treated as verified payment — status is recorded separately.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))

    @app.route("/splits/<int:split_id>/proofs/<int:proof_id>/status", methods=["POST"])
    @login_required
    def update_proof_status(split_id, proof_id):
        user = get_current_user()
        status = request.form.get("payment_status", "pending")
        if status not in ("pending", "marked_paid", "not_paid"):
            status = "pending"
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)
            proof = connection.execute(
                "SELECT id FROM payment_proofs WHERE id = ? AND split_id = ?",
                (proof_id, split_id),
            ).fetchone()
            if not proof:
                abort(404)
            connection.execute("UPDATE payment_proofs SET payment_status = ? WHERE id = ?", (status, proof_id))
            connection.commit()
            flash("Payment status updated.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))

    @app.route("/splits/<int:split_id>/participants/<int:participant_id>/settle", methods=["POST"])
    @login_required
    def toggle_participant_settled(split_id, participant_id):
        user = get_current_user()
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)
            p = connection.execute(
                "SELECT * FROM split_participants WHERE id = ? AND split_id = ?",
                (participant_id, split_id),
            ).fetchone()
            if not p:
                abort(404)
            new_value = 0 if p["is_settled"] else 1
            connection.execute("UPDATE split_participants SET is_settled = ? WHERE id = ?", (new_value, participant_id))
            connection.commit()
            flash("Settlement status updated.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))

    @app.route("/splits/<int:split_id>/status", methods=["POST"])
    @login_required
    def update_split_status(split_id):
        user = get_current_user()
        status = request.form.get("status", "open")
        if status not in ("open", "settled"):
            status = "open"
        connection = get_db()
        try:
            split = get_split_or_404(connection, split_id)
            if not user_can_access_split(connection, split, user["id"]):
                abort(403)
            connection.execute("UPDATE splits SET status = ? WHERE id = ?", (status, split_id))
            connection.commit()
            flash("Split status updated.", "success")
        finally:
            connection.close()
        return redirect(url_for("split_detail", split_id=split_id))
    # -------------------------
    # History
    # -------------------------
    @app.route("/history")
    @login_required
    def history():
        user = get_current_user()
        connection = get_db()
        try:
            splits = connection.execute(
                """
                SELECT s.*, g.name AS group_name,
                       (SELECT COUNT(*) FROM receipts r WHERE r.split_id = s.id) AS receipt_count,
                       (SELECT COUNT(*) FROM split_participants sp2 WHERE sp2.split_id = s.id) AS participant_count,
                       (SELECT COALESCE(SUM(r.total_amount), 0) FROM receipts r WHERE r.split_id = s.id) AS total_amount
                FROM splits s
                LEFT JOIN groups g ON g.id = s.group_id
                WHERE s.created_by = ?
                   OR EXISTS (SELECT 1 FROM split_participants sp WHERE sp.split_id = s.id AND sp.user_id = ?)
                ORDER BY s.split_date DESC, s.created_at DESC
                """,
                (user["id"], user["id"]),
            ).fetchall()
        finally:
            connection.close()
        return render_template("history.html", splits=splits)

    return app


app = create_app()


if __name__ == "__main__":
    # debug=True reloads the server when you change code (useful while developing).
    app.run(debug=True)
