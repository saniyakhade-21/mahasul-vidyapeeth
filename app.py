import os, json, uuid, re, secrets, hashlib, hmac, urllib.request, urllib.error
from urllib.parse import urlsplit, quote
from datetime import datetime, timezone
from functools import wraps
from flask import Flask, Response, render_template, request, redirect, url_for, flash, session, abort
from werkzeug.utils import secure_filename
from werkzeug.security import check_password_hash
from dotenv import load_dotenv

load_dotenv()
app = Flask(__name__)
SECRET_KEY = os.getenv("FLASK_SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("FLASK_SECRET_KEY is required. Set it in your local .env file or Render environment variables.")
app.secret_key = SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("RENDER") == "true",
)
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024

CATEGORIES = {
    "gr": {"title": "शासन निर्णय", "subtitle": "शासन निर्णय व परिपत्रके", "icon": "bi-file-earmark-text"},
    "judgments": {"title": "महत्त्वपूर्ण न्यायालयीन निर्णय", "subtitle": "महत्त्वाचे न्यायालयीन संदर्भ", "icon": "bi-bank"},
    "ebooks": {"title": "ई-बुक", "subtitle": "अभ्यास व संदर्भासाठी ई-पुस्तके", "icon": "bi-book"},
    "applications": {"title": "अर्ज / परवानग्या", "subtitle": "अर्ज नमुने व आवश्यक कागदपत्रे", "icon": "bi-file-earmark-arrow-down"},
    "articles": {"title": "विविध प्रकारचे लेख", "subtitle": "माहितीपर लेख व मार्गदर्शन", "icon": "bi-journal-richtext"},
    "inspection": {"title": "आवश्यक तपासणी नमुने", "subtitle": "तपासणी नमुने व चेकलिस्ट", "icon": "bi-clipboard-check"},
    "establishment": {"title": "आस्थापनाविषयक बाबी", "subtitle": "आस्थापना व सेवाविषयक माहिती", "icon": "bi-people"},
}
STORE = None
FIREBASE_READY = False

def init_firebase():
    global STORE, BUCKET, FIREBASE_READY
    raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
    if not raw:
        return
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
        if not firebase_admin._apps:
            cred = credentials.Certificate(json.loads(raw))
            firebase_admin.initialize_app(cred)
        STORE = firestore.client()
        FIREBASE_READY = True
    except Exception as exc:
        app.logger.exception("Firebase initialization failed: %s", exc)

init_firebase()

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            flash("कृपया प्रशासक म्हणून लॉगिन करा.", "warning")
            return redirect(url_for("admin_login", next=request.path))
        return fn(*args, **kwargs)
    return wrapper

def collection_docs(collection):
    if not STORE:
        return []
    try:
        docs = STORE.collection(collection).stream()
        items = []
        for doc in docs:
            item = doc.to_dict() or {}
            item["id"] = doc.id
            if item.get("status", "published") == "published":
                items.append(item)
        return sorted(items, key=lambda x: x.get("created_at", ""), reverse=True)
    except Exception:
        app.logger.exception("Could not read collection %s", collection)
        return []

def all_docs(collection, admin=False):
    if not STORE:
        return []
    try:
        items = []
        for doc in STORE.collection(collection).stream():
            item = doc.to_dict() or {}
            item["id"] = doc.id
            if admin or item.get("status", "published") == "published":
                items.append(item)
        return sorted(items, key=lambda x: x.get("created_at", ""), reverse=True)
    except Exception:
        app.logger.exception("Could not read collection %s", collection)
        return []

def save_doc(collection, data, doc_id=None):
    if not STORE:
        raise RuntimeError("Firebase Firestore is not configured. Add FIREBASE_SERVICE_ACCOUNT_JSON.")
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    if not data.get("created_at"):
        data["created_at"] = data["updated_at"]
    ref = STORE.collection(collection)
    if doc_id:
        ref.document(doc_id).set(data, merge=True)
        return doc_id
    new_id = uuid.uuid4().hex
    ref.document(new_id).set(data)
    return new_id

