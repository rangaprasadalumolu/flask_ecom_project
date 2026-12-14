
import os
import sqlite3
import uuid
import random
import string
import datetime
import logging
import shutil
import threading

from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta

import razorpay
from dotenv import load_dotenv
from flask import (
    Flask,
    request,
    redirect,
    url_for,
    render_template,
    session,
    flash,
)
from flask_bcrypt import Bcrypt
from flask_mail import Mail, Message
from werkzeug.utils import secure_filename


# =========================================================
# ENVIRONMENT CONFIGURATION
# =========================================================

load_dotenv(override=True)

ecom = Flask(__name__)

ecom.secret_key = os.getenv(
    "SECRET_KEY",
    "dev-only-change-this-secret-key"
)

ecom.permanent_session_lifetime = timedelta(days=7)

# Secure session cookies when deployed on Render/HTTPS.
ecom.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")),
)


# =========================================================
# RAZORPAY CONFIGURATION
# =========================================================

RAZORPAY_KEY_ID = os.getenv(
    "RAZORPAY_KEY_ID", ""
).strip()

RAZORPAY_KEY_SECRET = os.getenv(
    "RAZORPAY_KEY_SECRET", ""
).strip()

razorpay_client = None

if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    razorpay_client = razorpay.Client(
        auth=(
            RAZORPAY_KEY_ID,
            RAZORPAY_KEY_SECRET
        )
    )


# =========================================================
# LOGGING
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)


# =========================================================
# DATABASE CONFIGURATION
# =========================================================

# Local development:
#     ecom.db
#
# Render Persistent Disk:
#     Set DATABASE_PATH=/var/data/ecom.db
#
# IMPORTANT:
# The Render disk must be mounted at /var/data.

DATABASE_PATH = os.getenv(
    "DATABASE_PATH",
    "ecom.db"
)

database_folder = os.path.dirname(
    os.path.abspath(DATABASE_PATH)
)

os.makedirs(database_folder, exist_ok=True)


connect_db = sqlite3.connect(
    DATABASE_PATH,
    check_same_thread=False,
    timeout=30
)

connect_db.execute("PRAGMA foreign_keys = ON")
connect_db.execute("PRAGMA busy_timeout = 30000")

# WAL improves SQLite read/write behavior.
connect_db.execute("PRAGMA journal_mode = WAL")

cursor = connect_db.cursor()


# Protect the shared connection and cursor from concurrent
# requests inside the same Flask process.
database_lock = threading.RLock()


@ecom.before_request
def acquire_database_lock():
    database_lock.acquire()


@ecom.after_request
def release_database_lock(response):
    database_lock.release()
    return response


# =========================================================
# CART TABLE
# =========================================================

connect_db.execute("""
    CREATE TABLE IF NOT EXISTS cart_items (
        username TEXT NOT NULL,
        product_id TEXT NOT NULL,
        quantity INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY (username, product_id)
    )
""")

connect_db.commit()


# =========================================================
# CART FUNCTIONS
# =========================================================

def get_user_cart():
    """Retrieve the logged-in user's cart from SQLite."""

    username = session.get("username")

    if not username:
        return {}

    cursor.execute("""
        SELECT product_id, quantity
        FROM cart_items
        WHERE username = ?
    """, (username,))

    return {
        str(row[0]): int(row[1])
        for row in cursor.fetchall()
    }


def set_cart_item(username, product_id, quantity):
    """Save, update or remove a user's cart item."""

    if quantity <= 0:

        cursor.execute("""
            DELETE FROM cart_items
            WHERE username = ?
            AND product_id = ?
        """, (
            username,
            product_id
        ))

    else:

        cursor.execute("""
            INSERT INTO cart_items
            (
                username,
                product_id,
                quantity
            )
            VALUES (?, ?, ?)

            ON CONFLICT(username, product_id)
            DO UPDATE SET quantity = excluded.quantity
        """, (
            username,
            product_id,
            quantity
        ))

    connect_db.commit()


# =========================================================
# PASSWORD AND ADMIN CONFIGURATION
# =========================================================

bcrypt = Bcrypt(ecom)

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")

ADMIN_PASSWORD_HASH = (
    bcrypt.generate_password_hash(
        ADMIN_PASSWORD
    ).decode("utf-8")
    if ADMIN_PASSWORD else None
)


# =========================================================
# CART COUNT FOR ALL TEMPLATES
# =========================================================

@ecom.context_processor
def inject_cart_count():

    username = session.get("username")

    if not username:
        return {
            "cart_count": 0
        }

    cursor.execute("""
        SELECT COALESCE(SUM(quantity), 0)
        FROM cart_items
        WHERE username = ?
    """, (username,))

    count = cursor.fetchone()[0]

    return {
        "cart_count": count or 0
    }


# =========================================================
# EMAIL CONFIGURATION
# =========================================================

ecom.config["MAIL_SERVER"] = "smtp.gmail.com"
ecom.config["MAIL_PORT"] = 587
ecom.config["MAIL_USE_TLS"] = True
ecom.config["MAIL_USE_SSL"] = False

ecom.config["MAIL_USERNAME"] = os.getenv(
    "MAIL_USERNAME"
)

ecom.config["MAIL_PASSWORD"] = os.getenv(
    "MAIL_PASSWORD"
)

ecom.config["MAIL_DEFAULT_SENDER"] = os.getenv(
    "MAIL_USERNAME"
)

mail = Mail(ecom)


