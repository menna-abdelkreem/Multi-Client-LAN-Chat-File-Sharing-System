import sqlite3
import hashlib
import secrets
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "mimo.db"



def connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn



def hash_password(password):
    """Hash password securely using PBKDF2."""

    salt = secrets.token_bytes(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        600_000
    )

    return f"{salt.hex()}:{password_hash.hex()}"


def verify_password(password, stored_hash):
    """Verify a password against its stored hash."""

    try:
        salt_hex, hash_hex = stored_hash.split(":")
        salt = bytes.fromhex(salt_hex)

        new_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            600_000
        )

        return secrets.compare_digest(
            new_hash.hex(),
            hash_hex
        )

    except (ValueError, TypeError):
        return False




def register_user(username, email, password, phone=None):
    """Register a new user in the database."""

    if not username or not email or not password:
        return False, "All required fields must be filled."

    if len(password) < 8:
        return False, "Password must be at least 8 characters."

    password_hash = hash_password(password)

    try:
        with connect_db() as conn:
            conn.execute(
                """
                INSERT INTO Users (username, email, phone, password_hash)
                VALUES (?, ?, ?, ?)
                """,
                (username, email, phone, password_hash)
            )

        return True, "Registration successful!"

    except sqlite3.IntegrityError:
        return False, "Email or phone number already exists."

    except sqlite3.Error as error:
        return False, f"Database error: {error}"


def login_user(email, password):
    """Authenticate a user using email and password."""

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT user_id, username, email, password_hash
                FROM Users
                WHERE email = ?
                """,
                (email,)
            )

            user = cursor.fetchone()

            if user is None:
                return False, "Invalid email or password."

            user_id, username, user_email, stored_hash = user

            if not verify_password(password, stored_hash):
                return False, "Invalid email or password."

            return True, {
                "user_id": user_id,
                "username": username,
                "email": user_email
            }

    except sqlite3.Error as error:
        return False, f"Database error: {error}"



def save_private_message(sender_id, receiver_email, message_text):
    """Save a private message between two users."""

    if not receiver_email or not message_text.strip():
        return False, "Recipient email and message are required."

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT user_id, username, email
                FROM Users
                WHERE email = ?
                """,
                (receiver_email,)
            )

            receiver = cursor.fetchone()

            if receiver is None:
                return False, "User not found."

            receiver_id, username, email = receiver

            if sender_id == receiver_id:
                return False, "You cannot send a private message to yourself."

            cursor.execute(
                """
                INSERT INTO Messages (
                    sender_id,
                    receiver_id,
                    message_text
                )
                VALUES (?, ?, ?)
                """,
                (sender_id, receiver_id, message_text.strip())
            )

        return True, {
            "receiver_id": receiver_id,
            "username": username,
            "email": email
        }

    except sqlite3.Error as error:
        return False, f"Database error: {error}"


def get_private_messages(user_id):
    """Retrieve all private messages sent or received by a user."""

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT
                    Messages.message_id,
                    Sender.username,
                    Receiver.username,
                    Messages.message_text,
                    Messages.sent_at,
                    Messages.sender_id
                FROM Messages
                JOIN Users AS Sender
                    ON Messages.sender_id = Sender.user_id
                JOIN Users AS Receiver
                    ON Messages.receiver_id = Receiver.user_id
                WHERE Messages.sender_id = ?
                OR Messages.receiver_id = ?
                ORDER BY Messages.message_id ASC
                """,
                (user_id, user_id)
            )

            rows = cursor.fetchall()
            messages = []

            for row in rows:

                (
                    message_id,
                    sender,
                    receiver,
                    content,
                    sent_at,
                    sender_id
                ) = row

                messages.append({
                    "message_id": message_id,
                    "sender": sender,
                    "receiver": receiver,
                    "message": content,
                    "sent_at": sent_at,
                    "direction": (
                        "sent" if sender_id == user_id else "received"
                    )
                })

            return True, messages

    except sqlite3.Error as error:
        return False, f"Database error: {error}"




def create_group(user_id, group_name):
    """Create a group and automatically add its creator as a member."""

    if not group_name or not group_name.strip():
        return False, "Group name cannot be empty."

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                INSERT INTO Groups (group_name, created_by)
                VALUES (?, ?)
                """,
                (group_name.strip(), user_id)
            )

            group_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO GroupMembers (group_id, user_id)
                VALUES (?, ?)
                """,
                (group_id, user_id)
            )

        return True, {
            "group_id": group_id,
            "group_name": group_name.strip()
        }

    except sqlite3.Error as error:
        return False, f"Database error: {error}"


def join_group(user_id, group_id):
    """Allow a user to join an existing group."""

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT group_id
                FROM Groups
                WHERE group_id = ?
                """,
                (group_id,)
            )

            if cursor.fetchone() is None:
                return False, "Group does not exist."

            cursor.execute(
                """
                INSERT INTO GroupMembers (group_id, user_id)
                VALUES (?, ?)
                """,
                (group_id, user_id)
            )

        return True, "Joined group successfully!"

    except sqlite3.IntegrityError:
        return False, "You are already a member of this group."

    except sqlite3.Error as error:
        return False, f"Database error: {error}"


