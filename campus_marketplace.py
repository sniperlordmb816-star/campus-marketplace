"""
Campus Marketplace - Single-File CLI Application
================================================
A command-line-based student buy & sell platform using Python 3 and MySQL 8.x.
"""

import getpass
import os
import re
import secrets
import smtplib
import sys
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path

import bcrypt
import mysql.connector
from dotenv import load_dotenv
from mysql.connector import Error

# Load environment variables from .env in the same directory
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=ENV_PATH)

# ---------------------------------------------------------------------------
# Constants & Configuration
# ---------------------------------------------------------------------------
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MIN_PASSWORD_LENGTH = 8
OTP_EXPIRY_MINUTES = 5
OTP_MAX_ATTEMPTS = 3
OTP_RESEND_COOLDOWN_SECONDS = 60
PRODUCT_CONDITIONS = ("New", "Like New", "Good", "Fair")
MAX_CUSTOMER_REQUESTS = 3

SCHEMA_SQL = """
CREATE DATABASE IF NOT EXISTS campus_marketplace
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE campus_marketplace;

CREATE TABLE IF NOT EXISTS users (
    user_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS products (
    product_id VARCHAR(20) PRIMARY KEY,
    seller_id VARCHAR(20) NOT NULL,
    product_name VARCHAR(150) NOT NULL,
    category VARCHAR(80) NOT NULL,
    description TEXT NOT NULL,
    price DECIMAL(10, 2) NOT NULL,
    condition_grade ENUM('New', 'Like New', 'Good', 'Fair') NOT NULL,
    status ENUM('AVAILABLE', 'SOLD', 'REMOVED') NOT NULL DEFAULT 'AVAILABLE',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT chk_products_price CHECK (price > 0),
    CONSTRAINT fk_products_seller FOREIGN KEY (seller_id)
        REFERENCES users(user_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    INDEX idx_products_status_category (status, category),
    INDEX idx_products_seller_status (seller_id, status),
    INDEX idx_products_name (product_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS customer_requests (
    request_id INT AUTO_INCREMENT PRIMARY KEY,
    customer_ref_id VARCHAR(20) NOT NULL UNIQUE,
    product_id VARCHAR(20) NOT NULL,
    buyer_id VARCHAR(20) NOT NULL,
    seller_id VARCHAR(20) NOT NULL,
    status ENUM('PENDING', 'APPROVED', 'REJECTED') NOT NULL DEFAULT 'PENDING',
    requested_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    responded_at TIMESTAMP NULL DEFAULT NULL,
    UNIQUE KEY uq_customer_requests_product_buyer (product_id, buyer_id),
    CONSTRAINT fk_requests_product FOREIGN KEY (product_id)
        REFERENCES products(product_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    CONSTRAINT fk_requests_buyer FOREIGN KEY (buyer_id)
        REFERENCES users(user_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    CONSTRAINT fk_requests_seller FOREIGN KEY (seller_id)
        REFERENCES users(user_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    INDEX idx_requests_buyer (buyer_id),
    INDEX idx_requests_seller_status (seller_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS purchases (
    purchase_id VARCHAR(20) PRIMARY KEY,
    product_id VARCHAR(20) NOT NULL UNIQUE,
    buyer_id VARCHAR(20) NOT NULL,
    seller_id VARCHAR(20) NOT NULL,
    purchase_price DECIMAL(10, 2) NOT NULL,
    purchased_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_purchases_price CHECK (purchase_price > 0),
    CONSTRAINT fk_purchases_product FOREIGN KEY (product_id)
        REFERENCES products(product_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    CONSTRAINT fk_purchases_buyer FOREIGN KEY (buyer_id)
        REFERENCES users(user_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    CONSTRAINT fk_purchases_seller FOREIGN KEY (seller_id)
        REFERENCES users(user_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    INDEX idx_purchases_buyer (buyer_id),
    INDEX idx_purchases_seller (seller_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS email_otps (
    otp_id INT AUTO_INCREMENT PRIMARY KEY,
    email VARCHAR(255) NOT NULL,
    otp_hash VARCHAR(255) NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_email_otps_email_created (email, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS id_sequences (
    prefix VARCHAR(10) PRIMARY KEY,
    next_number INT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT IGNORE INTO id_sequences (prefix, next_number) VALUES
    ('USER', 1001),
    ('PROD', 1001),
    ('CUST', 5001),
    ('PUR', 7001);
"""


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------
def get_db_connection(use_database: bool = True):
    """Create and return a MySQL database connection."""
    config = {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "autocommit": False,
    }
    if use_database:
        config["database"] = os.getenv("DB_NAME", "campus_marketplace")
    return mysql.connector.connect(**config)


def initialize_database() -> None:
    """Create the database, tables, constraints, and ID sequences if missing."""
    conn = get_db_connection(use_database=False)
    try:
        cursor = conn.cursor()
        for statement in SCHEMA_SQL.split(";"):
            stmt = statement.strip()
            if stmt:
                cursor.execute(stmt)
        conn.commit()
        cursor.close()
    except Error:
        conn.rollback()
        raise
    finally:
        if conn.is_connected():
            conn.close()


def test_connection(use_database: bool = True) -> tuple[bool, str]:
    """Test MySQL connectivity and return (success, message)."""
    conn = None
    try:
        conn = get_db_connection(use_database=use_database)
        cursor = conn.cursor()
        cursor.execute("SELECT VERSION()")
        version = cursor.fetchone()[0]
        cursor.close()
        return True, f"Connected to MySQL Server {version}"
    except Error as err:
        return False, f"MySQL connection failed: {err}"
    finally:
        if conn is not None and conn.is_connected():
            conn.close()