# =========================================================
# HELPER FUNCTIONS
# =========================================================

ALLOWED_EXTENSIONS = {
    "png",
    "jpg",
    "jpeg",
    "webp"
}


def allowed_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_EXTENSIONS
    )


def generate_product_id():

    date_part = datetime.datetime.now().strftime(
        "%Y%m%d"
    )

    random_part = "".join(
        random.choices(
            string.ascii_uppercase + string.digits,
            k=6
        )
    )

    return f"PRD_{date_part}_{random_part}"


def generate_order_id():

    date_part = datetime.datetime.now().strftime(
        "%Y%m%d%H%M"
    )

    random_part = "".join(
        random.choices(
            string.ascii_uppercase + string.digits,
            k=4
        )
    )

    return f"ORD_{date_part}_{random_part}"


def get_product_image(product_id):

    folder_path = os.path.join(
        "static",
        "images",
        product_id
    )

    if os.path.exists(folder_path):

        files = sorted([
            f for f in os.listdir(folder_path)
            if f.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp")
            )
        ])

        if files:
            return f"images/{product_id}/{files[0]}"

    return "images/default.png"


# =========================================================
# HOME
# =========================================================

@ecom.route("/")
def home():

    if "name" in session:
        return redirect(
            url_for("admin_dashboard")
        )

    if "profile_name" in session:
        return redirect(
            url_for("user_dashboard")
        )

    return render_template("welcome.html")



# =========================================================
# ADMIN DASHBOARD
# =========================================================

@ecom.route("/admin_dashboard")
def admin_dashboard():

    if "name" not in session:
        return redirect(
            url_for("admin_login")
        )

    try:

        cursor.execute("""
            SELECT
                sl_no,
                product_id,
                product,
                category,
                price,
                quantity,
                product_details,
                product_date,
                image
            FROM products
            ORDER BY sl_no DESC
        """)

        rows = cursor.fetchall()

        products = []

        for row in rows:

            product_id = row[1]

            # Use database image if available.
            # Otherwise, find an image from the product folder.
            image = row[8] or get_product_image(product_id)

            products.append({

                "sl_no": row[0],

                "product_id": row[1],

                "product": row[2],

                "category": row[3],

                "price": row[4],

                "quantity": row[5],

                "product_details": row[6],

                "product_date": row[7],

                "image": image

            })

        return render_template(
            "admin_dashboard.html",
            products=products,
            name=session["name"]
        )

    except Exception:

        logging.exception(
            "Admin dashboard loading failed."
        )

        return "Unable to load admin dashboard. Check server logs.", 500



# =========================================================
# USER REGISTRATION
# =========================================================

@ecom.route("/user_register", methods=["GET", "POST"])
def user_register():

    if request.method == "POST":

        username = request.form.get(
            "u_n", ""
        ).strip()

        password = request.form.get(
            "pn", ""
        ).strip()

        profile_name = request.form.get(
            "pf_n", ""
        ).strip()

        email = request.form.get(
            "eml", ""
        ).strip().lower()

        if not all([
            username,
            password,
            profile_name,
            email
        ]):

            return render_template(
                "user_register.html",
                msg="All fields are required."
            )

        cursor.execute(
            "SELECT 1 FROM user_data WHERE user=?",
            (username,)
        )

        if cursor.fetchone():

            return render_template(
                "user_register.html",
                msg="Username already exists."
            )

        cursor.execute(
            "SELECT 1 FROM user_data WHERE email=?",
            (email,)
        )

        if cursor.fetchone():

            return render_template(
                "user_register.html",
                msg="Email already exists."
            )

        hashed_password = (
            bcrypt.generate_password_hash(
                password
            ).decode("utf-8")
        )

        try:

            cursor.execute("""
                INSERT INTO user_data
                (
                    user,
                    pin,
                    profile_name,
                    email
                )
                VALUES (?, ?, ?, ?)
            """, (
                username,
                hashed_password,
                profile_name,
                email
            ))

            connect_db.commit()

        except sqlite3.IntegrityError:

            connect_db.rollback()

            return render_template(
                "user_register.html",
                msg="Username or email already exists."
            )

        return render_template(
            "user_form.html",
            msg1="Registration successful. Please login."
        )

    return render_template("user_register.html")


# =========================================================
# USER LOGIN
# =========================================================

@ecom.route("/user_login", methods=["GET", "POST"])
def user_login():

    if "name" in session:
        return redirect(
            url_for("admin_dashboard")
        )

    if "profile_name" in session:
        return redirect(
            url_for("user_dashboard")
        )

    if request.method == "POST":

        username = request.form.get(
            "user_name", ""
        ).strip()

        password = request.form.get(
            "user_password", ""
        ).strip()

        if not username or not password:

            return render_template(
                "user_form.html",
                msg="Please enter username and password."
            )

        cursor.execute("""
            SELECT
                pin,
                profile_name,
                email
            FROM user_data
            WHERE user = ?
        """, (username,))

        user = cursor.fetchone()

        if user is None:

            return render_template(
                "user_form.html",
                msg="User not registered. Please Sign Up."
            )

        stored_password = user[0]

        if bcrypt.check_password_hash(
            stored_password,
            password
        ):

            # Clear old session data before login.
            session.clear()

            session.permanent = True

            session["username"] = username
            session["profile_name"] = user[1]
            session["email"] = user[2]

            return redirect(
                url_for("user_dashboard")
            )

        return render_template(
            "user_form.html",
            msg="Incorrect password."
        )

    return render_template("user_form.html")