def get_user_groups(user_id):
    """Retrieve all groups that a user belongs to."""

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT
                    G.group_id,
                    G.group_name,
                    U.username
                FROM Groups G
                JOIN GroupMembers GM
                    ON G.group_id = GM.group_id
                JOIN Users U
                    ON G.created_by = U.user_id
                WHERE GM.user_id = ?
                ORDER BY G.group_id
                """,
                (user_id,)
            )

            rows = cursor.fetchall()

            groups = [
                {
                    "group_id": row[0],
                    "group_name": row[1],
                    "created_by": row[2]
                }
                for row in rows
            ]

            return True, groups

    except sqlite3.Error as error:
        return False, f"Database error: {error}"


def save_group_message(user_id, group_id, message_text):
    """Save a message inside a group."""

    if not message_text or not message_text.strip():
        return False, "Message cannot be empty."

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            
            cursor.execute(
                """
                SELECT 1
                FROM Groups
                WHERE group_id = ?
                """,
                (group_id,)
            )

            if cursor.fetchone() is None:
                return False, "Group does not exist."

            
            cursor.execute(
                """
                SELECT 1
                FROM GroupMembers
                WHERE group_id = ? AND user_id = ?
                """,
                (group_id, user_id)
            )

            if cursor.fetchone() is None:
                return False, "You are not a member of this group."

            
            cursor.execute(
                """
                INSERT INTO GroupMessages (
                    group_id,
                    sender_id,
                    message_text
                )
                VALUES (?, ?, ?)
                """,
                (group_id, user_id, message_text.strip())
            )

        return True, "Group message saved successfully!"

    except sqlite3.Error as error:
        return False, f"Database error: {error}"


def get_group_messages(user_id, group_id):
    """Retrieve all messages from a group."""

    try:
        with connect_db() as conn:
            cursor = conn.cursor()

            
            cursor.execute(
                """
                SELECT 1
                FROM Groups
                WHERE group_id = ?
                """,
                (group_id,)
            )

            if cursor.fetchone() is None:
                return False, "Group does not exist."

            
            cursor.execute(
                """
                SELECT 1
                FROM GroupMembers
                WHERE group_id = ? AND user_id = ?
                """,
                (group_id, user_id)
            )

            if cursor.fetchone() is None:
                return False, "You are not a member of this group."

            
            cursor.execute(
                """
                SELECT
                    GM.message_id,
                    U.username,
                    GM.message_text,
                    GM.sent_at
                FROM GroupMessages GM
                JOIN Users U
                    ON GM.sender_id = U.user_id
                WHERE GM.group_id = ?
                ORDER BY GM.message_id ASC
                """,
                (group_id,)
            )

            rows = cursor.fetchall()

            messages = [
                {
                    "message_id": row[0],
                    "sender": row[1],
                    "message": row[2],
                    "sent_at": row[3]
                }
                for row in rows
            ]

            return True, messages

    except sqlite3.Error as error:
        return False, f"Database error: {error}"




if __name__ == "__main__":

    success, result = login_user(
        email="menna@test.com",
        password="Mimo12345"
    )

    if success:
        print("Login successful!")
        print("Welcome,", result["username"])
        print("User ID:", result["user_id"])
    else:
        print(result)