def generate_next_id(cursor, prefix: str) -> str:
    """Generate a collision-safe readable ID (e.g., USER-1001) inside a transaction."""
    cursor.execute(
        "SELECT next_number FROM id_sequences WHERE prefix = %s FOR UPDATE",
        (prefix,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Unknown ID sequence prefix: {prefix}")
    next_num = row[0]
    cursor.execute(
        "UPDATE id_sequences SET next_number = next_number + 1 WHERE prefix = %s",
        (prefix,),
    )
    return f"{prefix}-{next_num}"


# ---------------------------------------------------------------------------
# CLI & Validation Helpers
# ---------------------------------------------------------------------------
def print_header(title: str, width: int = 40) -> None:
    """Print a clean section header."""
    print("\n" + "=" * width)
    print(title.center(width))
    print("=" * width)


def is_valid_email(email: str) -> bool:
    """Validate email format."""
    if not email or len(email) > 255:
        return False
    return bool(EMAIL_REGEX.match(email.strip()))


def prompt_non_empty(prompt_text: str, max_length: int | None = None) -> str:
    """Prompt until a non-empty string within max_length is entered."""
    while True:
        value = input(prompt_text).strip()
        if not value:
            print("Error: Input cannot be empty.")
            continue
        if max_length and len(value) > max_length:
            print(f"Error: Input cannot exceed {max_length} characters.")
            continue
        return value


def prompt_password(prompt_text: str = "Enter password: ") -> str:
    """Prompt for a password without echoing characters."""
    return getpass.getpass(prompt_text)


def prompt_positive_decimal(prompt_text: str) -> Decimal:
    """Prompt until a positive decimal price is entered."""
    while True:
        raw = input(prompt_text).strip()
        try:
            value = Decimal(raw)
            if value <= 0:
                print("Error: Value must be greater than 0.")
                continue
            return value.quantize(Decimal("0.01"))
        except InvalidOperation:
            print("Error: Please enter a valid numeric amount (e.g., 250 or 250.50).")


def confirm_action(prompt_text: str) -> bool:
    """Ask the user for Y/N confirmation."""
    while True:
        choice = input(f"{prompt_text} (y/n): ").strip().lower()
        if choice in ("y", "yes"):
            return True
        if choice in ("n", "no"):
            return False
        print("Error: Please enter 'y' or 'n'.")


def truncate_text(text: str, max_len: int) -> str:
    """Truncate text cleanly for tabular CLI output."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


# ---------------------------------------------------------------------------
# OTP & Security Helpers
# ---------------------------------------------------------------------------
def generate_otp() -> str:
    """Generate a cryptographically random 6-digit numeric OTP."""
    return f"{secrets.randbelow(1000000):06d}"


def hash_secret(plain_text: str) -> str:
    """Hash a password or OTP using bcrypt."""
    hashed = bcrypt.hashpw(plain_text.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_secret(plain_text: str, hashed_text: str) -> bool:
    """Verify a plain-text password or OTP against its bcrypt hash."""
    if not plain_text or not hashed_text:
        return False
    return bcrypt.checkpw(plain_text.encode("utf-8"), hashed_text.encode("utf-8"))


def get_otp_expiry() -> datetime:
    """Return the expiry datetime (5 minutes from now)."""
    return datetime.now() + timedelta(minutes=OTP_EXPIRY_MINUTES)


def is_otp_expired(expires_at: datetime) -> bool:
    """Return True if the OTP has passed its expiration timestamp."""
    return datetime.now() > expires_at


def seconds_until_resend(created_at: datetime) -> int:
    """Return remaining cooldown seconds before a new OTP can be sent."""
    elapsed = (datetime.now() - created_at).total_seconds()
    return max(0, int(OTP_RESEND_COOLDOWN_SECONDS - elapsed))


# ---------------------------------------------------------------------------
# Email Service
# ---------------------------------------------------------------------------
def send_otp_email(recipient_email: str, otp_code: str) -> tuple[bool, str]:
    """Send a 6-digit verification OTP to the student's email via SMTP."""
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port_str = os.getenv("SMTP_PORT", "587").strip()
    smtp_email = os.getenv("SMTP_EMAIL", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()

    if not all([smtp_host, smtp_port_str, smtp_email, smtp_password]):
        return (
            False,
            "SMTP configuration is incomplete. Please set SMTP_HOST, SMTP_PORT, SMTP_EMAIL, and SMTP_PASSWORD in .env.",
        )

    try:
        smtp_port = int(smtp_port_str)
    except ValueError:
        return False, "Invalid SMTP_PORT in .env."

    msg = EmailMessage()
    msg["Subject"] = "Campus Marketplace - Email Verification OTP"
    msg["From"] = smtp_email
    msg["To"] = recipient_email
    msg.set_content(
        f"""Hello Student,

Thank you for registering with Campus Marketplace.

Your One-Time Password (OTP) for email verification is:

    {otp_code}

This OTP is valid for 5 minutes and allows up to 3 verification attempts.
If you did not request this code, please ignore this email.

Regards,
Campus Marketplace Team
"""
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_email, smtp_password)
            server.send_message(msg)
        return True, f"OTP sent successfully to {recipient_email}."
    except smtplib.SMTPAuthenticationError:
        return False, "SMTP authentication failed. Check SMTP_EMAIL and SMTP_PASSWORD."
    except (smtplib.SMTPException, OSError) as err:
        return False, f"Failed to send OTP email: {err}"


# ---------------------------------------------------------------------------
# Authentication Module
# ---------------------------------------------------------------------------
def _email_exists(email: str) -> bool:
    """Return True if an account with the given email already exists."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM users WHERE email = %s", (email,))
        exists = cursor.fetchone() is not None
        cursor.close()
        return exists
    finally:
        conn.close()


def _create_and_send_otp(email: str) -> tuple[bool, int | None, str]:
    """Generate an OTP, store its hash in email_otps, and send it via SMTP."""
    otp_code = generate_otp()
    otp_hash = hash_secret(otp_code)
    expires_at = get_otp_expiry()

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO email_otps (email, otp_hash, expires_at, attempts, is_verified)
            VALUES (%s, %s, %s, 0, FALSE)
            """,
            (email, otp_hash, expires_at),
        )
        otp_id = cursor.lastrowid
        conn.commit()
        cursor.close()
    except Error as err:
        conn.rollback()
        return False, None, f"Database error while creating OTP: {err}"
    finally:
        conn.close()

    sent, msg = send_otp_email(email, otp_code)
    if not sent:
        return False, otp_id, msg
    return True, otp_id, msg


def _verify_otp_challenge(email: str) -> bool:
    """Interactive OTP verification loop with expiry, 3-attempt limit, and resend cooldown."""
    while True:
        user_input = input("\nEnter 6-digit OTP (or 'R' to resend, 'Q' to cancel): ").strip()

        if user_input.upper() == "Q":
            print("Registration cancelled.")
            return False

        conn = get_db_connection()
        try:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                """
                SELECT otp_id, otp_hash, expires_at, attempts, is_verified, created_at
                FROM email_otps
                WHERE email = %s
                ORDER BY otp_id DESC
                LIMIT 1
                """,
                (email,),
            )
            record = cursor.fetchone()

            if user_input.upper() == "R":
                if record is not None:
                    wait_sec = seconds_until_resend(record["created_at"])
                    if wait_sec > 0:
                        print(f"Please wait {wait_sec} second(s) before requesting a new OTP.")
                        cursor.close()
                        continue
                cursor.close()
                conn.close()
                ok, _, msg = _create_and_send_otp(email)
                print(msg)
                if not ok:
                    return False
                continue

            if record is None or record["is_verified"]:
                print("Error: No active OTP found. Press 'R' to request a new OTP.")
                cursor.close()
                continue

            if is_otp_expired(record["expires_at"]):
                print("Error: OTP has expired (5-minute limit). Press 'R' to resend a new OTP.")
                cursor.close()
                continue

            if record["attempts"] >= OTP_MAX_ATTEMPTS:
                print("Error: Maximum incorrect OTP attempts (3) reached. Press 'R' to resend a new OTP.")
                cursor.close()
                continue

            if verify_secret(user_input, record["otp_hash"]):
                cursor.execute(
                    "UPDATE email_otps SET is_verified = TRUE WHERE otp_id = %s",
                    (record["otp_id"],),
                )
                conn.commit()
                cursor.close()
                print("Email verified successfully!")
                return True

            new_attempts = record["attempts"] + 1
            cursor.execute(
                "UPDATE email_otps SET attempts = %s WHERE otp_id = %s",
                (new_attempts, record["otp_id"]),
            )
            conn.commit()
            cursor.close()
            remaining = OTP_MAX_ATTEMPTS - new_attempts
            if remaining > 0:
                print(f"Invalid OTP. {remaining} attempt(s) remaining.")
            else:
                print("Invalid OTP. Maximum attempts (3) reached. Press 'R' to resend a new OTP.")
        except Error as err:
            conn.rollback()
            print(f"Database error during OTP verification: {err}")
            return False
        finally:
            if conn.is_connected():
                conn.close()


def register_user() -> None:
    """Handle full student registration workflow with email OTP verification."""
    print_header("STUDENT REGISTRATION")

    email = input("Enter your email address: ").strip().lower()
    if not is_valid_email(email):
        print("Error: Invalid email format.")
        return

    try:
        if _email_exists(email):
            print("Error: This email is already registered. Please log in instead.")
            return
    except Error as err:
        print(f"Database error: {err}")
        return

    ok, _, msg = _create_and_send_otp(email)
    print(msg)
    if not ok:
        return

    if not _verify_otp_challenge(email):
        return

    full_name = prompt_non_empty("Enter your full name: ", max_length=100)

    while True:
        password = prompt_password(f"Create password (min {MIN_PASSWORD_LENGTH} characters): ")
        if len(password) < MIN_PASSWORD_LENGTH:
            print(f"Error: Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
            continue
        confirm = prompt_password("Confirm password: ")
        if password != confirm:
            print("Error: Passwords do not match. Please try again.")
            continue
        break

    password_hash = hash_secret(password)

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        user_id = generate_next_id(cursor, "USER")
        cursor.execute(
            """
            INSERT INTO users (user_id, name, email, password_hash, email_verified)
            VALUES (%s, %s, %s, %s, TRUE)
            """,
            (user_id, full_name, email, password_hash),
        )
        conn.commit()
        cursor.close()
        print(f"\nRegistration successful! Your User ID is {user_id}. You can now log in.")
    except Error as err:
        conn.rollback()
        print(f"Registration failed: {err}")
    finally:
        conn.close()


def login_user() -> dict | None:
    """Authenticate a registered student and return their user record."""
    print_header("STUDENT LOGIN")

    email = input("Enter your email address: ").strip().lower()
    if not is_valid_email(email):
        print("Error: Invalid email format.")
        return None

    password = prompt_password("Enter your password: ")

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT user_id, name, email, password_hash, email_verified
            FROM users
            WHERE email = %s
            """,
            (email,),
        )
        user = cursor.fetchone()
        cursor.close()
    except Error as err:
        print(f"Database error during login: {err}")
        return None
    finally:
        conn.close()

    if user is None or not user["email_verified"] or not verify_secret(password, user["password_hash"]):
        print("Error: Invalid email or password.")
        return None

    print(f"\nLogin successful! Welcome, {user['name']}.")
    return {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user["email"],
    }


# ---------------------------------------------------------------------------
# Product Management Module (Seller)
# ---------------------------------------------------------------------------
def _prompt_condition() -> str:
    """Prompt the seller to select a valid product condition."""
    print("\nSelect Product Condition:")
    for idx, cond in enumerate(PRODUCT_CONDITIONS, start=1):
        print(f"  {idx}. {cond}")
    while True:
        choice = input("Enter choice (1-4): ").strip()
        if choice in ("1", "2", "3", "4"):
            return PRODUCT_CONDITIONS[int(choice) - 1]
        print("Error: Please enter a number between 1 and 4.")


def add_product(current_user: dict) -> str | None:
    """Create a new product listing for the logged-in seller."""
    print_header("SELL A PRODUCT")

    product_name = prompt_non_empty("Product Name: ", max_length=150)
    category = prompt_non_empty("Category (e.g., Books, Electronics, Bags): ", max_length=80)
    description = prompt_non_empty("Description: ")
    price = prompt_positive_decimal("Price (₹): ")
    condition_grade = _prompt_condition()

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        product_id = generate_next_id(cursor, "PROD")
        cursor.execute(
            """
            INSERT INTO products (
                product_id, seller_id, product_name, category,
                description, price, condition_grade, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'AVAILABLE')
            """,
            (
                product_id,
                current_user["user_id"],
                product_name,
                category,
                description,
                price,
                condition_grade,
            ),
        )
        conn.commit()
        cursor.close()

        print("\nProduct listed successfully!")
        print(f"Product ID : {product_id}")
        print(f"Name       : {product_name}")
        print(f"Category   : {category}")
        print(f"Price      : ₹{price}")
        print(f"Condition  : {condition_grade}")
        print(f"Seller ID  : {current_user['user_id']}")
        print("Status     : AVAILABLE")
        return product_id
    except Error as err:
        conn.rollback()
        print(f"Error listing product: {err}")
        return None
    finally:
        conn.close()


def view_my_products(current_user: dict) -> list[dict]:
    """Display all products listed by the logged-in seller."""
    print_header("MY LISTED PRODUCTS", width=70)
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT product_id, product_name, category, price, condition_grade, status, created_at
            FROM products
            WHERE seller_id = %s
            ORDER BY created_at DESC, product_id DESC
            """,
            (current_user["user_id"],),
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    if not rows:
        print("You have not listed any products yet.")
        return []

    print(f"{'PRODUCT ID':<12} {'PRODUCT NAME':<26} {'PRICE':<10} {'CONDITION':<10} {'STATUS':<10}")
    print("-" * 70)
    for row in rows:
        print(
            f"{row['product_id']:<12} "
            f"{truncate_text(row['product_name'], 24):<26} "
            f"₹{row['price']:<9} "
            f"{row['condition_grade']:<10} "
            f"{row['status']:<10}"
        )
    print("-" * 70)
    return rows


def view_seller_product_details(current_user: dict, product_id: str | None = None) -> dict | None:
    """View full details of a seller's own product."""
    if product_id is None:
        product_id = prompt_non_empty("Enter Product ID: ").upper()

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT product_id, seller_id, product_name, category, description,
                   price, condition_grade, status, created_at, updated_at
            FROM products
            WHERE product_id = %s AND seller_id = %s
            """,
            (product_id, current_user["user_id"]),
        )
        product = cursor.fetchone()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return None
    finally:
        conn.close()

    if product is None:
        print("Error: Product not found or you do not have permission to view it.")
        return None

    print_header(f"PRODUCT DETAILS - {product['product_id']}", width=50)
    print(f"Product ID   : {product['product_id']}")
    print(f"Product Name : {product['product_name']}")
    print(f"Category     : {product['category']}")
    print(f"Description  : {product['description']}")
    print(f"Price        : ₹{product['price']}")
    print(f"Condition    : {product['condition_grade']}")
    print(f"Status       : {product['status']}")
    print(f"Listed On    : {product['created_at']}")
    return product


def remove_product(current_user: dict, product_id: str | None = None) -> bool:
    """Soft-remove an AVAILABLE product owned by the logged-in seller."""
    if product_id is None:
        product_id = prompt_non_empty("Enter Product ID to remove: ").upper()

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT product_id, seller_id, product_name, status FROM products WHERE product_id = %s",
            (product_id,),
        )
        product = cursor.fetchone()

        if product is None:
            print("Error: Product not found.")
            cursor.close()
            return False

        if product["seller_id"] != current_user["user_id"]:
            print("Error: You can only remove your own product listings.")
            cursor.close()
            return False

        if product["status"] == "SOLD":
            print("Error: Sold products cannot be removed.")
            cursor.close()
            return False

        if product["status"] == "REMOVED":
            print("This product is already removed.")
            cursor.close()
            return False

        if not confirm_action(f"Are you sure you want to remove '{product['product_name']}' ({product_id})?"):
            print("Removal cancelled.")
            cursor.close()
            return False

        cursor.execute(
            "UPDATE products SET status = 'REMOVED' WHERE product_id = %s AND seller_id = %s",
            (product_id, current_user["user_id"]),
        )
        conn.commit()
        cursor.close()
        print(f"Product {product_id} has been removed from the marketplace.")
        return True
    except Error as err:
        conn.rollback()
        print(f"Database error: {err}")
        return False
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Marketplace Browsing & Search Module
# ---------------------------------------------------------------------------
def _print_product_table(rows: list[dict]) -> None:
    """Print available products in a clean tabular CLI format."""
    if not rows:
        print("No matching available products found.")
        return

    print("=" * 62)
    print(f"{'PRODUCT ID':<12} {'PRODUCT NAME':<26} {'PRICE':<10} {'CONDITION':<10}")
    print("=" * 62)
    for row in rows:
        print(
            f"{row['product_id']:<12} "
            f"{truncate_text(row['product_name'], 24):<26} "
            f"₹{row['price']:<9} "
            f"{row['condition_grade']:<10}"
        )
    print("=" * 62)


def browse_products() -> list[dict]:
    """List all AVAILABLE products in the marketplace."""
    print_header("AVAILABLE PRODUCTS", width=62)
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT product_id, product_name, category, price, condition_grade, seller_id
            FROM products
            WHERE status = 'AVAILABLE'
            ORDER BY created_at DESC, product_id DESC
            """
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    _print_product_table(rows)
    return rows


def search_products() -> list[dict]:
    """Search AVAILABLE products by product name or category."""
    print_header("SEARCH PRODUCTS")
    print("1. Search by Product Name")
    print("2. Search by Category")
    print("3. Back")

    choice = input("\nEnter your choice: ").strip()
    if choice == "3":
        return []
    if choice not in ("1", "2"):
        print("Error: Invalid choice.")
        return []

    keyword = prompt_non_empty("Enter search keyword: ")
    like_pattern = f"%{keyword}%"
    column = "product_name" if choice == "1" else "category"

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            f"""
            SELECT product_id, product_name, category, price, condition_grade, seller_id
            FROM products
            WHERE status = 'AVAILABLE' AND {column} LIKE %s
            ORDER BY created_at DESC, product_id DESC
            """,
            (like_pattern,),
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    print()
    _print_product_table(rows)
    return rows


def view_product_details(product_id: str | None = None) -> dict | None:
    """View complete details of an AVAILABLE product without exposing seller contact info."""
    if product_id is None:
        product_id = prompt_non_empty("Enter Product ID: ").upper()

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT product_id, product_name, category, description,
                   price, condition_grade, status, seller_id, created_at
            FROM products
            WHERE product_id = %s
            """,
            (product_id,),
        )
        product = cursor.fetchone()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return None
    finally:
        conn.close()

    if product is None:
        print("Error: Product not found.")
        return None

    if product["status"] != "AVAILABLE":
        print(f"This product ({product_id}) is currently {product['status']} and not available.")
        return None

    print_header(f"PRODUCT DETAILS - {product['product_id']}", width=50)
    print(f"Product ID   : {product['product_id']}")
    print(f"Product Name : {product['product_name']}")
    print(f"Category     : {product['category']}")
    print(f"Description  : {product['description']}")
    print(f"Price        : ₹{product['price']}")
    print(f"Condition    : {product['condition_grade']}")
    print(f"Seller ID    : {product['seller_id']}")
    print(f"Status       : {product['status']}")
    print(f"Listed On    : {product['created_at']}")
    return product


# ---------------------------------------------------------------------------
# Customer Details Request Module (Global 3-Request Limit)
# ---------------------------------------------------------------------------
def _print_quota_status(used_count: int) -> None:
    """Display the buyer's global customer-detail request usage."""
    remaining = max(0, MAX_CUSTOMER_REQUESTS - used_count)
    print(f"\nYou have used {used_count} out of {MAX_CUSTOMER_REQUESTS} customer detail requests.")
    print(f"Remaining requests: {remaining}")


def request_customer_details(current_user: dict, product_id: str | None = None) -> str | None:
    """Request seller contact details for an AVAILABLE product (max 3 globally per buyer)."""
    print_header("REQUEST SELLER CONTACT DETAILS")
    if product_id is None:
        product_id = prompt_non_empty("Enter Product ID: ").upper()

    buyer_id = current_user["user_id"]
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)

        # Lock buyer row to serialize concurrent requests from this buyer
        cursor.execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (buyer_id,))
        if cursor.fetchone() is None:
            print("Error: Buyer account not found.")
            conn.rollback()
            cursor.close()
            return None

        cursor.execute(
            "SELECT product_id, seller_id, product_name, status FROM products WHERE product_id = %s",
            (product_id,),
        )
        product = cursor.fetchone()
        if product is None:
            print("Error: Product not found.")
            conn.rollback()
            cursor.close()
            return None

        if product["status"] != "AVAILABLE":
            print(f"Error: Product {product_id} is {product['status']} and not available.")
            conn.rollback()
            cursor.close()
            return None

        if product["seller_id"] == buyer_id:
            print("Error: You cannot request contact details for your own product.")
            conn.rollback()
            cursor.close()
            return None

        cursor.execute(
            """
            SELECT cr.customer_ref_id, cr.status, u.name AS seller_name, u.email AS seller_email
            FROM customer_requests cr
            JOIN users u ON cr.seller_id = u.user_id
            WHERE cr.product_id = %s AND cr.buyer_id = %s
            """,
            (product_id, buyer_id),
        )
        existing = cursor.fetchone()
        if existing is not None:
            print("\nYou have already submitted a request for this product.")
            print(f"Customer Reference ID : {existing['customer_ref_id']}")
            print(f"Request Status        : {existing['status']}")
            if existing["status"] == "APPROVED":
                print(f"Seller Name           : {existing['seller_name']}")
                print(f"Seller Email          : {existing['seller_email']}")
            conn.rollback()
            cursor.close()
            return existing["customer_ref_id"]

        cursor.execute(
            "SELECT COUNT(*) AS total FROM customer_requests WHERE buyer_id = %s",
            (buyer_id,),
        )
        used_count = cursor.fetchone()["total"]

        if used_count >= MAX_CUSTOMER_REQUESTS:
            print(f"\nYou have reached the maximum limit of {MAX_CUSTOMER_REQUESTS} customer detail requests.")
            print("You cannot request additional customer details.")
            conn.rollback()
            cursor.close()
            return None

        seq_cursor = conn.cursor()
        customer_ref_id = generate_next_id(seq_cursor, "CUST")
        seq_cursor.close()

        cursor.execute(
            """
            INSERT INTO customer_requests (
                customer_ref_id, product_id, buyer_id, seller_id, status
            )
            VALUES (%s, %s, %s, %s, 'PENDING')
            """,
            (customer_ref_id, product_id, buyer_id, product["seller_id"]),
        )
        conn.commit()
        cursor.close()

        new_count = used_count + 1
        print("\nCustomer detail request submitted successfully!")
        print(f"Product ID            : {product_id}")
        print(f"Buyer ID              : {buyer_id}")
        print(f"Seller ID             : {product['seller_id']}")
        print(f"Customer Reference ID : {customer_ref_id}")
        print("Request Status        : PENDING")
        _print_quota_status(new_count)
        return customer_ref_id
    except Error as err:
        conn.rollback()
        print(f"Database error: {err}")
        return None
    finally:
        conn.close()