def upload_file(file):
    if not file or not file.filename:
        return ""
    name = secure_filename(file.filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    mime_types = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
    }
    if ext not in mime_types:
        raise ValueError("फक्त PDF, JPG, JPEG किंवा PNG फाइल अपलोड करा.")

    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    bucket_name = os.getenv("SUPABASE_STORAGE_BUCKET", "public-documents").strip()
    if not supabase_url or not supabase_key:
        raise RuntimeError("Supabase Storage configure केलेले नाही. Render मधील SUPABASE_URL आणि SUPABASE_SERVICE_ROLE_KEY तपासा.")
    if not bucket_name:
        raise RuntimeError("SUPABASE_STORAGE_BUCKET मध्ये bucket चे नाव द्या.")

    path = f"{uuid.uuid4().hex}-{name}"
    endpoint = (
        f"{supabase_url}/storage/v1/object/"
        f"{quote(bucket_name, safe='')}/{quote(path, safe='/')}"
    )
    payload = file.read()
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "apikey": supabase_key,
            "Content-Type": mime_types[ext],
            "Cache-Control": "max-age=3600",
            "x-upsert": "false",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            if response.status not in (200, 201):
                raise RuntimeError(f"Supabase upload failed (HTTP {response.status}).")
    except urllib.error.HTTPError as exc:
        app.logger.error("Supabase upload failed with HTTP status %s", exc.code)
        raise RuntimeError(f"Supabase upload अयशस्वी झाले (HTTP {exc.code}). Bucket आणि Render environment तपासा.") from None
    except urllib.error.URLError:
        raise RuntimeError("Supabase शी संपर्क होऊ शकला नाही. पुन्हा प्रयत्न करा.") from None

    return f"{supabase_url}/storage/v1/object/public/{quote(bucket_name, safe='')}/{quote(path, safe='/')}"

@app.context_processor
def inject_globals():
    return {"categories": CATEGORIES, "firebase_ready": FIREBASE_READY, "current_year": datetime.now().year}

@app.route("/")
def home():
    latest = {}
    for key, meta in CATEGORIES.items():
        latest[key] = collection_docs(key)[:3]
    return render_template("index.html", latest=latest)

@app.route("/section/<category>")
def section(category):
    if category not in CATEGORIES:
        abort(404)
    q = request.args.get("q", "").strip().lower()
    items = collection_docs(category)
    if q:
        items = [x for x in items if q in " ".join(str(x.get(k, "")) for k in ("title","description","category","date")).lower()]
    return render_template("section.html", category=category, meta=CATEGORIES[category], items=items, query=request.args.get("q",""))

@app.route("/item/<category>/<doc_id>")
def item_detail(category, doc_id):
    if category not in CATEGORIES:
        abort(404)
    item = None
    if STORE:
        snap = STORE.collection(category).document(doc_id).get()
        if snap.exists:
            item = snap.to_dict()
            item["id"] = snap.id
    if not item or item.get("status", "published") != "published":
        abort(404)
    return render_template("detail.html", item=item, category=category, meta=CATEGORIES[category])

@app.route("/questions", methods=["GET", "POST"])
def questions():
    if request.method == "POST":
        name = request.form.get("name","").strip()
        email = request.form.get("email","").strip()
        subject = request.form.get("subject","").strip()
        message = request.form.get("message","").strip()
        if not name or not subject or not message:
            flash("कृपया आवश्यक माहिती भरा.", "danger")
        elif len(message) > 5000:
            flash("प्रश्न 5000 अक्षरांपेक्षा कमी असावा.", "danger")
        elif STORE:
            try:
                reference_code = secrets.token_urlsafe(24)
                STORE.collection("questions").add({
                    "name": name[:120], "email": email[:200], "subject": subject[:200],
                    "message": message, "status": "new",
                    "reference_hash": hashlib.sha256(reference_code.encode("utf-8")).hexdigest(),
                    "created_at": datetime.now(timezone.utc).isoformat()
                })
                return redirect(url_for("question_status", ref=reference_code))
            except Exception:
                app.logger.exception("Question submission failed")
                flash("प्रश्न सादर करता आला नाही. कृपया नंतर प्रयत्न करा.", "danger")
        else:
            flash("प्रश्न नोंदणी सेवा सध्या उपलब्ध नाही. प्रशासकाशी संपर्क साधा.", "warning")
    return render_template("questions.html")

