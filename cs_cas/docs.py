"""
Groups and descriptions for the API docs (/api/docs). Every endpoint's tag must appear in TAG_GROUPS, and every tag
in TAG_GROUPS must be used; common/tests/test_api_structure.py checks this.

Tags are named "<letter><n>. <resource>". The letters follow the field inventory (fields.html, sections A–N). The
audit history and the real-time updates, which fields.html doesn't cover, keep their Plain_Spec letters: Q and O.
"""

SESSION_TAG_DESC = """
Signing in, two-factor verification, refreshing the session and resetting a forgotten password.

A verification context is a short-lived record of who is signing in. It becomes a session once the second factor is
verified.

The sign-in flow:

1. `POST /api/auth/login` with email, password and optional `remember_me` returns a verification context id and the
   user's 2FA device. If there's no device yet, the user sets one up; it must match their `twofa_method`:
    - SMS: `POST /api/auth/2fa/sms/send` creates the device and sends the first code.
    - TOTP: `POST /api/auth/2fa/totp/setup`, then `POST /api/auth/2fa/totp/confirm`.
2. For SMS, `POST /api/auth/2fa/sms/send` with the context id sends a code. TOTP codes come from the user's app.
3. `POST /api/auth/2fa/verify` with the context id and code returns an access token and sets the refresh cookie.
"""

TAG_GROUPS = [
    {"name": "A. Authentication & Profile",
     "tags": ["A1. Login / 2FA / Forgotten Password",
              "A2. My Profile"]},
    {"name": "B. Admin: Users & Roles",
     "tags": ["B1. Users",
              "B2. Roles",
              "B3. Permissions"]},
    {"name": "C. Catalogues: Amenities, Categories, Custom Costs, FX, Reserve & Cancellation",
     "tags": ["C1. Amenities",
              "C2. Cabin Categories",
              "C3. Custom Costs",
              "C4. Exchange Rates",
              "C5. Reserve Settings",
              "C6. Cancellation Policies"]},
    {"name": "D. Ships, Cabins & Interactive Cabin Maps",
     "tags": ["D1. Ships",
              "D2. Cabin Maps",
              "D3. Cabins"]},
    {"name": "E. Routes (Google Places)",
     "tags": ["E1. Routes",
              "E2. Places"]},
    {"name": "F. Seasons & Sailings",
     "tags": ["F1. Seasons",
              "F2. Sailings"]},
    {"name": "G. Pricing (Cost of Ship by Season/Sailing)",
     "tags": ["G1. Pricing Scope & View",
              "G2. Bulk Pricing & Custom Costs",
              "G3. Per-Cabin Overrides",
              "G4. Margins"]},
    {"name": "H. List Pricing (Totals & Drill-down)",
     "tags": ["H1. List Pricing"]},
    {"name": "I. Sell / Reserve / Book (Zoho UC Ref)",
     "tags": ["I1. UC Ref Lookup",
              "I2. Holds",
              "I3. Bookings & Cancellations",
              "I5. Release Requests"]},
    {"name": "J. Discounts & Flash Sales",
     "tags": ["J1. Discounts"]},
    {"name": "K. Import / Export",
     "tags": ["K1. Import",
              "K2. Export"]},
    {"name": "L. Reports & Analytics",
     "tags": ["L1. Reports",
              "L2. Report Schedules"]},
    {"name": "M. Dashboard",
     "tags": ["M2. Dashboard Layout"]},
    {"name": "N. Notifications",
     "tags": ["N1. Browser Push"]},
    {"name": "O. Real-time Updates & Collaborative Locks",
     "tags": ["O1. Collaborative Locks",
              "O2. Real-time Events"]},
    {"name": "Q. Audit History",
     "tags": ["Q1. Audit Log"]},
]

TAGS = [
    {"name": "A1. Login / 2FA / Forgotten Password", "description": SESSION_TAG_DESC},
]