def view_my_sent_requests(current_user: dict) -> list[dict]:
    """View all customer detail requests made by the logged-in buyer."""
    print_header("MY SENT CONTACT REQUESTS", width=78)
    buyer_id = current_user["user_id"]

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT cr.customer_ref_id, cr.product_id, p.product_name,
                   cr.status, cr.requested_at,
                   u.name AS seller_name, u.email AS seller_email
            FROM customer_requests cr
            JOIN products p ON cr.product_id = p.product_id
            JOIN users u ON cr.seller_id = u.user_id
            WHERE cr.buyer_id = %s
            ORDER BY cr.requested_at DESC, cr.request_id DESC
            """,
            (buyer_id,),
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    if not rows:
        print("You have not made any customer detail requests yet.")
        _print_quota_status(0)
        return []

    print(f"{'REF ID':<11} {'PROD ID':<11} {'PRODUCT':<22} {'STATUS':<10} {'SELLER CONTACT'}")
    print("-" * 78)
    for row in rows:
        contact = (
            f"{row['seller_name']} ({row['seller_email']})"
            if row["status"] == "APPROVED"
            else "(Hidden until approved)"
        )
        print(
            f"{row['customer_ref_id']:<11} "
            f"{row['product_id']:<11} "
            f"{truncate_text(row['product_name'], 20):<22} "
            f"{row['status']:<10} "
            f"{contact}"
        )
    print("-" * 78)
    _print_quota_status(len(rows))
    return rows


def view_incoming_requests(current_user: dict) -> list[dict]:
    """View all customer detail requests received by the logged-in seller."""
    print_header("INCOMING CUSTOMER REQUESTS", width=78)
    seller_id = current_user["user_id"]

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT cr.customer_ref_id, cr.product_id, p.product_name,
                   cr.buyer_id, u.name AS buyer_name, cr.status, cr.requested_at
            FROM customer_requests cr
            JOIN products p ON cr.product_id = p.product_id
            JOIN users u ON cr.buyer_id = u.user_id
            WHERE cr.seller_id = %s
            ORDER BY cr.requested_at DESC, cr.request_id DESC
            """,
            (seller_id,),
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    if not rows:
        print("No customer requests received yet.")
        return []

    print(f"{'REF ID':<11} {'PROD ID':<11} {'PRODUCT':<22} {'BUYER ID':<11} {'BUYER':<12} {'STATUS'}")
    print("-" * 78)
    for row in rows:
        print(
            f"{row['customer_ref_id']:<11} "
            f"{row['product_id']:<11} "
            f"{truncate_text(row['product_name'], 20):<22} "
            f"{row['buyer_id']:<11} "
            f"{truncate_text(row['buyer_name'], 10):<12} "
            f"{row['status']}"
        )
    print("-" * 78)
    return rows


