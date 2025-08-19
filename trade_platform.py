# requirements.txt
# psycopg[binary]
# bcrypt1
import getpass, re, sys
import bcrypt
import psycopg
from uuid import UUID

DSN = "postgresql://postgres:13808821486@localhost:5432/market"

def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()

def check_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())

def register(conn):
    username = input("Choose username: ").strip()
    email = input("Email (optional): ").strip() or None
    pw = getpass.getpass("Password: ")
    pw2 = getpass.getpass("Confirm: ")
    if pw != pw2:
        print("Passwords do not match.")
        return None
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO app_user(username, email, password_hash)
            VALUES (%s,%s,%s)
            ON CONFLICT (username) DO NOTHING
            RETURNING user_id;
        """, (username, email, hash_password(pw)))
        row = cur.fetchone()
        if not row:
            print("Username taken.")
            return None
        conn.commit()
        print("Registered.")
        return row[0]

def login(conn):
    username = input("Username: ").strip()
    pw = getpass.getpass("Password: ")
    with conn.cursor() as cur:
        cur.execute("SELECT user_id, password_hash FROM app_user WHERE username=%s", (username,))
        row = cur.fetchone()
        if not row:
            print("No such user.")
            return None
        uid, pw_hash = row
        if not check_password(pw, pw_hash):
            print("Bad password.")
            return None
        print("Logged in.")
        return uid

def cents_from_price(s: str) -> int:
    s = re.sub(r"[^0-9.]", "", s)
    if s == "": return 0
    return int(round(float(s) * 100))

def sell(conn, user_id):
    title = input("Title: ").strip()
    desc = input("Description: ").strip()
    price_cents = cents_from_price(input("Price (e.g. 25 or 25.00): ").strip())
    pickup = input("Pickup location: ").strip()
    phone = input("Contact phone (optional): ").strip() or None
    email = input("Contact email (optional): ").strip() or None
    note  = input("Note (optional): ").strip() or None

    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO listing(seller_id, title, description, price_cents,
                                pickup_location, contact_phone, contact_email, note)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING listing_id;
        """, (user_id, title, desc, price_cents, pickup, phone, email, note))
        listing_id = cur.fetchone()[0]
        conn.commit()

    # Add images (optional)
    while True:
        path = input("Add image path/URL (blank to stop): ").strip()
        if not path: break
        with conn.cursor() as cur:
            cur.execute("INSERT INTO listing_image(listing_id, url) VALUES (%s,%s)", (listing_id, path))
            conn.commit()

    print(f"Created listing {listing_id}")

def search(conn):
    q = input("Search keywords: ").strip()
    with conn.cursor() as cur:
        cur.execute("""
            WITH s AS (SELECT plainto_tsquery('simple', unaccent(%s)) AS ts)
            SELECT l.listing_id, l.title, l.price_cents, l.created_at
            FROM listing l, s
            WHERE l.search_tsv @@ s.ts
            ORDER BY ts_rank(l.search_tsv, s.ts) DESC, l.created_at DESC
            LIMIT 50;
        """, (q,))
        rows = cur.fetchall()

    if not rows:
        print("No results.")
        return
    for i,(lid,title,price,created) in enumerate(rows,1):
        print(f"{i:>2}. {title}  ${price/100:.2f}  ({lid})")

    pick = input("Enter listing_id to view (or blank): ").strip()
    if not pick: return
    try:
        UUID(pick)
    except:
        print("Invalid id.")
        return

    with conn.cursor() as cur:
        cur.execute("""
            SELECT l.*, ARRAY(SELECT url FROM listing_image WHERE listing_id=l.listing_id ORDER BY created_at) AS images
            FROM listing l WHERE listing_id=%s
        """, (pick,))
        row = cur.fetchone()
        if not row:
            print("Listing not found (maybe sold).")
            return

    title = row[2]; desc = row[3]; price = row[4]; pickup = row[5]
    phone = row[6]; email = row[7]; note = row[8]; images = row[-1]
    print("\n--- Listing Details ---")
    print("Title:", title)
    print("Price: $", f"{price/100:.2f}")
    print("Pickup:", pickup)
    print("Phone:", phone)
    print("Email:", email)
    print("Note:", note)
    print("Images:", images)

    if input("Buy this? (y/N): ").strip().lower() == "y":
        with conn.cursor() as cur:
            cur.execute("SELECT mark_listing_sold(%s);", (pick,))
            conn.commit()
        print("Marked as sold. Contact the seller to arrange payment/pickup.")

def main():
    with psycopg.connect(DSN) as conn:
        while True:
            print("\n1) Register  2) Login  3) Quit")
            c = input("> ").strip()
            if c == "1":
                register(conn)
            elif c == "2":
                uid = login(conn)
                if not uid: continue
                while True:
                    print("\nA) Sell   B) Buy   C) Logout")
                    d = input("> ").strip().lower()
                    if d == "a": sell(conn, uid)
                    elif d == "b": search(conn)
                    elif d == "c": break
            else:
                break

if __name__ == "__main__":
    main()
