# Campus Marketplace (Single-File Version) — Complete Project Documentation

A command-line-based **Campus Marketplace** application built with **Python 3** and **MySQL 8.x** for school/college students to buy and sell products within their campus community.

> **Interactive 3D Diagrams & Motions (Three.js):** Open [3d_architecture.html](./3d_architecture.html) in any web browser to explore interactive 3D architecture, 3D database ER diagrams, and animated data-flow motions powered by **Three.js**.

---

## Table of Contents
1. [Project Overview & Architecture](#1-project-overview--architecture)
2. [Setup & Execution](#2-setup--execution)
3. [Database Schema & Relationships](#3-database-schema--relationships)
4. [Workflow of Every Functionality](#4-workflow-of-every-functionality)
5. [Line-by-Line Code Explanation (`campus_marketplace.py`)](#5-line-by-line-code-explanation-campus_marketplacepy)
6. [Viva Voce Questions & Answers](#6-viva-voce-questions--answers)

---

## 1. Project Overview & Architecture

- **Purpose**: Enables verified students to list used/new campus items for sale, browse and search listings, request seller contact details (capped at 3 global requests per buyer), approve/reject contact requests as a seller, and purchase products safely using MySQL transactions.
- **Technology Stack**:
  - **Language**: Python 3.12 (`campus_marketplace.py`)
  - **Database**: MySQL 8.x (`InnoDB` storage engine, `utf8mb4`)
  - **Libraries**: `mysql-connector-python`, `bcrypt`, `python-dotenv`, Python standard library (`smtplib`, `email`, `secrets`, `getpass`, `re`, `decimal`, `datetime`)
- **Single-File Structure**:
  - `campus_marketplace.py` — Complete 1,596-line application
  - `3d_architecture.html` — Three.js 3D interactive architecture & workflow diagrams
  - `requirements.txt` — Python package dependencies
  - `.env.example` / `.env` — Database & SMTP credentials
  - `.gitignore` — Excludes `.env` and `.venv/`

---

## 2. Setup & Execution

```powershell
cd e:\Shubham-Project\campus_marketplace_single
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python campus_marketplace.py
```

Configure `.env` (copied from `.env.example`) with your MySQL password and Gmail App Password for SMTP before running live OTP registration.

---

## 3. Database Schema & Relationships

`SCHEMA_SQL` creates the `campus_marketplace` database and **6 InnoDB tables**:

1. **`users`**: Stores verified accounts (`user_id` PK e.g. `USER-1001`, `name`, `email` UNIQUE, `password_hash`, `email_verified`, `created_at`).
2. **`products`**: Stores listings (`product_id` PK e.g. `PROD-1001`, `seller_id` FK → `users.user_id`, `product_name`, `category`, `description`, `price` `CHECK (price > 0)`, `condition_grade` ENUM, `status` ENUM `AVAILABLE`/`SOLD`/`REMOVED`, timestamps).
3. **`customer_requests`**: Tracks contact detail requests (`request_id` AUTO_INCREMENT PK, `customer_ref_id` UNIQUE e.g. `CUST-5001`, `product_id` FK, `buyer_id` FK, `seller_id` FK, `status` ENUM `PENDING`/`APPROVED`/`REJECTED`, `UNIQUE(product_id, buyer_id)`).
4. **`purchases`**: Records completed sales (`purchase_id` PK e.g. `PUR-7001`, `product_id` UNIQUE FK, `buyer_id` FK, `seller_id` FK, `purchase_price`, `purchased_at`).
5. **`email_otps`**: Stores OTP challenges (`otp_id` PK, `email`, `otp_hash`, `expires_at`, `attempts`, `is_verified`, `created_at`).
6. **`id_sequences`**: Collision-safe counter table (`prefix` PK: `USER`, `PROD`, `CUST`, `PUR`, `next_number` INT).

---

## 4. Workflow of Every Functionality

### A. Student Registration & OTP Verification
1. User chooses **1. Register** from the pre-auth menu.
2. Enters email → validated with `EMAIL_REGEX` → checked against `users` to block duplicates.
3. `generate_otp()` creates a 6-digit code → `hash_secret()` hashes it with `bcrypt` → saved in `email_otps` with `expires_at = now + 5 minutes`, `attempts = 0`.
4. `send_otp_email()` sends the OTP over SMTP TLS (`587`).
5. User enters OTP (or `R` to resend after 60s cooldown, or `Q` to cancel):
   - Checks expiry (`> 5 min`), attempt count (`>= 3`), and `bcrypt` hash match.
   - Wrong OTP increments `attempts`.
   - Valid OTP marks `is_verified = TRUE`.
6. User enters Full Name and Password (min 8 chars + confirmation) → password hashed with `bcrypt` → `USER-XXXX` generated → row inserted into `users`.

### B. Login & Logout
1. User chooses **2. Login**, enters email & password (`getpass`).
2. Fetches user row, checks `email_verified` and `verify_secret(password, password_hash)`.
3. Opens `dashboard_menu(user)` with personalized `Welcome, [Student Name]`.
4. Choosing **7. Logout** returns from `dashboard_menu()` to the pre-auth menu.

### C. Sell a Product & Manage Seller Listings
1. **Sell a Product (`add_product`)**: Prompts for name, category, description, positive decimal price, and condition (`1-4`). Generates `PROD-XXXX` and inserts with status `AVAILABLE`.
2. **My Listed Products (`_my_products_menu`)**: Lists all seller items (`AVAILABLE`, `SOLD`, `REMOVED`), lets seller view full details (`view_seller_product_details`), view sold items (`view_my_sales`), or soft-remove an `AVAILABLE` item (`remove_product` sets `status = 'REMOVED'` after ownership check and confirmation).

### D. Browse & Search Marketplace
1. **Browse (`browse_products`)**: Queries `WHERE status = 'AVAILABLE'` and prints a clean table (`PRODUCT ID`, `PRODUCT NAME`, `PRICE`, `CONDITION`).
2. **Search (`search_products`)**: Filters `AVAILABLE` products by `product_name LIKE %keyword%` or `category LIKE %keyword%`.
3. **View Details (`view_product_details`)**: Shows full product info and `seller_id`, hiding seller's email.

### E. Customer Contact Request (Global 3-Request Limit)
1. Buyer selects **Request Seller Contact Details (`request_customer_details`)** and enters `Product ID`.
2. Locks buyer's `users` row (`SELECT user_id FROM users WHERE user_id = %s FOR UPDATE`) to prevent race conditions.
3. Validates product is `AVAILABLE` and not owned by the buyer.
4. Checks `customer_requests` for `(product_id, buyer_id)` — if already requested, displays existing `CUST-XXXX` and status without consuming a slot.
5. Counts all requests by this buyer (`PENDING` + `APPROVED` + `REJECTED`); if `>= 3`, blocks the request.
6. Otherwise generates `CUST-XXXX`, inserts `PENDING` row, commits, and prints remaining quota (`X out of 3`).
7. Seller views incoming requests (`view_incoming_requests`) and approves/rejects (`respond_to_request`). Only `APPROVED` requests reveal seller Name and Email in `view_my_sent_requests()`.

### F. Transactional Purchase & History
1. Buyer selects **Purchase a Product (`purchase_product`)** and enters `Product ID`.
2. Previews product details, verifies `AVAILABLE` and `seller_id != buyer_id`, and asks `y/n` confirmation.
3. Starts MySQL transaction (`conn.start_transaction()`) and locks product row (`SELECT ... FROM products WHERE product_id = %s FOR UPDATE`).
4. Re-verifies `AVAILABLE`, generates `PUR-XXXX`, inserts into `purchases`, updates `products.status = 'SOLD'`, and executes `conn.commit()` (or `conn.rollback()` on any error).
5. Buyer views purchases in **6. My Purchases (`view_my_purchases`)**; seller views sales in **My Listed Products → View My Sold Products (`view_my_sales`)**.

---

## 5. Line-by-Line Code Explanation (`campus_marketplace.py`)

| Line Range | Symbol / Section | Detailed Explanation |
| :--- | :--- | :--- |
| **1–25** | Imports & `.env` loading | Imports stdlib (`getpass`, `os`, `re`, `secrets`, `smtplib`, `sys`, `datetime`, `decimal`, `email.message`, `pathlib`) and third-party (`bcrypt`, `mysql.connector`, `dotenv`). Line 24–25 resolves `.env` relative to `__file__` and loads environment variables. |
| **27–36** | Global Constants | Defines `EMAIL_REGEX`, `MIN_PASSWORD_LENGTH = 8`, `OTP_EXPIRY_MINUTES = 5`, `OTP_MAX_ATTEMPTS = 3`, `OTP_RESEND_COOLDOWN_SECONDS = 60`, `PRODUCT_CONDITIONS`, and `MAX_CUSTOMER_REQUESTS = 3`. |
| **38–146** | `SCHEMA_SQL` | Multi-statement DDL creating database `campus_marketplace` and tables `users`, `products`, `customer_requests`, `purchases`, `email_otps`, `id_sequences` with InnoDB, `CHECK` constraints, `UNIQUE` keys, `FOREIGN KEY`s, and seed values (`1001`, `1001`, `5001`, `7001`). |
| **152–163** | `get_db_connection()` | Reads `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` from `os.getenv`, sets `autocommit=False` for explicit transaction control, and returns a MySQL connection. |
| **166–182** | `initialize_database()` | Connects without selecting a DB (`use_database=False`), splits `SCHEMA_SQL` by `;`, executes each DDL statement, commits, and rolls back on error. |
| **185–199** | `test_connection()` | Executes `SELECT VERSION()` to verify MySQL reachability and returns `(True, version_msg)` or `(False, error_msg)`. |
| **202–216** | `generate_next_id()` | Locks the `id_sequences` row for `prefix` using `FOR UPDATE`, reads `next_number`, increments it by 1, and returns `f"{prefix}-{next_num}"`. |
| **222–283** | CLI & Validation Helpers | `print_header()` (222–226), `is_valid_email()` (229–233), `prompt_non_empty()` (236–246), `prompt_password()` via `getpass` (249–251), `prompt_positive_decimal()` using `Decimal` (254–265), `confirm_action()` y/n loop (268–276), `truncate_text()` for table columns (279–283). |
| **289–320** | OTP & Hash Helpers | `generate_otp()` uses `secrets.randbelow(1000000)` formatted to 6 digits (289–291); `hash_secret()` & `verify_secret()` wrap `bcrypt` (294–304); `get_otp_expiry()`, `is_otp_expired()`, `seconds_until_resend()` handle 5-min expiry and 60s cooldown (307–320). |
| **326–376** | `send_otp_email()` | Reads SMTP env vars, builds `EmailMessage`, connects with `smtplib.SMTP(..., timeout=15)`, upgrades via `starttls()`, authenticates with `login()`, and sends email with exception handling. |
| **382–423** | `_email_exists()` & `_create_and_send_otp()` | Checks `users` for duplicate email (382–392); generates OTP, stores its `bcrypt` hash in `email_otps`, and calls `send_otp_email()` (395–423). |
| **426–508** | `_verify_otp_challenge()` | Interactive loop supporting `Q` (cancel), `R` (resend after 60s cooldown), expiry check, max-3 attempts check, `bcrypt` OTP check, and `attempts` increment in MySQL. |
| **511–569** | `register_user()` | Orchestrates email validation → duplicate check → OTP send/verify → full name + password confirmation → `USER-XXXX` generation → `INSERT INTO users`. |
| **572–611** | `login_user()` | Prompts email & password, queries `users`, verifies `email_verified` and `bcrypt` password hash, returns `{"user_id", "name", "email"}` or `None`. |
| **617–678** | `_prompt_condition()` & `add_product()` | Prompts numbered condition `1–4` (617–626); collects product fields, generates `PROD-XXXX`, inserts into `products` with `AVAILABLE` status, and prints summary (629–678). |
| **681–719** | `view_my_products()` | Queries `products WHERE seller_id = %s` ordered newest first and prints a formatted status table. |
| **722–760** | `view_seller_product_details()` | Queries `products WHERE product_id = %s AND seller_id = %s` so only the owner can inspect their listing details. |
| **763–815** | `remove_product()` | Verifies product exists, `seller_id` matches current user, status is not `SOLD` or `REMOVED`, asks confirmation, and updates `status = 'REMOVED'`. |
| **821–952** | Marketplace Module | `_print_product_table()` formats public listings (821–837); `browse_products()` lists `AVAILABLE` items (840–863); `search_products()` searches `AVAILABLE` items by name or category using parameterized `LIKE` (866–906); `view_product_details()` shows full details of an `AVAILABLE` item without seller email (909–952). |
| **958–1071** | `request_customer_details()` | `_print_quota_status()` prints `used/3` and remaining count (958–962). `request_customer_details()` locks buyer row (`FOR UPDATE`), checks product availability & non-ownership, prevents duplicate `(product_id, buyer_id)` requests, enforces `COUNT(*) < 3`, generates `CUST-XXXX`, inserts `PENDING` row, and commits (965–1071). |
| **1074–1240** | Request Views & Approval | `view_my_sent_requests()` lists buyer's requests and reveals seller Name/Email only when `status == 'APPROVED'` (1074–1125); `view_incoming_requests()` lists requests for seller's products (1128–1172); `respond_to_request()` locks request row `FOR UPDATE`, checks ownership & `PENDING` status, and updates to `APPROVED` or `REJECTED` (1175–1240). |
| **1246–1357** | `purchase_product()` | Previews `AVAILABLE` product and confirms `y/n`, then calls `conn.start_transaction()`, locks product with `SELECT ... FOR UPDATE`, re-checks `AVAILABLE` & non-ownership, generates `PUR-XXXX`, inserts `purchases`, sets `products.status = 'SOLD'`, commits, and rolls back on any `Error`. |
| **1360–1442** | Purchase & Sales History | `view_my_purchases()` joins `purchases` with `products` for buyer history (1360–1399); `view_my_sales()` joins `purchases` with `products` for seller sold-items history (1402–1442). |
| **1448–1596** | CLI Menus & Entry Point | `_marketplace_action_menu()` (1448–1468), `_my_products_menu()` (1471–1490), `_customer_requests_menu()` (1493–1513), `dashboard_menu()` (1516–1551), `main()` initializing DB and running pre-auth menu (1554–1586), and `__main__` guard handling `KeyboardInterrupt`/`EOFError` (1589–1596). |

---

## 6. Viva Voce Questions & Answers

### Section A: Python & Application Design
1. **Why did you use `secrets.randbelow()` instead of `random.randint()` for OTP generation?**
   - `random` uses a deterministic PRNG (Mersenne Twister) suitable only for simulations, whereas `secrets` uses the OS's cryptographically secure random number generator, making OTPs unpredictable.
2. **Why is `Decimal` used for prices instead of `float`?**
   - Binary `float` cannot represent decimal fractions like `0.10` or `250.50` exactly, causing rounding errors in financial values. `Decimal` with `quantize(Decimal("0.01"))` preserves exact paisa/cent precision and matches MySQL `DECIMAL(10, 2)`.
3. **Why use `getpass.getpass()` for password input?**
   - It hides typed characters in the terminal so passwords are not visible over the shoulder or left in terminal scrollback.
4. **Why are credentials stored in `.env` and loaded with `python-dotenv`?**
   - To keep secrets (DB password, SMTP App Password) out of source code and GitHub (`.gitignore` excludes `.env`, while `.env.example` documents required keys).

### Section B: Security & Authentication
5. **Why do you hash both passwords AND OTPs using `bcrypt`?**
   - If the database is leaked, attackers cannot read plain-text passwords or active 6-digit OTPs. `bcrypt` also adds a unique salt per hash and is intentionally slow to resist brute-force attacks.
6. **How do you prevent SQL Injection?**
   - All SQL queries use parameterized placeholders (`%s`) passed as tuples to `cursor.execute(query, params)`, so user input is never interpolated into SQL strings.
7. **How does the registration flow prevent unverified accounts?**
   - The `users` row is inserted **only after** `_verify_otp_challenge()` returns `True`. Before verification, only a temporary challenge row exists in `email_otps`.
8. **What happens if a user enters 3 wrong OTPs or waits more than 5 minutes?**
   - `email_otps.attempts` is incremented on each wrong entry; at `3`, or when `datetime.now() > expires_at`, verification is blocked until the user requests a new OTP (`R`) after the 60-second cooldown.

### Section C: MySQL, Schema & ID Generation
9. **Why use the `InnoDB` storage engine instead of `MyISAM`?**
   - `InnoDB` supports ACID transactions (`START TRANSACTION`, `COMMIT`, `ROLLBACK`), row-level locking (`FOR UPDATE`), and foreign key constraints, all of which are required for safe purchases and request limits.
10. **How do you generate readable IDs like `USER-1001` and `PUR-7001` without race-condition collisions?**
    - Using the `id_sequences` table with `SELECT next_number FROM id_sequences WHERE prefix = %s FOR UPDATE` inside a transaction. The row lock serializes concurrent ID generation.
11. **Why do you soft-delete products (`status = 'REMOVED'`) instead of `DELETE FROM products`?**
    - Historical `purchases` and `customer_requests` reference `products(product_id)` via `ON DELETE RESTRICT` foreign keys. Soft deletion preserves referential integrity and audit history while hiding the item from public listings.

### Section D: Concurrency, Transactions & Business Rules
12. **How do you prevent two buyers from purchasing the same product at the exact same time?**
    - `purchase_product()` runs inside `conn.start_transaction()` and executes `SELECT ... FROM products WHERE product_id = %s FOR UPDATE`. The second buyer's transaction blocks until the first commits, then sees `status = 'SOLD'` and aborts. Additionally, `purchases.product_id` has a `UNIQUE` constraint at the database level.
13. **What happens if an error occurs after inserting into `purchases` but before updating `products`?**
    - The `except Error:` block calls `conn.rollback()`, undoing both the `purchases` insert and any sequence increment, leaving the product `AVAILABLE`.
14. **How is the global 3-request limit enforced against concurrent requests?**
    - `request_customer_details()` locks the buyer's `users` row with `SELECT user_id FROM users WHERE user_id = %s FOR UPDATE` before running `SELECT COUNT(*) FROM customer_requests WHERE buyer_id = %s`, serializing all concurrent requests from that buyer.
15. **Do rejected or duplicate requests affect the 3-request limit?**
    - Rejected requests (`status = 'REJECTED'`) still count toward the limit of 3. Duplicate requests for the same `(product_id, buyer_id)` are blocked by `UNIQUE KEY uq_customer_requests_product_buyer` and by an early check, so viewing or re-requesting the same product does not consume another slot.
