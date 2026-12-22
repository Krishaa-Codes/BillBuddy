-- BillBuddy database schema (PostgreSQL)
-- This file is the source of truth for the tables.
-- db.py reads and runs it when the app starts.

-- Real user accounts.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    profile_pic TEXT,
    -- Preferred currency for showing expenses later. Default is INR.
    preferred_currency TEXT NOT NULL DEFAULT 'INR',
    created_at TEXT NOT NULL
);

-- Groups created by users.
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL,
    picture TEXT,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (created_by) REFERENCES users (id)
);

-- Members of a group.
-- user_id is NULL for a friend added manually (no account yet).
-- display_name is the name shown in the group list.
CREATE TABLE IF NOT EXISTS group_members (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    group_id INTEGER NOT NULL,
    user_id INTEGER,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    joined_at TEXT NOT NULL,
    FOREIGN KEY (group_id) REFERENCES groups (id),
    FOREIGN KEY (user_id) REFERENCES users (id),
    UNIQUE (group_id, user_id)
);

-- Reusable invitation links for a group.
-- token is the random value used in the /invite/<token> URL.
CREATE TABLE IF NOT EXISTS invitations (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    group_id INTEGER NOT NULL,
    token TEXT NOT NULL UNIQUE,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (group_id) REFERENCES groups (id),
    FOREIGN KEY (created_by) REFERENCES users (id)
);

-- A split session (one outing/event). Can belong to a group or be standalone.
CREATE TABLE IF NOT EXISTS splits (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title TEXT NOT NULL,
    group_id INTEGER,
    created_by INTEGER NOT NULL,
    split_date TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    notes TEXT,
    status TEXT NOT NULL DEFAULT 'open', -- open | settled
    created_at TEXT NOT NULL,
    FOREIGN KEY (group_id) REFERENCES groups (id),
    FOREIGN KEY (created_by) REFERENCES users (id)
);

-- People involved in a split. user_id is set when the person has an account.
CREATE TABLE IF NOT EXISTS split_participants (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    split_id INTEGER NOT NULL,
    user_id INTEGER,
    name TEXT NOT NULL,
    is_settled INTEGER NOT NULL DEFAULT 0, -- 0 = not settled, 1 = settled (marked by user)
    created_at TEXT NOT NULL,
    FOREIGN KEY (split_id) REFERENCES splits (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- A receipt/bill inside a split. One split can have multiple receipts.
CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    split_id INTEGER NOT NULL,
    label TEXT NOT NULL,
    image_path TEXT,
    payer_participant_id INTEGER,
    total_amount DOUBLE PRECISION NOT NULL DEFAULT 0,
    ocr_status TEXT NOT NULL DEFAULT 'not_run', -- not_run | manual
    notes TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (split_id) REFERENCES splits (id) ON DELETE CASCADE,
    FOREIGN KEY (payer_participant_id) REFERENCES split_participants (id)
);

-- Line items on a receipt.
CREATE TABLE IF NOT EXISTS receipt_items (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    amount DOUBLE PRECISION NOT NULL DEFAULT 0,
    share_mode TEXT NOT NULL DEFAULT 'everyone', -- everyone | selected_equal | custom
    created_at TEXT NOT NULL,
    FOREIGN KEY (receipt_id) REFERENCES receipts (id) ON DELETE CASCADE
);

-- Who owes what for a specific item. Amount is the person's share for that item.
CREATE TABLE IF NOT EXISTS item_shares (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id INTEGER NOT NULL,
    participant_id INTEGER NOT NULL,
    share_amount DOUBLE PRECISION NOT NULL DEFAULT 0,
    FOREIGN KEY (item_id) REFERENCES receipt_items (id) ON DELETE CASCADE,
    FOREIGN KEY (participant_id) REFERENCES split_participants (id) ON DELETE CASCADE,
    UNIQUE (item_id, participant_id)
);

-- Optional payment proof attachments. Screenshot does NOT verify payment.
CREATE TABLE IF NOT EXISTS payment_proofs (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    split_id INTEGER NOT NULL,
    receipt_id INTEGER,
    participant_id INTEGER,
    image_path TEXT NOT NULL,
    payment_status TEXT NOT NULL DEFAULT 'pending', -- pending | marked_paid | not_paid
    note TEXT,
    uploaded_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (split_id) REFERENCES splits (id) ON DELETE CASCADE,
    FOREIGN KEY (receipt_id) REFERENCES receipts (id) ON DELETE SET NULL,
    FOREIGN KEY (participant_id) REFERENCES split_participants (id) ON DELETE SET NULL,
    FOREIGN KEY (uploaded_by) REFERENCES users (id)
);
