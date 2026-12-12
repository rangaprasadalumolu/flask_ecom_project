
import sqlite3

DB_NAME = "ecom.db"


def initialize_database():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    # User Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_data (
            user TEXT PRIMARY KEY,
            pin TEXT NOT NULL,
            profile_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL
        )
    """)

    # Products Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS products (
            sl_no INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT UNIQUE NOT NULL,
            product TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            quantity INTEGER NOT NULL,
            product_details TEXT,
            image TEXT,
            product_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Product Images Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS product_images (
            image_id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL,
            image_path TEXT NOT NULL,
            FOREIGN KEY(product_id)
                REFERENCES products(product_id)
        )
    """)

    # Orders Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            sl_no INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT NOT NULL,
            profile_name TEXT NOT NULL,
            product_id TEXT NOT NULL,
            price REAL NOT NULL,
            user_email TEXT NOT NULL,
            product_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            address TEXT NOT NULL,
            payment_id TEXT NOT NULL,
            order_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'Placed'
        )
    """)

    # Safely add status column to older databases
    cursor.execute("PRAGMA table_info(orders)")
    order_columns = [row[1] for row in cursor.fetchall()]

    if "status" not in order_columns:
        cursor.execute("""
            ALTER TABLE orders
            ADD COLUMN status TEXT DEFAULT 'Placed'
        """)

    # PayU Transactions Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS payu_transactions (
            txnid TEXT PRIMARY KEY,
            profile_name TEXT NOT NULL,
            user_email TEXT NOT NULL,
            amount TEXT NOT NULL,
            items_json TEXT NOT NULL,
            address_json TEXT NOT NULL,
            payment_id TEXT UNIQUE,
            payment_status TEXT DEFAULT 'PENDING',
            order_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()

    print("Database and tables initialized successfully.")


if __name__ == "__main__":
    initialize_database()