# =========================================================
# USER DASHBOARD
# =========================================================

@ecom.route("/user_dashboard")
def user_dashboard():

    if "profile_name" not in session:
        return redirect(
            url_for("user_login")
        )

    search = request.args.get(
        "search", ""
    ).strip()

    category = request.args.get(
        "category", ""
    ).strip()

    query = """
        SELECT
            product_id,
            product,
            category,
            price,
            quantity
        FROM products
        WHERE 1=1
    """

    values = []

    if search:

        query += " AND product LIKE ?"

        values.append(
            f"%{search}%"
        )

    if category:

        query += " AND category=?"

        values.append(category)

    query += " ORDER BY sl_no DESC"

    cursor.execute(query, values)

    rows = cursor.fetchall()

    products = []

    for row in rows:

        product_id = row[0]

        image = get_product_image(product_id)

        products.append({

            "product_id": row[0],

            "product": row[1],

            "category": row[2],

            "price": row[3],

            "quantity": row[4],

            "image": image

        })

    cursor.execute("""
        SELECT DISTINCT category
        FROM products
        ORDER BY category
    """)

    categories = [
        x[0] for x in cursor.fetchall()
    ]

    return render_template(
        "user_dashboard.html",
        products=products,
        categories=categories,
        name=session["profile_name"]
    )


# =========================================================
# ADMIN LOGIN
# =========================================================

@ecom.route("/admin_login", methods=["GET", "POST"])
def admin_login():

    if "profile_name" in session:
        return redirect(
            url_for("user_dashboard")
        )

    if "name" in session:
        return redirect(
            url_for("admin_dashboard")
        )

    if request.method == "POST":

        username = request.form.get(
            "admin_name", ""
        ).strip()

        password = request.form.get(
            "admin_password", ""
        ).strip()

        if (
            not ADMIN_USERNAME
            or not ADMIN_PASSWORD_HASH
            or username != ADMIN_USERNAME
        ):

            return render_template(
                "admin_form.html",
                note="Admin login is not configured or username is invalid."
            )

        if not bcrypt.check_password_hash(
            ADMIN_PASSWORD_HASH,
            password
        ):

            return render_template(
                "admin_form.html",
                note="Invalid password."
            )

        session.clear()

        session.permanent = True

        session["name"] = ADMIN_USERNAME

        return redirect(
            url_for("admin_dashboard")
        )

    return render_template("admin_form.html")


# =========================================================
# LOGOUT
# =========================================================

@ecom.route("/logout")
def logout():

    session.clear()

    return redirect(
        url_for("home")
    )


# =========================================================
# ADD PRODUCT
# =========================================================

