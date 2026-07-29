from flask import (
    Flask,
    request,
    redirect,
    url_for,
    render_template,
    session,
    flash
)

import sqlite3
import os
import uuid
import random
import string
import datetime
import logging
import shutil

from datetime import timedelta

from dotenv import load_dotenv

from flask_bcrypt import Bcrypt
from flask_mail import Mail, Message

from werkzeug.utils import secure_filename

import razorpay
load_dotenv(override=True)


ecom = Flask(__name__)

ecom.secret_key = os.getenv("SECRET_KEY")
ecom.permanent_session_lifetime = timedelta(days=7)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
connect_db = sqlite3.connect(
    "ecom.db",
    check_same_thread=False
)

cursor = connect_db.cursor()
bcrypt = Bcrypt(ecom)

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")

ADMIN_PASSWORD_HASH = bcrypt.generate_password_hash(
    ADMIN_PASSWORD
).decode("utf-8")
razorpay_client = razorpay.Client(
    auth=(
        os.getenv("RAZORPAY_KEY"),
        os.getenv("RAZORPAY_SECRET")
    )
)
ecom.config["MAIL_SERVER"] = os.getenv("MAIL_SERVER")
ecom.config["MAIL_PORT"] = int(os.getenv("MAIL_PORT"))
ecom.config["MAIL_USE_TLS"] = os.getenv("MAIL_USE_TLS") == "True"
ecom.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME")
ecom.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD")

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
        if username != ADMIN_USERNAME:
            return render_template(
                "admin_form.html",
                note="Invalid username."
            )

        # Check password
        if not bcrypt.check_password_hash(
            ADMIN_PASSWORD_HASH,
            password
        ):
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
@ecom.route("/checkout", methods=["GET", "POST"])
def checkout():

    # User Login Check
    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    # Address Check
    if "address" not in session:
        return redirect(url_for("address"))

    cart = session.get("cart", {})

    # Buy Now Product
    buy_now_id = request.form.get("product_id") or request.args.get("product_id")

    # Decide Purchase Items
    if buy_now_id:
        items_to_purchase = {buy_now_id: 1}
    else:
        items_to_purchase = cart

    if not items_to_purchase:
        return redirect(url_for("user_dashboard"))

    total_amount = 0
    valid_items = {}

    # Verify Products
    for product_id, qty in items_to_purchase.items():

        cursor.execute("""
            SELECT
                product,
                price,
                quantity
            FROM products
            WHERE product_id=?
        """, (product_id,))

        product = cursor.fetchone()

        # Product Deleted
        if product is None:
            continue

        product_name = product[0]
        price = product[1]
        available_quantity = product[2]

        # Out Of Stock
        if available_quantity <= 0:
            return redirect(url_for("view_cart"))

        # Quantity Exceeded
        if qty > available_quantity:
            return redirect(url_for("view_cart"))

        total_amount += price * qty

        valid_items[product_id] = qty

    if not valid_items:
        return redirect(url_for("view_cart"))

    amount_in_paise = int(total_amount * 100)

    try:

        razorpay_order = razorpay_client.order.create({

            "amount": amount_in_paise,

            "currency": "INR",

            "payment_capture": 1

        })

    except Exception as e:

        print(e)

        return "Unable to create payment order."

    # Save Session
    session["items_to_purchase"] = valid_items
    session["razorpay_order_id"] = razorpay_order["id"]

    return render_template(

        "payment.html",

        order_id=razorpay_order["id"],

        amount=amount_in_paise,

        key_id=os.getenv("RAZORPAY_KEY"),

        user_email=session.get("email"),

        name=session.get("profile_name")

    )
@ecom.route("/payment_success", methods=["POST"])
def payment_success():

    if "profile_name" not in session:
        return redirect(url_for("user_login"))

    razorpay_order_id = request.form.get("razorpay_order_id")
    razorpay_payment_id = request.form.get("razorpay_payment_id")
    razorpay_signature = request.form.get("razorpay_signature")

    try:

        # Verify Razorpay Signature
        razorpay_client.utility.verify_payment_signature({
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": razorpay_signature
        })

    except Exception as e:

        print("Payment Verification Failed:", e)

        return redirect(url_for("payment_failed", data="Verification Failed"))

    items = session.get("items_to_purchase", {})
    address = session.get("address")
    profile_name = session.get("profile_name")
    user_email = session.get("email")

    if not items:
        return redirect(url_for("view_cart"))

    final_order_id = None
    email_items = []
    total_amount = 0

    for product_id, qty in items.items():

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
            continue

        product_name = product[0]
        price = product[1]
        available_quantity = product[2]

        # Final Stock Check
        if available_quantity < qty:
            return redirect(url_for("view_cart"))

        # Reduce Stock
        cursor.execute("""
            UPDATE products
            SET quantity = quantity - ?
            WHERE product_id=?
        """,
        (
            qty,
            product_id
        ))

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
    VALUES
    (
        ?,?,?,?,?,?,?,?,?,?
    )
    """,
    (
        order_id,
        profile_name,
        product_id,
        price,
        user_email,
        product_name,
        qty,
        str(address),
        razorpay_payment_id,
        "Placed"
    ))

        total = price * qty
        total_amount += total

        email_items.append({

            "name": product_name,

            "qty": qty,

            "price": price,

            "total": total

        })

    connect_db.commit()

    # Send Confirmation Email
    if user_email and final_order_id:

        try:

            send_order_email(
                user_email,
                final_order_id,
                profile_name,
                email_items,
                total_amount
            )

        except Exception as e:

            print("Mail Error:", e)

    # Clear Session
    session.pop("cart", None)
    session.pop("items_to_purchase", None)
    session.pop("address", None)
    session.pop("razorpay_order_id", None)

    return render_template(
        "order_success.html",
        order_no=final_order_id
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

    msg = Message(
        subject=f"Order Confirmation - {order_id}",
        sender=ecom.config["MAIL_USERNAME"],
        recipients=[user_email]
    )

    item_details = ""

    for item in items:

        item_details += f"""
Product : {item['name']}
Quantity: {item['qty']}
Price   : ₹{item['price']}
Total   : ₹{item['total']}

"""

    msg.body = f"""
Hello {customer_name},

🎉 Thank you for shopping with Ecom.in!

Your order has been placed successfully.

====================================

Order ID : {order_id}

====================================

Ordered Products

{item_details}

====================================

Grand Total : ₹{total_amount}

====================================

Your order is being processed.

Thank you for choosing Ecom.in ❤️

Regards,
Ecom.in Team
"""

    mail.send(msg)
@ecom.route("/test_mail")
def test_mail():

    try:

        msg = Message(
            subject="Test Email",
            sender=ecom.config["MAIL_USERNAME"],
            recipients=["YOUR_EMAIL@gmail.com"]   # your email
        )

        msg.body = "This is a test email from Flask."

        mail.send(msg)

        return "Mail Sent Successfully"

    except Exception as e:

        return f"Mail Error: {e}"
if __name__ == "__main__":
    
    ecom.run(debug=True)