@app.route("/question-status")
def question_status():
    reference_code = request.args.get("ref", "").strip()
    if not reference_code or len(reference_code) > 100 or not STORE:
        return render_template("question_status.html", item=None, invalid=True)

    reference_hash = hashlib.sha256(reference_code.encode("utf-8")).hexdigest()
    item = None
    questions_ref = STORE.collection("questions")

    # Try Firestore's indexed equality lookup first.
    try:
        matches = questions_ref.where("reference_hash", "==", reference_hash).limit(1).stream()
        doc = next(matches, None)
        if doc:
            item = doc.to_dict() or {}
    except Exception:
        # Keep the exception in Render logs, then try the compatibility lookup below.
        app.logger.exception("Indexed question status lookup failed")

    # Compatibility fallback: older Firestore documents or query/index issues can
    # make the indexed lookup return no match even though the question is saved.
    if item is None:
        try:
            for doc in questions_ref.stream():
                candidate = doc.to_dict() or {}
                stored_hash = candidate.get("reference_hash", "")
                if isinstance(stored_hash, str) and stored_hash and hmac.compare_digest(stored_hash, reference_hash):
                    item = candidate
                    break
        except Exception:
            app.logger.exception("Fallback question status lookup failed")

    return render_template("question_status.html", item=item, invalid=item is None)


@app.route("/contact")
def contact():
    return render_template("contact.html")

@app.route("/search")
def search():
    q = request.args.get("q","").strip().lower()
    results = []
    if q:
        for key, meta in CATEGORIES.items():
            for item in collection_docs(key):
                hay = " ".join(str(item.get(k,"")) for k in ("title","description","category","date")).lower()
                if q in hay:
                    results.append((key, meta, item))
    return render_template("search.html", query=request.args.get("q",""), results=results)

