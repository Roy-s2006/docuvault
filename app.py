import io
import os
from uuid import uuid4

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    send_file,
    abort
)

from flask_login import (
    LoginManager,
    login_user,
    logout_user,
    login_required,
    current_user
)

from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix
from flask_wtf.csrf import CSRFProtect, CSRFError
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from config import Config
from models import db, User, Category, Document
from storage import (
    CLOUD_PREFIX,
    is_cloud,
    cloud_key,
    upload_bytes,
    download_bytes,
    delete_key
)


# ==========================================
# INITIALIZE FLASK APPLICATION
# ==========================================

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.from_object(Config)

csrf = CSRFProtect(app)

limiter = Limiter(
    get_remote_address,
    app=app,
    storage_uri="memory://"
)

os.makedirs(app.instance_path, exist_ok=True)
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

db.init_app(app)


# ==========================================
# FLASK LOGIN CONFIGURATION
# ==========================================

login_manager = LoginManager()
login_manager.init_app(app)

login_manager.login_view = "login"
login_manager.login_message = "Please login to access your dashboard."


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ==========================================
# DATABASE INITIALIZATION
# ==========================================

with app.app_context():
    db.create_all()


# ==========================================
# FILE VALIDATION AND HELPERS
# ==========================================

ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}

MIME_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg"
}


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def file_matches_type(file, extension):
    """Check the first bytes of the file to confirm its real type."""
    header = file.stream.read(8)
    file.stream.seek(0)

    if extension == "pdf":
        return header.startswith(b"%PDF-")

    if extension == "png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")

    if extension in ("jpg", "jpeg"):
        return header.startswith(b"\xff\xd8\xff")

    return False


def get_document_bytes(document):
    """Return the file content of a document, or None if it is missing.

    New documents come from cloud storage.
    Older documents still come from the local uploads folder.
    """
    if is_cloud(document):
        try:
            return download_bytes(cloud_key(document))
        except Exception:
            app.logger.exception("Cloud download failed")
            return None

    local_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        document.filename
    )

    if not os.path.isfile(local_path):
        return None

    with open(local_path, "rb") as f:
        return f.read()


# ==========================================
# HOMEPAGE
# ==========================================

@app.route("/")
def home():
    return render_template("index.html")


# ==========================================
# USER REGISTRATION
# ==========================================