@ecom.route("/add_details_form", methods=["GET", "POST"])
def add_details_form():

    if "name" not in session:
        return redirect(
            url_for("admin_login")
        )

    if request.method == "POST":

        product_name = request.form.get(
            "name", ""
        ).strip()

        category = request.form.get(
            "category", ""
        ).strip()

        details = request.form.get(
            "details", ""
        ).strip()

        try:

            price = Decimal(
                request.form.get("price", "")
            )

        except Exception:

            return render_template(
                "add_product_details.html",
                msg="Please enter a valid price."
            )

        try:

            quantity = int(
                request.form.get("quantity", "")
            )

        except (TypeError, ValueError):

            return render_template(
                "add_product_details.html",
                msg="Please enter a valid quantity."
            )

        if not product_name or not category or not details:

            return render_template(
                "add_product_details.html",
                msg="All fields are required."
            )

        if not price.is_finite() or price <= 0:

            return render_template(
                "add_product_details.html",
                msg="Price must be greater than zero."
            )

        if quantity < 0:

            return render_template(
                "add_product_details.html",
                msg="Quantity cannot be negative."
            )

        product_id = generate_product_id()

        folder_path = os.path.join(
            "static",
            "images",
            product_id
        )

        os.makedirs(
            folder_path,
            exist_ok=True
        )

        images = request.files.getlist("images[]")

        thumbnail = None

        for image in images:

            if image.filename == "":
                continue

            if not allowed_file(image.filename):
                continue

            filename = secure_filename(
                image.filename
            )

            unique_filename = (
                str(uuid.uuid4())
                + "_"
                + filename
            )

            save_path = os.path.join(
                folder_path,
                unique_filename
            )

            image.save(save_path)

            image_path = os.path.join(
                "images",
                product_id,
                unique_filename
            ).replace("\\", "/")

            if thumbnail is None:
                thumbnail = image_path

            cursor.execute("""
                INSERT INTO product_images
                (
                    product_id,
                    image_path
                )
                VALUES (?, ?)
            """, (
                product_id,
                image_path
            ))

        cursor.execute("""
            INSERT INTO products
            (
                product_id,
                product,
                category,
                price,
                quantity,
                product_details,
                image
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            product_id,
            product_name,
            category,
            float(price),
            quantity,
            details,
            thumbnail
        ))

        connect_db.commit()

        return redirect(
            url_for("admin_dashboard")
        )

    return render_template("add_product_details.html")


# =========================================================
# UPDATE PRODUCT
# =========================================================

@ecom.route("/update_product/<product_id>", methods=["GET", "POST"])
def update_product_form(product_id):

    if "name" not in session:
        return redirect(
            url_for("admin_login")
        )

    cursor.execute(
        "SELECT * FROM products WHERE product_id=?",
        (product_id,)
    )

    row = cursor.fetchone()

    if row is None:
        return render_template("404.html"), 404

    product = {
        "sl_no": row[0],
        "product_id": row[1],
        "product": row[2],
        "category": row[3],
        "price": row[4],
        "quantity": row[5],
        "product_details": row[6],
        "product_date": row[7]
    }

    image_folder = os.path.join(
        "static",
        "images",
        product_id
    )

    images = []

    if os.path.exists(image_folder):

        images = sorted([
            f for f in os.listdir(image_folder)
            if f.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp")
            )
        ])

    if request.method == "POST":

        product_name = request.form.get(
            "name", ""
        ).strip()

        category = request.form.get(
            "category", ""
        ).strip()

        details = request.form.get(
            "details", ""
        ).strip()

        try:

            price = Decimal(
                request.form.get("price", "")
            )

        except Exception:

            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Enter a valid price."
            )

        try:

            quantity = int(
                request.form.get("quantity", "")
            )

        except (TypeError, ValueError):

            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Enter a valid quantity."
            )

        if not product_name or not category or not details:

            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="All fields are required."
            )

        if not price.is_finite() or price <= 0:

            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Price must be greater than zero."
            )

        if quantity < 0:

            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Quantity cannot be negative."
            )

        cursor.execute("""
            UPDATE products
            SET
                product=?,
                category=?,
                price=?,
                quantity=?,
                product_details=?
            WHERE product_id=?
        """, (
            product_name,
            category,
            float(price),
            quantity,
            details,
            product_id
        ))

        connect_db.commit()

        # Delete selected images.
        delete_images = request.form.getlist(
            "delete_images"
        )

        for img in delete_images:

            # Only allow deleting a filename, not a path.
            safe_img = os.path.basename(img)

            img_path = os.path.join(
                image_folder,
                safe_img
            )

            if os.path.isfile(img_path):
                os.remove(img_path)

        # Upload new images.
        new_images = request.files.getlist(
            "new_images"
        )

        os.makedirs(
            image_folder,
            exist_ok=True
        )

        for image in new_images:

            if image.filename == "":
                continue

            if not allowed_file(image.filename):
                continue

            filename = secure_filename(
                image.filename
            )

            unique_filename = (
                str(uuid.uuid4())
                + "_"
                + filename
            )

            image.save(
                os.path.join(
                    image_folder,
                    unique_filename
                )
            )

        # Update thumbnail.
        thumbnail = None

        if os.path.exists(image_folder):

            image_files = sorted([
                f for f in os.listdir(image_folder)
                if f.lower().endswith(
                    (".jpg", ".jpeg", ".png", ".webp")
                )
            ])

            if image_files:

                thumbnail = os.path.join(
                    "images",
                    product_id,
                    image_files[0]
                ).replace("\\", "/")

        cursor.execute("""
            UPDATE products
            SET image=?
            WHERE product_id=?
        """, (
            thumbnail,
            product_id
        ))

        connect_db.commit()

        return redirect(
            url_for("admin_dashboard")
        )

    return render_template(
        "update_product.html",
        product=product,
        images=images
    )


# =========================================================
# DELETE PRODUCT
# =========================================================

@ecom.route("/delete_product/<product_id>", methods=["POST"])
def delete_product(product_id):

    if "name" not in session:
        return redirect(
            url_for("admin_login")
        )

    cursor.execute(
        "SELECT product_id FROM products WHERE product_id=?",
        (product_id,)
    )

    product = cursor.fetchone()

    if product is None:
        return render_template("404.html"), 404

    cursor.execute(
        "DELETE FROM products WHERE product_id=?",
        (product_id,)
    )

    # Remove this product from all carts.
    cursor.execute(
        "DELETE FROM cart_items WHERE product_id=?",
        (product_id,)
    )

    connect_db.commit()

    folder_path = os.path.join(
        "static",
        "images",
        product_id
    )

    if os.path.exists(folder_path):
        shutil.rmtree(folder_path)

    return redirect(
        url_for("admin_dashboard")
    )


# =========================================================
# ADD TO CART
# =========================================================

@ecom.route("/add_to_cart", methods=["POST"])
def add_to_cart():

    if "username" not in session:
        return redirect(
            url_for("user_login")
        )

    product_id = str(
        request.form.get("product_id", "")
    ).strip()

    if not product_id:
        return redirect(
            url_for("user_dashboard")
        )

    cursor.execute("""
        SELECT product, quantity
        FROM products
        WHERE product_id=?
    """, (product_id,))

    product = cursor.fetchone()

    if product is None:
        return render_template("404.html"), 404

    product_name = product[0]
    available_quantity = int(product[1])

    cart = get_user_cart()

    current_quantity = cart.get(
        product_id,
        0
    )

    if available_quantity <= 0:

        flash(
            f"{product_name} is out of stock.",
            "warning"
        )

        return redirect(
            url_for("user_dashboard")
        )

    if current_quantity >= available_quantity:

        flash(
            f"Only {available_quantity} item(s) available.",
            "warning"
        )

        return redirect(
            url_for("user_dashboard")
        )

    set_cart_item(
        session["username"],
        product_id,
        current_quantity + 1
    )

    flash(
        f"{product_name} added to cart.",
        "success"
    )

    return redirect(
        url_for("view_cart")
    )


# =========================================================
# VIEW CART
# =========================================================

@ecom.route("/cart")
def view_cart():

    if "username" not in session:
        return redirect(
            url_for("user_login")
        )

    cart = get_user_cart()

    cart_items = []
    total_price = 0

    for product_id, qty in list(cart.items()):

        cursor.execute("""
            SELECT
                product_id,
                product,
                price,
                quantity
            FROM products
            WHERE product_id=?
        """, (product_id,))

        product = cursor.fetchone()

        if product is None:

            set_cart_item(
                session["username"],
                product_id,
                0
            )

            continue

        available_quantity = int(product[3])

        if available_quantity <= 0:

            set_cart_item(
                session["username"],
                product_id,
                0
            )

            continue

        if qty > available_quantity:

            qty = available_quantity

            set_cart_item(
                session["username"],
                product_id,
                qty
            )

        item_total = float(product[2]) * qty

        total_price += item_total

        cart_items.append({

            "id": product[0],

            "name": product[1],

            "price": product[2],

            "quantity": qty,

            "total": item_total,

            "image": get_product_image(
                product[0]
            )

        })

    return render_template(
        "cart.html",
        cart_items=cart_items,
        total_price=total_price
    )


# =========================================================
# INCREASE CART QUANTITY
# =========================================================

@ecom.route("/increase_quantity/<product_id>")
def increase_quantity(product_id):

    if "username" not in session:
        return redirect(
            url_for("user_login")
        )

    username = session["username"]

    cart = get_user_cart()

    cursor.execute("""
        SELECT quantity
        FROM products
        WHERE product_id=?
    """, (product_id,))

    product = cursor.fetchone()

    if product is None:
        return redirect(
            url_for("view_cart")
        )

    stock = int(product[0])

    current_quantity = cart.get(
        product_id,
        0
    )

    if current_quantity < stock:

        set_cart_item(
            username,
            product_id,
            current_quantity + 1
        )

    else:

        flash(
            "Maximum available stock reached.",
            "warning"
        )

    return redirect(
        url_for("view_cart")
    )


# =========================================================
# DECREASE CART QUANTITY
# =========================================================

@ecom.route("/decrease_quantity/<product_id>")
def decrease_quantity(product_id):

    if "username" not in session:
        return redirect(
            url_for("user_login")
        )

    username = session["username"]

    cart = get_user_cart()

    current_quantity = cart.get(
        product_id,
        0
    )

    if current_quantity > 1:

        set_cart_item(
            username,
            product_id,
            current_quantity - 1
        )

    elif current_quantity == 1:

        set_cart_item(
            username,
            product_id,
            0
        )

    return redirect(
        url_for("view_cart")
    )


# =========================================================
# REMOVE CART ITEM
# =========================================================

@ecom.route("/remove_from_cart/<product_id>")
def remove_from_cart(product_id):

    if "username" not in session:
        return redirect(
            url_for("user_login")
        )

    set_cart_item(
        session["username"],
        product_id,
        0
    )

    flash(
        "Product removed from cart.",
        "success"
    )

    return redirect(
        url_for("view_cart")
    )


# =========================================================
# EMPTY CART
# =========================================================

@ecom.route("/empty_cart")
def empty_cart():

    if "username" not in session:
        return redirect(
            url_for("user_login")
        )

    cursor.execute("""
        DELETE FROM cart_items
        WHERE username=?
    """, (
        session["username"],
    ))

    connect_db.commit()

    flash(
        "Your cart is now empty.",
        "success"
    )

    return redirect(
        url_for("view_cart")
    )


# =========================================================
# CHECKOUT HELPERS
# =========================================================

def _clear_pending_payment_session():

    for key in (
        "items_to_purchase",
        "razorpay_order_id",
        "razorpay_expected_amount_paise",
        "razorpay_amount_display",
        "checkout_is_buy_now",
    ):

        session.pop(key, None)


def _get_checkout_items():

    cart = get_user_cart()

    buy_now_id = (
        request.form.get("product_id")
        or request.args.get("product_id")
    )

    items_to_purchase = (
        {str(buy_now_id): 1}
        if buy_now_id
        else cart
    )

    if not items_to_purchase:
        return None, None, "Your cart is empty."

    total_amount = Decimal("0.00")

    valid_items = {}

    for product_id, quantity in items_to_purchase.items():

        try:
            quantity = int(quantity)

        except (TypeError, ValueError):
            return None, None, "Invalid product quantity."

        if quantity <= 0:
            return None, None, "Invalid product quantity."

        cursor.execute("""
            SELECT
                product,
                price,
                quantity
            FROM products
            WHERE product_id=?
        """, (str(product_id),))

        product = cursor.fetchone()

        if product is None:

            return (
                None,
                None,
                "A product in your order is unavailable."
            )

        product_name = product[0]
        product_price = product[1]
        available_quantity = int(product[2])

        if available_quantity < quantity:

            return (
                None,
                None,
                f"Only {available_quantity} item(s) of {product_name} are available."
            )

        price = Decimal(
            str(product_price)
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        total_amount += price * quantity

        valid_items[str(product_id)] = quantity

    if total_amount <= 0:

        return (
            None,
            None,
            "The order amount must be greater than zero."
        )

    return valid_items, total_amount, None


# =========================================================
# CHECKOUT
# =========================================================

@ecom.route("/checkout", methods=["GET", "POST"])
def checkout():

    if "profile_name" not in session:
        return redirect(
            url_for("user_login")
        )

    if "address" not in session:
        return redirect(
            url_for("address")
        )

    if (
        not RAZORPAY_KEY_ID
        or not RAZORPAY_KEY_SECRET
        or razorpay_client is None
    ):

        return (
            "Razorpay credentials are missing. "
            "Configure RAZORPAY_KEY_ID and "
            "RAZORPAY_KEY_SECRET in your environment.",
            500
        )

    valid_items, total_amount, error = (
        _get_checkout_items()
    )

    if error:
        return error, 400

    amount_paise = int(
        (
            total_amount * 100
        ).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )
    )

    amount_display = f"{total_amount:.2f}"

    receipt = (
        "ecom_"
        + uuid.uuid4().hex[:20]
    )

    customer_address = session.get(
        "address",
        {}
    )

    customer_name = str(
        customer_address.get("name")
        or session.get("profile_name", "Customer")
    ).strip()[:60]

    customer_email = str(
        session.get("email", "")
    ).strip()

    customer_phone = str(
        customer_address.get("phone", "")
    ).strip()

    if not customer_email:
        return (
            "Customer email is missing. Please log in again.",
            400
        )

    try:

        razorpay_order = razorpay_client.order.create(
            data={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": {
                    "customer_email": customer_email,
                    "customer_name": customer_name,
                    "store": "Ecom.in",
                },
            }
        )

    except Exception:

        logging.exception(
            "Unable to create Razorpay order"
        )

        return (
            "Unable to start payment right now. Please try again.",
            502
        )

    session["items_to_purchase"] = valid_items

    session["razorpay_order_id"] = razorpay_order["id"]

    session["razorpay_expected_amount_paise"] = amount_paise

    session["razorpay_amount_display"] = amount_display

    session["checkout_is_buy_now"] = bool(
        request.form.get("product_id")
        or request.args.get("product_id")
    )

    session.modified = True

    return render_template(
        "payment.html",
        razorpay_key_id=RAZORPAY_KEY_ID,
        razorpay_order_id=razorpay_order["id"],
        razorpay_amount=amount_paise,
        amount_display=amount_display,
        customer_name=customer_name,
        customer_email=customer_email,
        customer_phone=customer_phone,
    )


# =========================================================
# RAZORPAY PAYMENT PROCESSING
# =========================================================

def process_razorpay_payment(payment_data):

    if "profile_name" not in session:
        return (
            "Please log in again to complete your order.",
            401
        )

    if razorpay_client is None:
        return (
            "Razorpay is not configured on the server.",
            500
        )

    payment_id = str(
        payment_data.get("razorpay_payment_id", "")
    ).strip()

    posted_order_id = str(
        payment_data.get("razorpay_order_id", "")
    ).strip()

    signature = str(
        payment_data.get("razorpay_signature", "")
    ).strip()

    expected_order_id = session.get(
        "razorpay_order_id"
    )

    expected_amount_paise = session.get(
        "razorpay_expected_amount_paise"
    )

    if not all([
        payment_id,
        posted_order_id,
        signature,
        expected_order_id,
        expected_amount_paise
    ]):

        return (
            "Payment verification details are incomplete.",
            400
        )

    if posted_order_id != expected_order_id:

        return (
            "Razorpay order ID mismatch. Please retry checkout.",
            400
        )

    # Verify Razorpay signature.
    try:

        razorpay_client.utility.verify_payment_signature({
            "razorpay_order_id": expected_order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        })

    except Exception:

        logging.exception(
            "Razorpay signature verification failed"
        )

        return (
            "Payment signature verification failed. "
            "No order was placed.",
            400
        )

    # Fetch and verify payment details.
    try:

        payment = razorpay_client.payment.fetch(
            payment_id
        )

        if str(
            payment.get("order_id")
        ) != expected_order_id:

            return (
                "Payment is not linked to this checkout order.",
                400
            )

        if int(
            payment.get("amount", -1)
        ) != int(expected_amount_paise):

            return (
                "Payment amount mismatch. Please contact support.",
                400
            )

        if str(
            payment.get("currency", "")
        ).upper() != "INR":

            return (
                "Payment currency mismatch.",
                400
            )

        payment_status = str(
            payment.get("status", "")
        ).lower()

        # Capture authorized payment.
        if payment_status == "authorized":

            payment = razorpay_client.payment.capture(
                payment_id,
                {
                    "amount": int(expected_amount_paise),
                    "currency": "INR"
                }
            )

            payment_status = str(
                payment.get("status", "")
            ).lower()

        if payment_status != "captured":

            return (
                "Payment has not been captured yet. "
                "No order was placed. Please check your "
                "Razorpay dashboard before retrying.",
                400
            )

        razorpay_customer_email = str(
            payment.get("email") or ""
        ).strip().lower()

        if (
            not razorpay_customer_email
            or "@" not in razorpay_customer_email
            or "." not in razorpay_customer_email.split("@")[-1]
        ):

            logging.error(
                "Razorpay payment %s has no valid customer email.",
                payment_id
            )

            return (
                "Unable to retrieve a valid email from Razorpay. "
                "Please contact support with Payment ID: "
                + payment_id,
                400
            )

    except Exception:

        logging.exception(
            "Unable to fetch or capture Razorpay payment"
        )

        return (
            "We could not confirm the payment status. "
            "Please contact support before retrying.",
            502
        )

    # Read pending order information before changing the session.
    items = session.get(
        "items_to_purchase",
        {}
    )

    address_details = session.get("address")

    profile_name = session.get("profile_name")

    username = session.get("username")

    user_email = razorpay_customer_email

    is_buy_now = bool(
        session.get("checkout_is_buy_now")
    )

    if (
        not items
        or not address_details
        or not profile_name
        or not username
        or not user_email
    ):

        return (
            "Order details are missing. Please contact support "
            "with payment ID: " + payment_id,
            400
        )

    final_order_id = None

    email_items = []

    total_amount = 0.0

    # Save order, update stock and clear cart in one transaction.
    try:

        connect_db.execute(
            "BEGIN IMMEDIATE"
        )

        # Prevent duplicate order creation.
        cursor.execute("""
            SELECT 1
            FROM orders
            WHERE payment_id=?
            LIMIT 1
        """, (payment_id,))

        if cursor.fetchone():

            connect_db.commit()

            _clear_pending_payment_session()

            return redirect(
                url_for("orders")
            )

        products_to_order = []

        # Re-check stock inside the transaction.
        for product_id, quantity in items.items():

            quantity = int(quantity)

            cursor.execute("""
                SELECT
                    product,
                    price,
                    quantity
                FROM products
                WHERE product_id=?
            """, (product_id,))

            product = cursor.fetchone()

            if product is None:

                raise ValueError(
                    "A product in this order is no longer available."
                )

            product_name = product[0]

            product_price = float(product[1])

            available_quantity = int(product[2])

            if (
                quantity <= 0
                or available_quantity < quantity
            ):

                raise ValueError(
                    f"Insufficient stock for {product_name}."
                )

            products_to_order.append({

                "product_id": product_id,

                "name": product_name,

                "price": product_price,

                "quantity": quantity

            })

        # Create order records and reduce stock.
        for item in products_to_order:

            cursor.execute("""
                UPDATE products
                SET quantity = quantity - ?
                WHERE product_id=?
                AND quantity >= ?
            """, (
                item["quantity"],
                item["product_id"],
                item["quantity"]
            ))

            if cursor.rowcount != 1:

                raise ValueError(
                    f"Stock update failed for {item['name']}."
                )

            order_id = generate_order_id()

            final_order_id = order_id

            cursor.execute("""
                INSERT INTO orders
                (
                    order_id,
                    profile_name,
                    product_id,
                    price,
                    user_email,
                    product_name,
                    quantity,
                    address,
                    payment_id,
                    status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                order_id,
                profile_name,
                item["product_id"],
                item["price"],
                user_email,
                item["name"],
                item["quantity"],
                str(address_details),
                payment_id,
                "Placed"
            ))

            item_total = (
                item["price"] * item["quantity"]
            )

            total_amount += item_total

            email_items.append({

                "name": item["name"],

                "qty": item["quantity"],

                "price": item["price"],

                "total": item_total

            })

        # Remove purchased cart products only for normal cart checkout.
        # Buy Now must preserve the existing cart.
        if not is_buy_now:

            for product_id in items:

                cursor.execute("""
                    DELETE FROM cart_items
                    WHERE username=?
                    AND product_id=?
                """, (
                    username,
                    product_id
                ))

        connect_db.commit()

    except Exception:

        connect_db.rollback()

        logging.exception(
            "Razorpay order processing failed for payment %s",
            payment_id
        )

        return (
            "Payment was confirmed, but order processing failed. "
            "Please contact support with Razorpay Payment ID: "
            + payment_id,
            500
        )

    # Payment and order are complete.
    # Send confirmation email without undoing the order if email fails.

    if user_email and final_order_id:

        email_sent = send_order_email(
            user_email,
            final_order_id,
            profile_name,
            email_items,
            total_amount
        )

        if email_sent:

            logging.info(
                "Confirmation email sent successfully."
            )

        else:

            logging.error(
                "Confirmation email failed for order %s",
                final_order_id
            )

    session.pop("address", None)

    _clear_pending_payment_session()

    return render_template(
        "order_success.html",
        order_no=final_order_id,
        customer_email=user_email
    )