@app.route("/admin/login", methods=["GET","POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password","")
        expected_hash = os.getenv("ADMIN_PASSWORD_HASH")
        expected_plain = os.getenv("ADMIN_PASSWORD")
        valid = check_password_hash(expected_hash, password) if expected_hash else (expected_plain and password == expected_plain)
        if valid:
            session.clear()
            session["is_admin"] = True
            flash("प्रशासक लॉगिन यशस्वी.", "success")
            next_url = request.args.get("next", "")
            # Only allow relative paths; never redirect an administrator to an external site.
            if next_url.startswith("/") and not next_url.startswith("//"):
                parsed = urlsplit(next_url)
                if not parsed.scheme and not parsed.netloc:
                    return redirect(next_url)
            return redirect(url_for("admin_dashboard"))
        flash("पासवर्ड चुकीचा आहे.", "danger")
    return render_template("admin/login.html")

@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("आपण लॉगआउट केले आहे.", "info")
    return redirect(url_for("home"))

@app.route("/admin")
@admin_required
def admin_dashboard():
    counts = {key: len(all_docs(key, admin=True)) for key in CATEGORIES}
    questions_count = len(list(STORE.collection("questions").stream())) if STORE else 0
    return render_template("admin/dashboard.html", counts=counts, questions_count=questions_count)

@app.route("/admin/content/<category>")
@admin_required
def admin_content(category):
    if category not in CATEGORIES:
        abort(404)
    return render_template("admin/content.html", category=category, meta=CATEGORIES[category], items=all_docs(category, admin=True))

@app.route("/admin/content/<category>/new", methods=["GET","POST"])
@app.route("/admin/content/<category>/<doc_id>/edit", methods=["GET","POST"])
@admin_required
def admin_edit_content(category, doc_id=None):
    if category not in CATEGORIES:
        abort(404)
    existing = None
    if doc_id and STORE:
        snap = STORE.collection(category).document(doc_id).get()
        if snap.exists:
            existing = snap.to_dict()
    if request.method == "POST":
        title = request.form.get("title","").strip()
        if not title:
            flash("शीर्षक आवश्यक आहे.", "danger")
            return render_template("admin/edit.html", category=category, meta=CATEGORIES[category], item=existing)
        data = {
            "title": title[:250],
            "description": request.form.get("description","").strip()[:10000],
            "category": request.form.get("subcategory","").strip()[:120],
            "date": request.form.get("date","").strip()[:40],
            "link": request.form.get("link","").strip()[:1000],
            "status": request.form.get("status","published"),
            "file_url": (existing or {}).get("file_url",""),
        }
        try:
            uploaded = request.files.get("document")
            if uploaded and uploaded.filename:
                data["file_url"] = upload_file(uploaded)
            save_doc(category, data, doc_id)
            flash("माहिती जतन केली आहे.", "success")
            return redirect(url_for("admin_content", category=category))
        except Exception as exc:
            app.logger.exception("Content save failed")
            flash(str(exc), "danger")
    return render_template("admin/edit.html", category=category, meta=CATEGORIES[category], item=existing)

@app.route("/admin/content/<category>/<doc_id>/delete", methods=["POST"])
@admin_required
def admin_delete_content(category, doc_id):
    if category not in CATEGORIES:
        abort(404)
    if not STORE:
        flash("Firebase उपलब्ध नाही.", "danger")
    else:
        STORE.collection(category).document(doc_id).delete()
        flash("माहिती हटवली आहे.", "success")
    return redirect(url_for("admin_content", category=category))

@app.route("/admin/questions")
@admin_required
def admin_questions():
    items = []
    if STORE:
        for doc in STORE.collection("questions").stream():
            x = doc.to_dict() or {}
            x["id"] = doc.id
            items.append(x)
        items.sort(key=lambda x: x.get("created_at",""), reverse=True)
    return render_template("admin/questions.html", items=items)

@app.route("/admin/questions/<doc_id>/answer", methods=["POST"])
@admin_required
def answer_question(doc_id):
    if STORE:
        STORE.collection("questions").document(doc_id).set({
            "answer": request.form.get("answer","").strip(),
            "status": "answered"
        }, merge=True)
        flash("उत्तर जतन केले आहे.", "success")
    return redirect(url_for("admin_questions"))

@app.errorhandler(413)
def too_large(_):
    flash("फाइलचा आकार 15 MB पेक्षा कमी असावा.", "danger")
    return redirect(request.referrer or url_for("home"))

@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


@app.route("/sitemap.xml")
def sitemap():
    """List public pages and published content only; never expose admin/private URLs."""
    urls = [url_for("home", _external=True)]
    for endpoint in ("questions", "contact"):
        urls.append(url_for(endpoint, _external=True))
    for category in CATEGORIES:
        urls.append(url_for("section", category=category, _external=True))
        for item in collection_docs(category):
            doc_id = item.get("id")
            if doc_id:
                urls.append(url_for("item_detail", category=category, doc_id=doc_id, _external=True))
    xml_urls = "".join(
        "<url><loc>" + url.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") + "</loc></url>"
        for url in urls
    )
    xml = '<?xml version="1.0" encoding="UTF-8"?>' + '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + xml_urls + "</urlset>"
    return Response(xml, mimetype="application/xml")

@app.route("/robots.txt")
def robots():
    body = (
        "User-agent: *\\n"
        "Allow: /\\n"
        "Disallow: /admin/\\n"
        "Disallow: /question-status\\n"
        "Sitemap: " + url_for("sitemap", _external=True) + "\\n"
    )
    return Response(body, mimetype="text/plain")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=False)
