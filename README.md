# महसूल विद्यापीठ — Flask + Firebase

Responsive Marathi revenue-information portal with public pages, search, admin content management, question submissions and Firebase-backed document storage.

## 1. Run locally
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```
Copy `.env.example` to `.env`, set `FLASK_SECRET_KEY`, `ADMIN_PASSWORD`, Firebase service account JSON and Storage bucket, then:
```bash
python app.py
```
Open http://127.0.0.1:5000

## 2. Firebase setup
1. Create a Firebase project at https://console.firebase.google.com/
2. Create a Cloud Firestore database (production mode).
3. Enable Cloud Storage and create a bucket.
4. In Project settings > Service accounts, generate a private key. Keep it secret.
5. Paste the complete service-account JSON into Render's `FIREBASE_SERVICE_ACCOUNT_JSON` environment variable (one line JSON is accepted).
6. Set `FIREBASE_STORAGE_BUCKET` to the exact bucket name shown in Firebase.
7. Create Firestore collections automatically by adding the first item from the admin dashboard.

The app uses Firebase Admin SDK on the server. Do not expose the service-account JSON in frontend JavaScript or GitHub.

## 3. Admin
Visit `/admin/login`. Use the `ADMIN_PASSWORD` environment variable. For stronger password handling, set `ADMIN_PASSWORD_HASH` (Werkzeug password hash); if set, it takes precedence.
Set a long unique password. Only share admin credentials with authorized administrators.

## 4. Render deployment
1. Push this project to a private GitHub repository.
2. In Render choose New > Blueprint and connect the repository, or create a Web Service.
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app`
5. Add environment variables: `FLASK_SECRET_KEY`, `ADMIN_PASSWORD` (or `ADMIN_PASSWORD_HASH`), `FIREBASE_SERVICE_ACCOUNT_JSON`, `FIREBASE_STORAGE_BUCKET`.
6. Deploy and test `/`, `/admin/login`, uploads and question submissions.

## 5. Important production notes
- Firebase must be configured before adding content. Without Firebase, public pages show empty states and admin writes are disabled.
- Uploaded files are stored in Firebase Storage; the app does not rely on Render's temporary local filesystem.
- The current sample makes uploaded public documents readable by anyone who has the link. Upload only documents approved for public distribution. Do not upload personal, confidential, restricted or unpublished government records.
- Configure Firestore rules and IAM carefully. The Admin SDK bypasses Firestore client security rules; protect service-account credentials and Render environment variables.
- The app is a starter portal. Before official public launch, verify all government documents, add the correct official branding/contact details, privacy notice, accessibility review and backups.
- Admin login is a single shared password for this initial version. For multiple administrators, use Firebase Authentication with individual accounts and role-based access.


### Firebase Storage billing note
- As of February 3, 2026, Cloud Storage for Firebase requires the Blaze pay-as-you-go plan to create or access Firebase Storage buckets. Some Google Cloud Storage locations have an Always Free usage tier, but usage beyond free allowances can incur charges. Set budget alerts and get the account owner's approval before enabling billing.
- Firestore and Storage are separate Firebase services. This app needs Firestore for records and Storage for uploaded files.