@app.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def register():

    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))

        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Please enter a valid email address.", "danger")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "danger")
            return redirect(url_for("register"))

        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            flash("This email is already registered.", "warning")
            return redirect(url_for("register"))

        new_user = User(name=name, email=email)
        new_user.set_password(password)

        db.session.add(new_user)
        db.session.commit()

        flash("Account created successfully! Please login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


# ==========================================
# USER LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():

    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):

            login_user(user)

            flash("Login successful! Welcome to DocuVault.", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


# ==========================================
# USER DASHBOARD
# ==========================================

@app.route("/dashboard")
@login_required
def dashboard():

    search_query = request.args.get("search", "").strip()
    category_filter = request.args.get("category", type=int)

    # Get only the logged-in user's categories
    categories = Category.query.filter_by(
        user_id=current_user.id
    ).order_by(Category.name).all()

    # Get only the logged-in user's documents
    documents_query = Document.query.filter_by(
        user_id=current_user.id
    )

    # Search documents by name
    if search_query:
        documents_query = documents_query.filter(
            Document.title.ilike(f"%{search_query}%")
        )

    # Filter documents by category
    if category_filter:

        selected_category = Category.query.filter_by(
            id=category_filter,
            user_id=current_user.id
        ).first()

        if selected_category:
            documents_query = documents_query.filter_by(
                category_id=selected_category.id
            )
        else:
            category_filter = None

    documents = documents_query.order_by(
        Document.uploaded_at.desc()
    ).all()

    category_names = {
        category.id: category.name
        for category in categories
    }

    return render_template(
        "dashboard.html",
        user=current_user,
        documents=documents,
        categories=categories,
        category_names=category_names,
        category_filter=category_filter,
        search_query=search_query
    )


# ==========================================
# DOCUMENT UPLOAD (saved to cloud storage)
# ==========================================

@app.route("/upload", methods=["POST"])
@login_required
def upload_document():

    if "document" not in request.files:
        flash("No file selected.", "danger")
        return redirect(url_for("dashboard"))

    file = request.files["document"]

    if file.filename == "":
        flash("Please select a file.", "danger")
        return redirect(url_for("dashboard"))

    if not allowed_file(file.filename):
        flash("Only PDF, PNG, JPG and JPEG files are allowed.", "danger")
        return redirect(url_for("dashboard"))

    # Extension comes from the original name (already checked above)
    extension = file.filename.rsplit(".", 1)[1].lower()

    # Make sure the file content really matches its extension
    if not file_matches_type(file, extension):
        flash("This file is not a valid PDF or image.", "danger")
        return redirect(url_for("dashboard"))

    # Clean the display name. If nothing usable is left, use a default.
    original_name = secure_filename(file.filename)

    if not original_name or "." not in original_name:
        original_name = f"document.{extension}"

    # Validate selected category ownership
    category_id = request.form.get("category_id", type=int)
    category = None

    if category_id:

        category = Category.query.filter_by(
            id=category_id,
            user_id=current_user.id
        ).first()

        if not category:
            flash("Invalid category selected.", "danger")
            return redirect(url_for("dashboard"))

    stored_name = f"{uuid4().hex}.{extension}"

    # Each user gets their own folder in the cloud bucket
    storage_key = f"{current_user.id}/{stored_name}"

    data = file.read()

    # Step 1: save the file in cloud storage
    try:
        upload_bytes(storage_key, data, MIME_TYPES[extension])
    except Exception:
        app.logger.exception("Cloud upload failed")
        flash("Could not save the file to cloud storage. Please try again.", "danger")
        return redirect(url_for("dashboard"))

    # Step 2: save the record in the database
    document = Document(
        title=original_name,
        filename=stored_name,
        file_path=CLOUD_PREFIX + storage_key,
        user_id=current_user.id,
        category_id=category.id if category else None
    )

    try:
        db.session.add(document)
        db.session.commit()

    except Exception:
        db.session.rollback()

        # Remove the cloud file so no orphan is left behind
        try:
            delete_key(storage_key)
        except Exception:
            app.logger.exception("Could not clean up cloud file")

        flash("Something went wrong while uploading.", "danger")
        return redirect(url_for("dashboard"))

    flash("Document uploaded successfully!", "success")
    return redirect(url_for("dashboard"))


# ==========================================
# CREATE CUSTOM CATEGORY
# ==========================================

@app.route("/create-category", methods=["POST"])
@login_required
def create_category():

    name = request.form.get("name", "").strip()

    if not name:
        flash("Category name cannot be empty.", "danger")
        return redirect(url_for("dashboard"))

    if len(name) > 100:
        flash("Category name cannot exceed 100 characters.", "danger")
        return redirect(url_for("dashboard"))

    existing = Category.query.filter(
        Category.user_id == current_user.id,
        db.func.lower(Category.name) == name.lower()
    ).first()

    if existing:
        flash("You already have a category with this name.", "warning")
        return redirect(url_for("dashboard"))

    category = Category(
        name=name,
        user_id=current_user.id
    )

    db.session.add(category)
    db.session.commit()

    flash("Category created successfully!", "success")
    return redirect(url_for("dashboard"))


# ==========================================
# RENAME CATEGORY
# ==========================================

@app.route("/rename-category/<int:category_id>", methods=["POST"])
@login_required
def rename_category(category_id):

    category = Category.query.filter_by(
        id=category_id,
        user_id=current_user.id
    ).first_or_404()

    new_name = request.form.get("name", "").strip()

    if not new_name:
        flash("Category name cannot be empty.", "danger")
        return redirect(url_for("dashboard"))

    if len(new_name) > 100:
        flash("Category name cannot exceed 100 characters.", "danger")
        return redirect(url_for("dashboard"))

    existing = Category.query.filter(
        Category.user_id == current_user.id,
        Category.id != category.id,
        db.func.lower(Category.name) == new_name.lower()
    ).first()

    if existing:
        flash("A category with this name already exists.", "warning")
        return redirect(url_for("dashboard"))

    category.name = new_name
    db.session.commit()

    flash("Category renamed successfully!", "success")
    return redirect(url_for("dashboard"))


# ==========================================
# DELETE CATEGORY
# ==========================================

@app.route("/delete-category/<int:category_id>", methods=["POST"])
@login_required
def delete_category(category_id):

    category = Category.query.filter_by(
        id=category_id,
        user_id=current_user.id
    ).first_or_404()

    # Keep documents, but remove their category assignment
    Document.query.filter_by(
        category_id=category.id,
        user_id=current_user.id
    ).update(
        {"category_id": None},
        synchronize_session=False
    )

    db.session.delete(category)
    db.session.commit()

    flash(
        "Category deleted. Your documents are safe and now uncategorized.",
        "success"
    )

    return redirect(url_for("dashboard"))


# ==========================================
# CHANGE DOCUMENT CATEGORY
# ==========================================

@app.route("/change-category/<int:document_id>", methods=["POST"])
@login_required
def change_category(document_id):

    document = Document.query.filter_by(
        id=document_id,
        user_id=current_user.id
    ).first_or_404()

    category_id = request.form.get("category_id", type=int)

    # Empty selection means Uncategorized
    if category_id is None:
        document.category_id = None

    else:
        category = Category.query.filter_by(
            id=category_id,
            user_id=current_user.id
        ).first()

        if not category:
            flash("Invalid category selected.", "danger")
            return redirect(url_for("dashboard"))

        document.category_id = category.id

    db.session.commit()

    flash("Document category updated!", "success")
    return redirect(url_for("dashboard"))


# ==========================================
# RENAME DOCUMENT
# ==========================================

@app.route("/rename-document/<int:document_id>", methods=["POST"])
@login_required
def rename_document(document_id):
    document = Document.query.filter_by(
        id=document_id,
        user_id=current_user.id
    ).first_or_404()

    new_title = request.form.get("title", "").strip()

    if not new_title:
        flash("Document name cannot be empty.", "danger")
        return redirect(url_for("dashboard"))

    extension = document.filename.rsplit(".", 1)[-1].lower()
    safe_title = secure_filename(new_title)

    if not safe_title:
        flash("Please enter a valid document name.", "danger")
        return redirect(url_for("dashboard"))

    # Keep the original file extension and stored file unchanged.
    if safe_title.lower().endswith("." + extension):
        safe_title = safe_title[:-(len(extension) + 1)]

    safe_title = safe_title[:200 - len(extension) - 1].strip()

    if not safe_title:
        flash("Please enter a valid document name.", "danger")
        return redirect(url_for("dashboard"))

    document.title = f"{safe_title}.{extension}"
    db.session.commit()

    flash("Document renamed successfully!", "success")
    return redirect(url_for("dashboard"))


# ==========================================
# DOCUMENT DOWNLOAD
# ==========================================

@app.route("/download/<int:document_id>")
@login_required
def download_document(document_id):

    document = Document.query.filter_by(
        id=document_id,
        user_id=current_user.id
    ).first_or_404()

    data = get_document_bytes(document)

    if data is None:
        abort(404)

    extension = document.filename.rsplit(".", 1)[-1].lower()

    return send_file(
        io.BytesIO(data),
        mimetype=MIME_TYPES.get(extension, "application/octet-stream"),
        as_attachment=True,
        download_name=document.title
    )


# ==========================================
# DOCUMENT PREVIEW
# ==========================================

@app.route("/preview/<int:document_id>")
@login_required
def preview_document(document_id):

    document = Document.query.filter_by(
        id=document_id,
        user_id=current_user.id
    ).first_or_404()

    extension = document.filename.rsplit(".", 1)[-1].lower()
    mimetype = MIME_TYPES.get(extension)

    if not mimetype:
        abort(404)

    data = get_document_bytes(document)

    if data is None:
        abort(404)

    return send_file(
        io.BytesIO(data),
        mimetype=mimetype,
        as_attachment=False,
        download_name=document.title
    )


# ==========================================
# DOCUMENT DELETE
# ==========================================

@app.route("/delete/<int:document_id>", methods=["POST"])
@login_required
def delete_document(document_id):

    document = Document.query.filter_by(
        id=document_id,
        user_id=current_user.id
    ).first_or_404()

    # Remember where the file lives BEFORE the record is deleted
    stored_in_cloud = is_cloud(document)
    storage_key = cloud_key(document) if stored_in_cloud else None
    local_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        document.filename
    )

    # Step 1: remove the database record first
    try:
        db.session.delete(document)
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash("Could not delete the document. Please try again.", "danger")
        return redirect(url_for("dashboard"))

    # Step 2: only after that, remove the file itself
    try:
        if stored_in_cloud:
            delete_key(storage_key)
        elif os.path.isfile(local_path):
            os.remove(local_path)
    except Exception:
        # The record is already gone, a leftover file is harmless
        app.logger.exception("Could not remove the stored file")

    flash("Document deleted successfully!", "success")
    return redirect(url_for("dashboard"))


# ==========================================
# USER LOGOUT
# ==========================================

@app.route("/logout", methods=["POST"])
@login_required
def logout():

    logout_user()

    flash("You have logged out successfully.", "success")
    return redirect(url_for("home"))


# ==========================================
# ABOUT PAGE
# ==========================================

@app.route("/about")
def about():
    return "DocuVault - Smart Document Management System"


# ==========================================
# CSRF ERROR (expired or missing form code)
# ==========================================

@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    flash("Your page expired. Please try again.", "warning")
    return redirect(request.referrer or url_for("home"))


# ==========================================
# TOO MANY ATTEMPTS + SAFER BROWSER HEADERS
# ==========================================

@app.errorhandler(429)
def too_many_requests(error):
    flash("Too many attempts. Please wait a minute and try again.", "warning")
    return redirect(url_for("login"))


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


# ==========================================
# FILE SIZE ERROR
# ==========================================

@app.errorhandler(413)
def file_too_large(error):
    flash("File is too large. Maximum allowed size is 10 MB.", "danger")
    return redirect(url_for("dashboard"))


# ==========================================
# RUN APPLICATION
# ==========================================

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
