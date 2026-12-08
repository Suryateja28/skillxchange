# SkillxChange

SkillxChange is a Django peer-learning platform where students can teach skills they know and find mentors for skills they want to learn.

## Features

- Student accounts with email OTP verification, mentor profiles, availability, and teachable skills
- Weekly recurring availability in each member's selected timezone, with booking-time conversion and conflict checks
- Member-only profile photos with upload, replacement, and removal
- OTP-based password reset with expiring, single-use verification codes
- Searchable peer mentor directory with skill levels and community ratings
- Learning goals with target dates, notes, and progress tracking
- Private skill-based learning paths with ordered milestones, matching mentors, and admin-curated resources
- Skill-swap credits: newly verified accounts receive 1 starter credit, requesting a session costs 1 credit, declined/cancelled bookings are refunded, and mentors earn 1 credit when a session is completed
- Scheduled study groups with invitations for connected peers and an 8-person limit
- Peer session requests with accept, decline, cancel, and completion actions
- Reviews for completed sessions
- Chat requests that must be accepted before participants can message
- Unread chat badges and near-real-time message updates in accepted conversations
- Private chat attachments, including PDFs and common learning files (10 MB maximum; executable and active-content file types are blocked)
- Personalized mentor suggestions based on a learner's goals
- Django admin for managing users, skills, bookings, and reviews

## Run locally

Python 3.10+ and Django are required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000. Create an account and add teaching skills from **Profile**. Sample skills are included with the initial migration.

To start a chat, open **Chats**, search for the other student by name or username, and choose **Request**. You can also request a chat from a mentor's profile. The other student must accept the request before messages or attachments can be sent. Chat attachments are stored under `private_uploads/` and are only served to conversation participants as downloads.

To create an administrator account:

```powershell
python manage.py createsuperuser
```

Set your timezone and weekly teaching slots from **Profile**. Session request times are entered in the learner's timezone and checked against the mentor's local availability. Pending and accepted sessions reserve time for both participants.

For automatic session reminders, configure Windows Task Scheduler to run `python manage.py send_session_reminders` hourly, with the project directory as the task's **Start in** directory. The command sends a separate reminder to each participant for accepted sessions scheduled within the next 24 hours, showing the time in that recipient's timezone. It uses the configured Django email backend.

## Configuration

The local development settings use SQLite and UTC. Settings can be loaded from a root `.env` file. Account verification and password-reset codes expire after 10 minutes, allow up to five attempts, and can be resent once per minute. To send these emails through Gmail, set `DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `DJANGO_EMAIL_HOST=smtp.gmail.com`, `DJANGO_EMAIL_PORT=587`, `DJANGO_EMAIL_USE_TLS=1`, `DJANGO_EMAIL_HOST_USER` to the Gmail sender address, and `DJANGO_EMAIL_HOST_PASSWORD` to a Gmail App Password. Never use or commit the account's regular password. The `.env` file is ignored by Git; see `.env.example` for the expected settings.

Before deploying, set `DJANGO_SECRET_KEY` to a secure secret, set `DJANGO_DEBUG=0`, and configure `DJANGO_ALLOWED_HOSTS` as a comma-separated list. Configure a production database, email provider, HTTPS, and static-file hosting for deployment. Keep `private_uploads/` outside public static/media serving and use private object storage or equivalent access-controlled storage in production.

## Render demo deployment

The included `render.yaml` defines a free-tier demo web service. Connect this repository to Render and deploy the Blueprint; it installs dependencies, collects static files, and applies migrations at startup. Render's free service has an ephemeral filesystem, so this demo uses SQLite and uploaded private files may be lost on restart or redeploy. Free instances can also spin down when idle. Do not use this setup for persistent user data.

The default email backend writes OTP messages to the service logs rather than delivering them. Configure an SMTP provider using the `DJANGO_EMAIL_*` environment variables before allowing real account signups. For production, use a persistent managed database and private object storage, then migrate existing data and files.