# =========================================================
# RAZORPAY VERIFICATION ROUTE
# =========================================================

@ecom.route("/razorpay/verify", methods=["POST"])
def razorpay_verify():

    return process_razorpay_payment(
        request.form
    )


# =========================================================
# PAYMENT FAILED
# =========================================================

@ecom.route("/payment_failed", methods=["GET"])
def payment_failed():

    if os.path.exists(
        os.path.join(
            ecom.template_folder or "templates",
            "payment_failed.html"
        )
    ):

        return render_template(
            "payment_failed.html"
        )

    return (
        "<h2>Payment was not completed</h2>"
        "<p>No order has been placed. You can try checkout again.</p>"
        '<a href="/checkout">Try Again</a>'
    )


# =========================================================
# CANCEL ORDER
# =========================================================

@ecom.route("/cancel_order/<order_id>")
def cancel_order(order_id):

    if "profile_name" not in session:
        return redirect(
            url_for("user_login")
        )

    try:

        connect_db.execute(
            "BEGIN IMMEDIATE"
        )

        # Fetch every product belonging to this order.
        cursor.execute("""
            SELECT
                product_id,
                quantity,
                status
            FROM orders
            WHERE order_id=?
            AND profile_name=?
        """, (
            order_id,
            session["profile_name"]
        ))

        order_items = cursor.fetchall()

        if not order_items:

            connect_db.rollback()

            flash(
                "Order not found.",
                "danger"
            )

            return redirect(
                url_for("orders")
            )

        # All rows must still be placed.
        if any(
            item[2] != "Placed"
            for item in order_items
        ):

            connect_db.rollback()

            flash(
                "Only placed orders can be cancelled.",
                "warning"
            )

            return redirect(
                url_for("orders")
            )

        # Restore stock for every product in this order.
        for item in order_items:

            product_id = item[0]

            quantity = int(item[1])

            cursor.execute("""
                UPDATE products
                SET quantity = quantity + ?
                WHERE product_id=?
            """, (
                quantity,
                product_id
            ))

        # Update all order rows together.
        cursor.execute("""
            UPDATE orders
            SET status='Cancelled'
            WHERE order_id=?
            AND profile_name=?
            AND status='Placed'
        """, (
            order_id,
            session["profile_name"]
        ))

        connect_db.commit()

    except Exception:

        connect_db.rollback()

        logging.exception(
            "Order cancellation failed for %s",
            order_id
        )

        flash(
            "Unable to cancel the order right now.",
            "danger"
        )

        return redirect(
            url_for("orders")
        )

    flash(
        "Order cancelled successfully.",
        "success"
    )

    return redirect(
        url_for("orders")
    )


