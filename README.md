# Luxe Hair Studio - Salon Appointment System

A full-stack salon booking platform with a Django REST API, React customer interface, JWT authentication, PostgreSQL support, appointment availability, and an administrator dashboard.

## Architecture

- `frontend/`: React 19, Vite, React Router, Axios, React Hook Form, and React Icons.
- `backend/`: Django 5.2, Django REST Framework, SimpleJWT, drf-spectacular, and Pillow.
- `accounts`: custom user model, registration, profile, JWT, and customer management.
- `hairstyles`: categories and hairstyle catalog.
- `stylists`: stylist profiles and schedules.
- `appointments`: bookings, availability, overlap prevention, and cancellation.
- `dashboard`: role-protected salon statistics.
- PostgreSQL is the production database. SQLite is used automatically when `POSTGRES_DB` is unset.

## Database Relationships

- Users own many Appointments.
- HairstyleCategory owns many Hairstyles.
- Hairstyle belongs to one Category.
- Stylist owns many StylistSchedules and Appointments.
- Appointment belongs to one Customer, Hairstyle, and Stylist.
- Appointment has one or more M-Pesa deposit payment attempts.
- Customers can submit payment proof for admin review; uploaded screenshots are stored privately.
- Customers can archive cancelled appointments from their own dashboard without deleting salon or payment records.
- Booking overlap checks cover only Pending and Confirmed appointments.
- Unpaid Pending bookings release their slot after the 15-minute payment hold; paid Pending bookings continue to block it.
- Stylist rows are locked during booking creation to serialize concurrent requests.

## Local Setup

### 1. Backend

```powershell
cd backend
python -m pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

The API runs at `http://localhost:8000`; Swagger is at `http://localhost:8000/api/docs/`.

### 2. PostgreSQL

Create a PostgreSQL database, then set `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT` in `backend/.env`. Restart Django and run migrations.

To continue using SQLite, leave `POSTGRES_DB` unset.

### 3. Frontend

```powershell
cd frontend
npm.cmd install
copy .env.example .env
npm.cmd run dev
```

The site runs at `http://localhost:5173`.

### 4. Google Sign-up

Create a Google OAuth 2.0 Web client ID and add the same ID to `VITE_GOOGLE_CLIENT_ID` in `frontend/.env` and `GOOGLE_OAUTH_CLIENT_ID` in `backend/.env`. Add both local frontend origins (`http://localhost:5173` and `http://127.0.0.1:5173`) to the client's authorized JavaScript origins, then restart both servers.

### 5. M-Pesa Appointment Deposit

The customer enters the phone number and a whole-KES deposit amount from KES 1 up to the hairstyle price to receive a Safaricom STK Push prompt. The amount remaining after the deposit is due at the salon. Customers can retry a failed prompt from their dashboard. If a deposit was paid outside a working STK callback, the customer can submit the amount paid plus an M-Pesa transaction code, a JPG/PNG/WebP screenshot (up to 5 MB), or both. The submission does not mark the deposit as paid: an admin must check the transaction and amount against M-Pesa records and verify it before the appointment can be confirmed or completed. Admins can reject proof with a note, after which the customer may resubmit. Screenshots are stored outside public media and served only to the booking customer or an admin. Unpaid bookings hold their selected slot for 15 minutes; payments reported after the hold expires or after cancellation are flagged for admin review.

Start with a Daraja sandbox app and add its credentials to `backend/.env`:

```env
MPESA_ENVIRONMENT=sandbox
MPESA_CONSUMER_KEY=your-daraja-consumer-key
MPESA_CONSUMER_SECRET=your-daraja-consumer-secret
MPESA_SHORTCODE=your-sandbox-shortcode
MPESA_PASSKEY=your-sandbox-passkey
MPESA_CALLBACK_TOKEN=generate-a-long-random-token
MPESA_CALLBACK_URL=https://your-public-host/api/payments/mpesa/callback/generate-a-long-random-token/
MPESA_COUNTRY_CODE=254
MPESA_PAYMENT_HOLD_MINUTES=15
MPESA_TRANSACTION_TYPE=CustomerPayBillOnline
```

Replace both callback URL token segments with the same random token. Safaricom must be able to reach this HTTPS callback URL; localhost is not publicly reachable, so use a secure tunnel for local sandbox testing or deploy the backend. The callback validates the token and checkout request ID before updating payment status. Never put Daraja credentials in the frontend or send them in chat.

### 6. Appointment Confirmation Email

Configure an SMTP provider in `backend/.env`:

```env
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_HOST_USER=your-smtp-username
EMAIL_HOST_PASSWORD=your-smtp-password
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
DEFAULT_FROM_EMAIL=Luxe Hair Studio <no-reply@example.com>
```

Replace the example SMTP values with your provider's settings and restart the backend. For Gmail, use an app password rather than your regular account password. When an admin confirms a paid booking, the customer receives an email with the salon, service, date, time, and assigned stylist. The admin can resend the email for an already-confirmed appointment. SMTP failures are logged and surfaced in the dashboard; confirming the booking itself is not rolled back.

Password-reset emails use Mailjet's `MAILJET_FROM_EMAIL` sender independently from appointment SMTP. Add these variables to `backend/.env` and set the same values in your deployment environment:

```env
MAILJET_API_KEY=your-mailjet-api-key
MAILJET_API_SECRET=your-mailjet-api-secret
MAILJET_FROM_EMAIL=Luxe Hair Studio <password-reset@example.com>
```

Verify the `MAILJET_FROM_EMAIL` address with Mailjet. Password-reset emails do not fall back to `DEFAULT_FROM_EMAIL`, which remains the sender for appointment confirmation emails.

## Tests

```powershell
cd backend
python manage.py test
```

```powershell
cd frontend
npm.cmd run build
```

## Main API Routes

- `POST /api/auth/register/`
- `POST /api/auth/login/`
- `POST /api/auth/token/refresh/`
- `POST /api/auth/logout/`
- `GET/PATCH /api/auth/profile/`
- `GET/POST /api/hairstyles/`
- `GET/POST /api/categories/`
- `GET/POST /api/stylists/`
- `GET/POST /api/appointments/`
- `POST /api/appointments/{id}/initiate-mpesa-payment/`
- `POST /api/appointments/{id}/submit-deposit-proof/` (customer, multipart form)
- `GET /api/appointments/{id}/deposit-proof-image/` (customer or admin)
- `POST /api/appointments/{id}/verify-deposit-proof/` (admin)
- `POST /api/appointments/{id}/reject-deposit-proof/` (admin)
- `POST /api/payments/mpesa/callback/{token}/` (Safaricom callback)
- `GET /api/availability/?date=YYYY-MM-DD&stylist_id=1&hairstyle_id=1`
- `GET /api/admin/dashboard/`