def respond_to_request(
    current_user: dict,
    customer_ref_id: str | None = None,
    decision: str | None = None,
) -> bool:
    """Allow a seller to APPROVE or REJECT a PENDING customer request."""
    if customer_ref_id is None:
        customer_ref_id = prompt_non_empty("Enter Customer Reference ID (e.g., CUST-5001): ").upper()

    if decision is None:
        print("1. Approve Request")
        print("2. Reject Request")
        choice = input("Enter choice (1-2): ").strip()
        if choice == "1":
            decision = "APPROVED"
        elif choice == "2":
            decision = "REJECTED"
        else:
            print("Error: Invalid choice.")
            return False

    if decision not in ("APPROVED", "REJECTED"):
        print("Error: Decision must be APPROVED or REJECTED.")
        return False

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT request_id, seller_id, status FROM customer_requests WHERE customer_ref_id = %s FOR UPDATE",
            (customer_ref_id,),
        )
        req = cursor.fetchone()

        if req is None:
            print("Error: Customer request not found.")
            conn.rollback()
            cursor.close()
            return False

        if req["seller_id"] != current_user["user_id"]:
            print("Error: You can only respond to requests for your own products.")
            conn.rollback()
            cursor.close()
            return False

        if req["status"] != "PENDING":
            print(f"Error: Request {customer_ref_id} is already {req['status']}.")
            conn.rollback()
            cursor.close()
            return False

        cursor.execute(
            "UPDATE customer_requests SET status = %s, responded_at = NOW() WHERE request_id = %s",
            (decision, req["request_id"]),
        )
        conn.commit()
        cursor.close()
        print(f"Request {customer_ref_id} has been {decision}.")
        return True
    except Error as err:
        conn.rollback()
        print(f"Database error: {err}")
        return False
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Purchase Module
# ---------------------------------------------------------------------------
def purchase_product(current_user: dict, product_id: str | None = None) -> str | None:
    """Purchase an AVAILABLE product using a MySQL transaction and row lock."""
    print_header("PURCHASE PRODUCT")
    if product_id is None:
        product_id = prompt_non_empty("Enter Product ID to purchase: ").upper()

    buyer_id = current_user["user_id"]

    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT product_id, seller_id, product_name, price, condition_grade, status
            FROM products
            WHERE product_id = %s
            """,
            (product_id,),
        )
        preview = cursor.fetchone()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return None
    finally:
        conn.close()

    if preview is None:
        print("Error: Product not found.")
        return None

    if preview["status"] != "AVAILABLE":
        print(f"Error: Product {product_id} is {preview['status']} and cannot be purchased.")
        return None

    if preview["seller_id"] == buyer_id:
        print("Error: You cannot purchase your own product.")
        return None

    print(f"\nProduct ID : {preview['product_id']}")
    print(f"Product    : {preview['product_name']}")
    print(f"Condition  : {preview['condition_grade']}")
    print(f"Price      : ₹{preview['price']}")
    print(f"Seller ID  : {preview['seller_id']}")

    if not confirm_action("\nConfirm purchase of this product?"):
        print("Purchase cancelled.")
        return None

    conn = get_db_connection()
    try:
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT product_id, seller_id, product_name, price, status
            FROM products
            WHERE product_id = %s
            FOR UPDATE
            """,
            (product_id,),
        )
        product = cursor.fetchone()

        if product is None or product["status"] != "AVAILABLE":
            print(f"Error: Product {product_id} is no longer available for purchase.")
            conn.rollback()
            cursor.close()
            return None

        if product["seller_id"] == buyer_id:
            print("Error: You cannot purchase your own product.")
            conn.rollback()
            cursor.close()
            return None

        seq_cursor = conn.cursor()
        purchase_id = generate_next_id(seq_cursor, "PUR")
        seq_cursor.close()

        cursor.execute(
            """
            INSERT INTO purchases (purchase_id, product_id, buyer_id, seller_id, purchase_price)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (purchase_id, product["product_id"], buyer_id, product["seller_id"], product["price"]),
        )
        cursor.execute(
            "UPDATE products SET status = 'SOLD' WHERE product_id = %s",
            (product["product_id"],),
        )
        conn.commit()
        cursor.close()

        print_header("PURCHASE SUCCESSFUL")
        print(f"Purchase ID: {purchase_id}")
        print(f"Product ID: {product['product_id']}")
        print(f"Product: {product['product_name']}")
        print(f"Price: ₹{product['price']}")
        print(f"Buyer ID: {buyer_id}")
        print(f"Seller ID: {product['seller_id']}")
        print("\nStatus: SUCCESSFUL")
        print("=" * 40)
        return purchase_id
    except Error as err:
        conn.rollback()
        print(f"Purchase failed and was rolled back: {err}")
        return None
    finally:
        if conn.is_connected():
            conn.close()


def view_my_purchases(current_user: dict) -> list[dict]:
    """Display purchase history for the logged-in buyer."""
    print_header("MY PURCHASES", width=72)
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT pu.purchase_id, pu.product_id, pr.product_name,
                   pu.purchase_price, pu.purchased_at
            FROM purchases pu
            JOIN products pr ON pu.product_id = pr.product_id
            WHERE pu.buyer_id = %s
            ORDER BY pu.purchased_at DESC, pu.purchase_id DESC
            """,
            (current_user["user_id"],),
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    if not rows:
        print("You have not purchased any products yet.")
        return []

    print(f"{'PURCHASE ID':<13} {'PRODUCT ID':<12} {'PRODUCT':<26} {'PRICE':<10}")
    print("-" * 72)
    for row in rows:
        print(
            f"{row['purchase_id']:<13} "
            f"{row['product_id']:<12} "
            f"{truncate_text(row['product_name'], 24):<26} "
            f"₹{row['purchase_price']:<9}"
        )
    print("-" * 72)
    return rows


def view_my_sales(current_user: dict) -> list[dict]:
    """Display sold products history for the logged-in seller."""
    print_header("MY SOLD PRODUCTS", width=74)
    conn = get_db_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT pu.purchase_id, pu.product_id, pr.product_name,
                   pu.buyer_id, pu.purchase_price, pu.purchased_at
            FROM purchases pu
            JOIN products pr ON pu.product_id = pr.product_id
            WHERE pu.seller_id = %s
            ORDER BY pu.purchased_at DESC, pu.purchase_id DESC
            """,
            (current_user["user_id"],),
        )
        rows = cursor.fetchall()
        cursor.close()
    except Error as err:
        print(f"Database error: {err}")
        return []
    finally:
        conn.close()

    if not rows:
        print("None of your listed products have been sold yet.")
        return []

    print(f"{'PURCHASE ID':<13} {'PRODUCT ID':<12} {'PRODUCT':<24} {'BUYER ID':<11} {'PRICE'}")
    print("-" * 74)
    for row in rows:
        print(
            f"{row['purchase_id']:<13} "
            f"{row['product_id']:<12} "
            f"{truncate_text(row['product_name'], 22):<24} "
            f"{row['buyer_id']:<11} "
            f"₹{row['purchase_price']}"
        )
    print("-" * 74)
    return rows


# ---------------------------------------------------------------------------
# CLI Navigation & Entry Point
# ---------------------------------------------------------------------------
def _marketplace_action_menu(current_user: dict) -> None:
    """Sub-menu shown after browsing or searching available products."""
    while True:
        print("\nActions:")
        print("1. View Product Details")
        print("2. Request Seller Contact Details")
        print("3. Purchase a Product")
        print("4. Back to Dashboard")

        choice = input("\nEnter your choice: ").strip()
        if choice == "1":
            view_product_details()
        elif choice == "2":
            request_customer_details(current_user)
        elif choice == "3":
            if purchase_product(current_user):
                return
        elif choice == "4":
            return
        else:
            print("Error: Invalid choice. Please enter 1-4.")


def _my_products_menu(current_user: dict) -> None:
    """Sub-menu for managing a seller's listed products."""
    while True:
        view_my_products(current_user)
        print("\n1. View Product Details")
        print("2. View My Sold Products")
        print("3. Remove a Product Listing")
        print("4. Back to Dashboard")

        choice = input("\nEnter your choice: ").strip()
        if choice == "1":
            view_seller_product_details(current_user)
        elif choice == "2":
            view_my_sales(current_user)
        elif choice == "3":
            remove_product(current_user)
        elif choice == "4":
            return
        else:
            print("Error: Invalid choice. Please enter 1-4.")


def _customer_requests_menu(current_user: dict) -> None:
    """Sub-menu for buyer outgoing requests and seller incoming requests."""
    while True:
        print_header("MY CUSTOMER REQUESTS")
        print("1. View My Sent Contact Requests")
        print("2. View Incoming Customer Requests")
        print("3. Approve or Reject an Incoming Request")
        print("4. Back to Dashboard")

        choice = input("\nEnter your choice: ").strip()
        if choice == "1":
            view_my_sent_requests(current_user)
        elif choice == "2":
            view_incoming_requests(current_user)
        elif choice == "3":
            view_incoming_requests(current_user)
            respond_to_request(current_user)
        elif choice == "4":
            return
        else:
            print("Error: Invalid choice. Please enter 1-4.")


def dashboard_menu(current_user: dict) -> None:
    """Post-authentication main menu for buying and selling."""
    while True:
        print_header("CAMPUS MARKETPLACE")
        print(f"\nWelcome, {current_user['name']}\n")
        print("1. Browse Available Products")
        print("2. Search Products")
        print("3. Sell a Product")
        print("4. My Listed Products")
        print("5. My Customer Requests")
        print("6. My Purchases")
        print("7. Logout")

        choice = input("\nEnter your choice: ").strip()

        if choice == "1":
            rows = browse_products()
            if rows:
                _marketplace_action_menu(current_user)
        elif choice == "2":
            rows = search_products()
            if rows:
                _marketplace_action_menu(current_user)
        elif choice == "3":
            add_product(current_user)
        elif choice == "4":
            _my_products_menu(current_user)
        elif choice == "5":
            _customer_requests_menu(current_user)
        elif choice == "6":
            view_my_purchases(current_user)
        elif choice == "7":
            print(f"\nLogged out. Goodbye, {current_user['name']}!")
            return
        else:
            print("Error: Invalid choice. Please enter a number from 1 to 7.")


def main() -> None:
    """Application entry point with pre-authentication menu."""
    try:
        initialize_database()
    except Error as err:
        print(f"Startup Error: Could not initialize MySQL database: {err}")
        print("Please verify your .env settings and ensure MySQL Server is running.")
        sys.exit(1)

    ok, msg = test_connection(use_database=True)
    if not ok:
        print(f"Startup Error: {msg}")
        sys.exit(1)

    while True:
        print_header("CAMPUS MARKETPLACE")
        print("\n1. Register")
        print("2. Login")
        print("3. Exit")

        choice = input("\nEnter your choice: ").strip()

        if choice == "1":
            register_user()
        elif choice == "2":
            user = login_user()
            if user is not None:
                dashboard_menu(user)
        elif choice == "3":
            print("\nThank you for using Campus Marketplace. Goodbye!")
            break
        else:
            print("Error: Invalid choice. Please enter 1, 2, or 3.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n\nExiting Campus Marketplace. Goodbye!")
    except Error as db_err:
        print(f"\nUnexpected database error: {db_err}")
        sys.exit(1)