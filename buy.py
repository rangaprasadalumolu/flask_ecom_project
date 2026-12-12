import os
import sqlite3
import uuid
import random
import string
import datetime
import logging
import shutil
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

# Load .env BEFORE reading any environment variables.
load_dotenv(override=True)

ecom = Flask(__name__)
ecom.secret_key = os.getenv("SECRET_KEY") or "dev-only-change-this-secret-key"
ecom.permanent_session_lifetime = timedelta(days=7)

# Razorpay TEST MODE credentials only. Never expose the secret in HTML/JS.
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
razorpay_client = None
if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    razorpay_client = razorpay.Client(
        auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET)
    )

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)

connect_db = sqlite3.connect("ecom.db", check_same_thread=False)
cursor = connect_db.cursor()

bcrypt = Bcrypt(ecom)
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")
ADMIN_PASSWORD_HASH = (
    bcrypt.generate_password_hash(ADMIN_PASSWORD).decode("utf-8")
    if ADMIN_PASSWORD else None
)


ecom.config["MAIL_SERVER"] = "smtp.gmail.com"
ecom.config["MAIL_PORT"] = 587
ecom.config["MAIL_USE_TLS"] = True
ecom.config["MAIL_USE_SSL"] = False

ecom.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME")
ecom.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD")

ecom.config["MAIL_DEFAULT_SENDER"] = (
    os.getenv("MAIL_USERNAME")
)

mail = Mail(ecom)


ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

def allowed_file(filename):
    return (
        "." in filename and
        filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )
def generate_product_id():

    date_part = datetime.datetime.now().strftime("%Y%m%d")

    random_part = ''.join(

        random.choices(

            string.ascii_uppercase +

            string.digits,

            k=6

        )

    )

    return f"PRD_{date_part}_{random_part}"