# =========================================================
# ADDRESS
# =========================================================

@ecom.route("/address", methods=["GET", "POST"])
def address():

    if "profile_name" not in session:
        return redirect(
            url_for("user_login")
        )

    if request.method == "POST":

        name = request.form.get(
            "name", ""
        ).strip()

        phone = request.form.get(
            "phone", ""
        ).strip()

        address_text = request.form.get(
            "address", ""
        ).strip()

        city = request.form.get(
            "city", ""
        ).strip()

        pincode = request.form.get(
            "pincode", ""
        ).strip()

        if not all([
            name,
            phone,
            address_text,
            city,
            pincode
        ]):

            return render_template(
                "address.html",
                msg="Please fill all fields."
            )

        session["address"] = {

            "name": name,

            "phone": phone,

            "address": address_text,

            "city": city,

            "pincode": pincode

        }

        product_id = request.form.get(
            "product_id"
        )

        if product_id:

            return redirect(
                url_for(
                    "checkout",
                    product_id=product_id
                )
            )

        return redirect(
            url_for("checkout")
        )

    return render_template("address.html")


# =========================================================
# PRODUCT PAGE
# =========================================================

@ecom.route("/product/<product_id>")
def product_page(product_id):

    cursor.execute("""
        SELECT
            sl_no,
            product_id,
            product,
            category,
            price,
            quantity,
            product_details,
            product_date
        FROM products
        WHERE product_id=?
    """, (product_id,))

    row = cursor.fetchone()

    if row is None:
        return render_template("404.html"), 404

    product = {

        "sl_no": row[0],

        "product_id": row[1],

        "product": row[2],

        "category": row[3],

        "price": row[4],

        "quantity": row[5],

        "product_details": row[6],

        "product_date": row[7]

    }

    image_folder = os.path.join(
        "static",
        "images",
        product_id
    )

    images = []

    if os.path.exists(image_folder):

        image_files = sorted([
            f for f in os.listdir(image_folder)
            if f.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp")
            )
        ])

        images = [
            f"images/{product_id}/{file}"
            for file in image_files
        ]

    if not images:
        images.append("images/default.png")

    return render_template(
        "product_page.html",
        product=product,
        images=images
    )


# =========================================================
# ORDER HISTORY
# =========================================================

@ecom.route("/orders")
def orders():

    if "profile_name" not in session:
        return redirect(
            url_for("user_login")
        )

    cursor.execute("""
        SELECT
            order_id,
            product_name,
            quantity,
            price,
            payment_id,
            status
        FROM orders
        WHERE profile_name=?
        ORDER BY rowid DESC
    """, (
        session["profile_name"],
    ))

    user_orders = cursor.fetchall()

    return render_template(
        "orders.html",
        orders=user_orders,
        name=session["profile_name"]
    )


# =========================================================
# ORDER CONFIRMATION EMAIL
# =========================================================

def send_order_email(
    user_email,
    order_id,
    customer_name,
    items,
    total_amount
):

    try:

        recipient_email = str(
            user_email or ""
        ).strip().lower()

        sender_email = ecom.config.get(
            "MAIL_DEFAULT_SENDER"
        )

        if not recipient_email or not sender_email:

            logging.error(
                "Email recipient or sender is missing."
            )

            return False

        msg = Message(
            subject=f"Order Confirmation - {order_id}",
            sender=sender_email,
            recipients=[recipient_email]
        )

        msg.body = f"""
Hello {customer_name},

Your order has been placed successfully.

Order ID: {order_id}

Order Details:
"""

        for item in items:

            msg.body += (
                f"\n{item['name']} - "
                f"Quantity: {item['qty']} - "
                f"Price: ₹{item['total']:.2f}"
            )

        msg.body += f"""

Total Amount: ₹{total_amount:.2f}

Thank you for shopping with Ecom.in!
"""

        mail.send(msg)

        logging.info(
            "Confirmation email successfully sent to %s",
            recipient_email
        )

        return True

    except Exception:

        logging.exception(
            "Order confirmation email failed."
        )

        return False


# =========================================================
# APPLICATION START
# =========================================================

if __name__ == "__main__":

    ecom.run(
        debug=os.getenv("FLASK_DEBUG", "false").lower() == "true"
    )