def generate_order_id():

    date_part = datetime.datetime.now().strftime("%Y%m%d%H%M")

    random_part=''.join(

        random.choices(

            string.ascii_uppercase+

            string.digits,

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

        files = os.listdir(folder_path)

        files.sort()

        if files:

            return f"images/{product_id}/{files[0]}"

    return "images/default.png"



@ecom.route("/")
def home():

    # Admin already logged in
    if "name" in session:
        return redirect(url_for("admin_dashboard"))

    # User already logged in
    if "profile_name" in session:
        return redirect(url_for("user_dashboard"))

    # Show welcome page
    return render_template("welcome.html")
@ecom.route("/admin_dashboard")
def admin_dashboard():

    if "name" not in session:
        return redirect(url_for("admin_login"))

    # Return rows as dictionaries
    connect_db.row_factory = sqlite3.Row

    cursor = connect_db.cursor()

    cursor.execute("""
        SELECT
            *
        FROM products
        ORDER BY sl_no DESC
    """)

    products = cursor.fetchall()

    return render_template(
        "admin_dashboard.html",
        products=products,
        name=session["name"]
    )
@ecom.route("/user_register", methods=["GET", "POST"])
def user_register():

    session.clear()

    if request.method == "POST":

        username = request.form.get("u_n", "").strip()
        password = request.form.get("pn", "").strip()
        profile_name = request.form.get("pf_n", "").strip()
        email = request.form.get("eml", "").strip().lower()

        # Check empty fields
        if not username or not password or not profile_name or not email:
            return render_template(
                "user_register.html",
                msg="All fields are required."
            )

        # Check username already exists
        cursor.execute(
            "SELECT 1 FROM user_data WHERE user=?",
            (username,)
        )

        if cursor.fetchone():
            return render_template(
                "user_register.html",
                msg="Username already exists."
            )

        # Check email already exists
        cursor.execute(
            "SELECT 1 FROM user_data WHERE email=?",
            (email,)
        )

        if cursor.fetchone():
            return render_template(
                "user_register.html",
                msg="Email already exists."
            )

        # Encrypt password
        hashed_password = bcrypt.generate_password_hash(password).decode("utf-8")

        # Insert user
        cursor.execute(
            """
            INSERT INTO user_data
            (user, pin, profile_name, email)
            VALUES (?, ?, ?, ?)
            """,
            (
                username,
                hashed_password,
                profile_name,
                email
            )
        )

        connect_db.commit()

        return render_template(
            "user_form.html",
            msg1="Registration successful. Please login."
        )

    return render_template("user_register.html")
@ecom.route("/user_login", methods=["GET", "POST"])
def user_login():

    # If admin already logged in
    if "name" in session:
        return redirect(url_for("admin_dashboard"))

    # If user already logged in
    if "profile_name" in session:
        return redirect(url_for("user_dashboard"))

    if request.method == "POST":

        username = request.form.get("user_name", "").strip()
        password = request.form.get("user_password", "").strip()

        # Check empty fields
        if not username or not password:
            return render_template(
                "user_form.html",
                msg="Please enter username and password."
            )

        # Get user details
        cursor.execute("""
            SELECT
                pin,
                profile_name,
                email
            FROM user_data
            WHERE user = ?
        """, (username,))

        user = cursor.fetchone()

        # User not found
        if user is None:
            return render_template(
                "user_form.html",
                msg="User not registered. Please Sign Up."
            )

        stored_password = user[0]

        # Verify password
        if bcrypt.check_password_hash(stored_password, password):

            session.permanent = True
            session["profile_name"] = user[1]
            session["email"] = user[2]

            return redirect(url_for("user_dashboard"))

        else:
            return render_template(
                "user_form.html",
                msg="Incorrect password."
            )

    return render_template("user_form.html")

@ecom.route("/user_dashboard")
def user_dashboard():

    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    search = request.args.get("search", "").strip()
    category = request.args.get("category", "").strip()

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
        values.append(f"%{search}%")

    if category:
        query += " AND category=?"
        values.append(category)

    query += " ORDER BY sl_no DESC"

    cursor.execute(query, values)

    rows = cursor.fetchall()

    products = []

    for row in rows:

        product_id = row[0]

        image_folder = os.path.join(
            "static",
            "images",
            product_id
        )

        image = "images/default.png"

        if os.path.exists(image_folder):

            files = sorted([

                f for f in os.listdir(image_folder)

                if f.lower().endswith(
                    (".jpg",".jpeg",".png",".webp")
                )

            ])

            if files:

                image = f"images/{product_id}/{files[0]}"

        products.append({

            "product_id":row[0],

            "product":row[1],

            "category":row[2],

            "price":row[3],

            "quantity":row[4],

            "image":image

        })

    cursor.execute("""

        SELECT DISTINCT category

        FROM products

        ORDER BY category

    """)

    categories=[x[0] for x in cursor.fetchall()]

    return render_template(

        "user_dashboard.html",

        products=products,

        categories=categories,

        name=session["profile_name"]

    )
@ecom.route("/admin_login", methods=["GET", "POST"])
def admin_login():

    # If user is already logged in
    if "profile_name" in session:
        return redirect(url_for("user_dashboard"))

    # If admin is already logged in
    if "name" in session:
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":

        username = request.form.get("admin_name", "").strip()
        password = request.form.get("admin_password", "").strip()

        # Check username
        if not ADMIN_USERNAME or not ADMIN_PASSWORD_HASH or username != ADMIN_USERNAME:
            return render_template(
                "admin_form.html",
                note="Admin login is not configured or username is invalid."
            )

        # Check password
        if not bcrypt.check_password_hash(ADMIN_PASSWORD_HASH, password):
            return render_template(
                "admin_form.html",
                note="Invalid password."
            )

        # Login successful
        session.permanent = True
        session["name"] = ADMIN_USERNAME

        return redirect(url_for("admin_dashboard"))

    return render_template("admin_form.html")
@ecom.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("home"))
@ecom.route("/add_details_form", methods=["GET", "POST"])
def add_details_form():

    if "name" not in session:
        return redirect(url_for("admin_login"))

    if request.method == "POST":

        product_name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        details = request.form.get("details", "").strip()

        try:
            price = float(request.form.get("price"))
        except:
            return render_template(
                "add_product_details.html",
                msg="Please enter a valid price."
            )

        try:
            quantity = int(request.form.get("quantity"))
        except:
            return render_template(
                "add_product_details.html",
                msg="Please enter a valid quantity."
            )

        if not product_name or not category or not details:
            return render_template(
                "add_product_details.html",
                msg="All fields are required."
            )

        if price <= 0:
            return render_template(
                "add_product_details.html",
                msg="Price must be greater than zero."
            )

        if quantity <= 0:
            return render_template(
                "add_product_details.html",
                msg="Quantity must be greater than zero."
            )

        product_id = generate_product_id()

        folder_path = os.path.join(
            "static",
            "images",
            product_id
        )

        os.makedirs(folder_path, exist_ok=True)

        images = request.files.getlist("images[]")

        thumbnail = None

        for image in images:

            if image.filename == "":
                continue

            if not allowed_file(image.filename):
                continue

            filename = secure_filename(image.filename)

            unique_filename = (
                str(uuid.uuid4()) + "_" + filename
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

            cursor.execute(
                """
                INSERT INTO product_images
                (
                    product_id,
                    image_path
                )
                VALUES
                (
                    ?,?
                )
                """,
                (
                    product_id,
                    image_path
                )
            )

        cursor.execute(
            """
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
            VALUES
            (
                ?,?,?,?,?,?,?
            )
            """,
            (
                product_id,
                product_name,
                category,
                price,
                quantity,
                details,
                thumbnail
            )
        )

        connect_db.commit()

        return redirect(url_for("admin_dashboard"))

    return render_template("add_product_details.html")
@ecom.route("/update_product/<product_id>", methods=["GET", "POST"])
def update_product_form(product_id):

    if "name" not in session:
        return redirect(url_for("admin_login"))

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

    image_folder = os.path.join("static", "images", product_id)

    images = []

    if os.path.exists(image_folder):
        images = sorted(os.listdir(image_folder))

    if request.method == "POST":

        product_name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        details = request.form.get("details", "").strip()

        try:
            price = float(request.form.get("price"))
        except (TypeError, ValueError):
            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Enter a valid price."
            )

        try:
            quantity = int(request.form.get("quantity"))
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

        if price <= 0:
            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Price must be greater than zero."
            )

        if quantity <= 0:
            return render_template(
                "update_product.html",
                product=product,
                images=images,
                msg="Quantity must be greater than zero."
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
        """,
        (
            product_name,
            category,
            price,
            quantity,
            details,
            product_id
        ))

        connect_db.commit()

        # Delete Selected Images
        delete_images = request.form.getlist("delete_images")

        for img in delete_images:

            img_path = os.path.join(
                image_folder,
                img
            )

            if os.path.exists(img_path):
                os.remove(img_path)

       # Upload New Images
        new_images = request.files.getlist("new_images")

        for image in new_images:

            if image.filename == "":
                continue

            if not allowed_file(image.filename):
                continue

            filename = secure_filename(image.filename)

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

        # --------------------------
        # Update Thumbnail Image
        # --------------------------

        thumbnail = None

        if os.path.exists(image_folder):

            image_files = sorted(os.listdir(image_folder))

            if image_files:

                thumbnail = os.path.join(
                    "images",
                    product_id,
                    image_files[0]
                ).replace("\\", "/")

        cursor.execute(
            """
            UPDATE products
            SET image=?
            WHERE product_id=?
            """,
            (
                thumbnail,
                product_id
            )
        )

        connect_db.commit()

        return redirect(url_for("admin_dashboard"))

    return render_template(
        "update_product.html",
        product=product,
        images=images
    )
@ecom.route("/delete_product/<product_id>", methods=["POST"])
def delete_product(product_id):

    # Admin Login Check
    if "name" not in session:
        return redirect(url_for("admin_login"))

    # Check Product Exists
    cursor.execute(
        "SELECT product_id FROM products WHERE product_id=?",
        (product_id,)
    )

    product = cursor.fetchone()

    if product is None:
        return render_template(
            "404.html"
        ), 404

    # Delete Product From Database
    cursor.execute(
        "DELETE FROM products WHERE product_id=?",
        (product_id,)
    )

    connect_db.commit()

    # Delete Product Images Folder
    folder_path = os.path.join(
        "static",
        "images",
        product_id
    )

    if os.path.exists(folder_path):
        shutil.rmtree(folder_path)

    return redirect(url_for("admin_dashboard"))
@ecom.route("/add_to_cart", methods=["POST"])
def add_to_cart():

    # User Login Check
    if "profile_name" not in session:
        return redirect(url_for("user_login"))
    
    product_id = str(request.form.get("product_id"))

    if not product_id:
        return redirect(url_for("user_dashboard"))

    # Check Product Exists
    cursor.execute("""
        SELECT
            product,
            quantity
        FROM products
        WHERE product_id=?
    """, (product_id,))

    product = cursor.fetchone()

    if product is None:
        return render_template("404.html"), 404

    product_name = product[0]
    available_quantity = product[1]

    # Product Out of Stock
    if available_quantity <= 0:
        return render_template(
            "user_dashboard.html",
            name=session.get("profile_name"),
            msg=f"{product_name} is currently out of stock."
        )

    # Create Cart
    if "cart" not in session:
        session["cart"] = {}

    cart = session.get("cart", {})

    current_quantity = int(cart.get(product_id, 0))

    # Prevent Adding More Than Available Stock
    if current_quantity >= available_quantity:

        return render_template(
            "user_dashboard.html",
            name=session.get("profile_name"),
            msg=f"Only {available_quantity} item(s) available in stock."
        )

    # Add Product
    cart[product_id] = current_quantity + 1

    session["cart"] = cart
    session.modified = True

    return redirect(url_for("view_cart"))
@ecom.route("/cart")
def view_cart():

    # User Login Check
    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    cart = session.get("cart", {})

    cart_items = []
    total_price = 0

    # Create a copy to safely modify the cart
    updated_cart = cart.copy()

    for product_id, qty in list(cart.items()):
        product_id = str(product_id)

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

        # Product deleted by admin
        if product is None:
            updated_cart.pop(product_id, None)
            continue

        available_quantity = product[3]

        # Product out of stock
        if available_quantity <= 0:
            updated_cart.pop(product_id, None)
            continue

        # Cart quantity cannot exceed stock
        if qty > available_quantity:
            qty = available_quantity
            updated_cart[product_id] = qty

        item_total = product[2] * qty
        total_price += item_total

        cart_items.append({

            "id": product[0],

            "name": product[1],

            "price": product[2],

            "quantity": qty,

            "total": item_total,

            "image": get_product_image(product[0])

        })

    session["cart"] = updated_cart
    session.modified = True

    return render_template(
        "cart.html",
        cart_items=cart_items,
        total_price=total_price
    )
@ecom.route("/increase_quantity/<product_id>")
def increase_quantity(product_id):

    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    cart = session.get("cart", {})

    cursor.execute("""
        SELECT quantity
        FROM products
        WHERE product_id=?
    """, (product_id,))

    product = cursor.fetchone()

    if product:

        stock = product[0]

        if cart.get(product_id, 0) < stock:
            cart[product_id] = cart.get(product_id, 0) + 1

    session["cart"] = cart
    session.modified = True

    return redirect(url_for("view_cart"))


@ecom.route("/decrease_quantity/<product_id>")
def decrease_quantity(product_id):

    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    cart = session.get("cart", {})

    if product_id in cart:

        cart[product_id] -= 1

        if cart[product_id] <= 0:
            del cart[product_id]

    session["cart"] = cart
    session.modified = True

    return redirect(url_for("view_cart"))




def _clear_pending_payment_session():
    """Remove temporary checkout/payment data without logging the user out."""
    for key in (
        "items_to_purchase",
        "razorpay_order_id",
        "razorpay_expected_amount_paise",
        "razorpay_amount_display",
        "checkout_is_buy_now",
    ):
        session.pop(key, None)


def _get_checkout_items():
    """Build a fresh, server-priced cart/buy-now snapshot and validate stock."""
    cart = session.get("cart", {})
    buy_now_id = request.form.get("product_id") or request.args.get("product_id")
    items_to_purchase = {str(buy_now_id): 1} if buy_now_id else cart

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

        cursor.execute(
            "SELECT product, price, quantity FROM products WHERE product_id=?",
            (str(product_id),),
        )
        product = cursor.fetchone()

        if product is None:
            return None, None, "A product in your order is unavailable."

        product_name, product_price, available_quantity = product
        available_quantity = int(available_quantity)
        if available_quantity < quantity:
            return None, None, (
                f"Only {available_quantity} item(s) of {product_name} are available."
            )

        price = Decimal(str(product_price)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        total_amount += price * quantity
        valid_items[str(product_id)] = quantity

    if total_amount <= 0:
        return None, None, "The order amount must be greater than zero."

    return valid_items, total_amount, None


@ecom.route("/checkout", methods=["GET", "POST"])
def checkout():
    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    if "address" not in session:
        return redirect(url_for("address"))

    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET or razorpay_client is None:
        return (
            "Razorpay TEST credentials are missing. Add RAZORPAY_KEY_ID "
            "and RAZORPAY_KEY_SECRET to your .env file, then restart Flask.",
            500,
        )

    valid_items, total_amount, error = _get_checkout_items()
    if error:
        return error, 400

    amount_paise = int(
        (total_amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    amount_display = f"{total_amount:.2f}"
    receipt = "ecom_" + uuid.uuid4().hex[:20]

    customer_address = session.get("address", {})
    customer_name = str(
        customer_address.get("name") or session.get("profile_name", "Customer")
    ).strip()[:60]
    customer_email = str(session.get("email", "")).strip()
    customer_phone = str(customer_address.get("phone", "")).strip()

    if not customer_email:
        return "Customer email is missing. Please log in again.", 400

    try:
        razorpay_order = razorpay_client.order.create(data={
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "notes": {
                "customer_email": customer_email,
                "customer_name": customer_name,
                "store": "Ecom.in",
            },
        })
    except Exception:
        logging.exception("Unable to create Razorpay test order")
        return "Unable to start payment right now. Please try again.", 502

    # Keep the expected order ID, items and amount on the server-side session.
    session["items_to_purchase"] = valid_items
    session["razorpay_order_id"] = razorpay_order["id"]
    session["razorpay_expected_amount_paise"] = amount_paise
    session["razorpay_amount_display"] = amount_display
    session["checkout_is_buy_now"] = bool(
        request.form.get("product_id") or request.args.get("product_id")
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



def process_razorpay_payment(payment_data):

    if "profile_name" not in session:
        return "Please log in again to complete your order.", 401

    if razorpay_client is None:
        return "Razorpay is not configured on the server.", 500

    payment_id = str(
        payment_data.get("razorpay_payment_id", "")
    ).strip()

    posted_order_id = str(
        payment_data.get("razorpay_order_id", "")
    ).strip()

    signature = str(
        payment_data.get("razorpay_signature", "")
    ).strip()

    expected_order_id = session.get("razorpay_order_id")
    expected_amount_paise = session.get(
        "razorpay_expected_amount_paise"
    )

    if not all((
        payment_id,
        posted_order_id,
        signature,
        expected_order_id
    )):
        return "Payment verification details are incomplete.", 400

    # Verify the order ID against the server-side session.
    if posted_order_id != expected_order_id:
        return "Razorpay order ID mismatch. Please retry checkout.", 400

    # Verify Razorpay payment signature.
    try:
        razorpay_client.utility.verify_payment_signature({
            "razorpay_order_id": expected_order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        })

    except Exception:
        logging.exception("Razorpay signature verification failed")

        return (
            "Payment signature verification failed. No order was placed.",
            400
        )

    # Fetch payment details from Razorpay.
    try:
        payment = razorpay_client.payment.fetch(payment_id)

        if str(payment.get("order_id")) != expected_order_id:
            return "Payment is not linked to this checkout order.", 400

        if int(payment.get("amount", -1)) != int(
            expected_amount_paise
        ):
            return "Payment amount mismatch. Please contact support.", 400

        if str(payment.get("currency", "")).upper() != "INR":
            return "Payment currency mismatch.", 400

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

        if (
            payment_status != "captured"
            or not payment.get("captured", True)
        ):
            return (
                "Payment has not been captured yet. No order was placed. "
                "Please check your Razorpay test dashboard before retrying.",
                400
            )

        # Get the email associated with the completed Razorpay payment.
        # This is the email entered/used in Razorpay Checkout.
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
            "Unable to fetch/capture Razorpay payment"
        )

        return (
            "We could not confirm the payment status. "
            "Please contact support before retrying.",
            502
        )

    # Prevent duplicate order creation.
    cursor.execute(
        "SELECT 1 FROM orders WHERE payment_id=? LIMIT 1",
        (payment_id,)
    )

    if cursor.fetchone():
        _clear_pending_payment_session()
        return redirect(url_for("orders"))

    # Get order information from the server-side session.
    items = session.get("items_to_purchase", {})
    address_details = session.get("address")
    profile_name = session.get("profile_name")

    # IMPORTANT:
    # Use the email returned by Razorpay instead of the login email.
    user_email = razorpay_customer_email

    if (
        not items
        or not address_details
        or not profile_name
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

    try:
        connect_db.execute("BEGIN IMMEDIATE")

        # Re-check stock inside the database transaction.
        products_to_order = []

        for product_id, quantity in items.items():

            quantity = int(quantity)

            cursor.execute(
                """
                SELECT product, price, quantity
                FROM products
                WHERE product_id=?
                """,
                (product_id,)
            )

            product = cursor.fetchone()

            if product is None:
                raise ValueError(
                    "A product in this order is no longer available."
                )

            product_name = product[0]
            product_price = float(product[1])
            available_quantity = int(product[2])

            if quantity <= 0 or available_quantity < quantity:
                raise ValueError(
                    f"Insufficient stock for {product_name}."
                )

            products_to_order.append({
                "product_id": product_id,
                "name": product_name,
                "price": product_price,
                "quantity": quantity
            })

        # Check again for duplicate payment.
        cursor.execute(
            """
            SELECT 1
            FROM orders
            WHERE payment_id=?
            LIMIT 1
            """,
            (payment_id,)
        )

        if cursor.fetchone():

            connect_db.commit()
            _clear_pending_payment_session()

            return redirect(url_for("orders"))

        # Save each product as an order and reduce stock.
        for item in products_to_order:

            cursor.execute(
                """
                UPDATE products
                SET quantity = quantity - ?
                WHERE product_id=?
                AND quantity >= ?
                """,
                (
                    item["quantity"],
                    item["product_id"],
                    item["quantity"]
                )
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    f"Stock update failed for {item['name']}."
                )

            order_id = generate_order_id()
            final_order_id = order_id

            cursor.execute(
                """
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
                """,
                (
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
                )
            )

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

    # Send confirmation to the email returned by Razorpay.
    
    # Send confirmation to the updated Razorpay email.
    if user_email and final_order_id:
        email_sent = send_order_email(
            user_email,
            final_order_id,
            profile_name,
            email_items,
            total_amount
        )

        if email_sent:
            logging.info("Confirmation email sent successfully.")
        else:
            logging.error(
                "Confirmation email failed for order %s",
                final_order_id
            )


            logging.info(
                "Order confirmation email sent to %s",
                user_email
            )

        '''except Exception:
            logging.exception(
                "Order confirmation email could not be sent to %s",
                user_email
            )'''

    # Clear cart and temporary checkout details.
    session.pop("cart", None)
    session.pop("address", None)

    _clear_pending_payment_session()

    return render_template(
    "order_success.html",
    order_no=final_order_id,
    customer_email=user_email
)


@ecom.route("/razorpay/verify", methods=["POST"])
def razorpay_verify():
    return process_razorpay_payment(request.form)


@ecom.route("/payment_failed", methods=["GET"])
def payment_failed():
    return render_template("payment_failed.html") if os.path.exists(
        os.path.join(ecom.template_folder or "templates", "payment_failed.html")
    ) else (
        "<h2>Payment was not completed</h2>"
        "<p>No order has been placed. You can try checkout again.</p>"
        '<a href="/checkout">Try Again</a>'
    )


@ecom.route("/cancel_order/<order_id>")
def cancel_order(order_id):

    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    cursor.execute("""
        SELECT
            product_id,
            quantity,
            status
        FROM orders
        WHERE order_id=?
        AND profile_name=?
    """,
    (
        order_id,
        session["profile_name"]
    ))

    order = cursor.fetchone()

    if order is None:
        flash("Order not found.", "danger")
        return redirect(url_for("orders"))

    product_id = order[0]
    qty = order[1]
    status = order[2]

    if status != "Placed":
        flash("Only placed orders can be cancelled.", "warning")
        return redirect(url_for("orders"))

    cursor.execute("""
        UPDATE orders
        SET status='Cancelled'
        WHERE order_id=?
    """,
    (order_id,)
    )

    cursor.execute("""
        UPDATE products
        SET quantity = quantity + ?
        WHERE product_id=?
    """,
    (
        qty,
        product_id
    ))

    connect_db.commit()

    flash("Order cancelled successfully.", "success")

    return redirect(url_for("orders"))
@ecom.route("/remove_from_cart/<product_id>")
def remove_from_cart(product_id):

    # User Login Check
    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    cart = session.get("cart", {})

    # Remove Product if Exists
    if product_id in cart:
        del cart[product_id]

        session["cart"] = cart
        session.modified = True

    return redirect(url_for("view_cart"))
@ecom.route("/empty_cart")
def empty_cart():

    # User Login Check
    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    session.pop("cart", None)

    return redirect(url_for("view_cart"))
@ecom.route("/address", methods=["GET", "POST"])
def address():

    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        city = request.form.get("city", "").strip()
        pincode = request.form.get("pincode", "").strip()

        # Basic Validation
        if not all([name, phone, address, city, pincode]):
            return render_template(
                "address.html",
                msg="Please fill all fields."
            )

        session["address"] = {

            "name": name,

            "phone": phone,

            "address": address,

            "city": city,

            "pincode": pincode

        }

        product_id = request.form.get("product_id")

        if product_id:
            return redirect(
                url_for(
                    "checkout",
                    product_id=product_id
                )
            )

        return redirect(url_for("checkout"))

    return render_template("address.html")
@ecom.route("/product/<product_id>")
def product_page(product_id):

    # Get Product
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

    # Product Not Found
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

    # Product Images
    image_folder = os.path.join(
        "static",
        "images",
        product_id
    )

    images = []

    if os.path.exists(image_folder):

        images = sorted([
            f"images/{product_id}/{file}"
            for file in os.listdir(image_folder)
        ])

    # Default Image
    if not images:
        images.append("images/default.png")

    return render_template(

        "product_page.html",

        product=product,

        images=images

    )
@ecom.route("/orders")
def orders():

    # User Login Check
    if "profile_name" not in session:
        return redirect(url_for("user_login"))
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
    AND status != 'Cancelled'
    ORDER BY rowid DESC
    """,
    (session["profile_name"],))

    orders = cursor.fetchall()

    return render_template(
        "orders.html",
        orders=orders,
        name=session["profile_name"]
    )
from flask_mail import Message



def send_order_email(user_email, order_id, customer_name, items, total_amount):
    try:
        recipient_email = str(user_email or "").strip().lower()
        sender_email = ecom.config.get("MAIL_DEFAULT_SENDER")

        if not recipient_email or not sender_email:
            logging.error("Email recipient or sender is missing.")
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
Total Amount: ₹{total_amount}

Thank you for shopping with Ecom.in!
"""

        mail.send(msg)

        logging.info(
            "Confirmation email successfully sent to %s",
            recipient_email
        )

        return True

    except Exception:
        logging.exception("Order confirmation email failed.")
        return False


if __name__ == "__main__":
    
    ecom.run(debug=True)