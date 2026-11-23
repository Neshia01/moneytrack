import sqlite3
import calendar
from pathlib import Path
from datetime import date, datetime

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort,
)


# ==========================================
# APPLICATION CONFIGURATION
# ==========================================

app = Flask(__name__)
app.config["SECRET_KEY"] = "moneytrack-development-key"

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "database" / "moneytrack.db"

DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)


# ==========================================
# DATABASE CONNECTION
# ==========================================

def get_db():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# ==========================================
# DATABASE INITIALIZATION
# ==========================================

def init_db():
    connection = get_db()

    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                type TEXT NOT NULL
                    CHECK (type IN ('income', 'expense')),
                UNIQUE(name, type)
            );

            CREATE TABLE IF NOT EXISTS money_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                initial_balance REAL NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                category_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL,
                type TEXT NOT NULL
                    CHECK (type IN ('income', 'expense')),
                date TEXT NOT NULL,
                description TEXT,

                FOREIGN KEY (category_id)
                    REFERENCES categories(id),

                FOREIGN KEY (source_id)
                    REFERENCES money_sources(id)
            );

            CREATE TABLE IF NOT EXISTS budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                month TEXT NOT NULL,

                FOREIGN KEY (category_id)
                    REFERENCES categories(id),

                UNIQUE(category_id, month)
            );

            CREATE TABLE IF NOT EXISTS debts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_name TEXT NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                remaining_amount REAL NOT NULL,
                type TEXT NOT NULL
                    CHECK (type IN ('debt', 'receivable')),
                transaction_date TEXT NOT NULL,
                due_date TEXT,
                description TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                settled_date TEXT
            );

            CREATE TABLE IF NOT EXISTS debt_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                debt_id INTEGER NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                payment_date TEXT NOT NULL,

                FOREIGN KEY (debt_id)
                    REFERENCES debts(id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS transaction_allocations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaction_id INTEGER NOT NULL,
                source_id INTEGER NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                
            FOREIGN KEY (transaction_id)
                REFERENCES transactions(id)
                ON DELETE CASCADE,

            FOREIGN KEY (source_id)
                    REFERENCES money_sources(id),
            
            UNIQUE(transaction_id, source_id)
                );

        """)

        connection.execute("""
            INSERT OR IGNORE INTO transaction_allocations (
                transaction_id,
                source_id,
                amount
            )
            SELECT
                t.id,
                t.source_id,
                t.amount
            FROM transactions t
        """)


        # Default expense categories
        expense_categories = [
            "Makanan",
            "Transportasi",
            "Pendidikan",
            "Belanja",
            "Hiburan",
            "Kesehatan",
            "Tagihan",
            "Lainnya",
        ]

        # Default income categories
        income_categories = [
            "Gaji",
            "Uang Saku",
            "Bonus",
            "Hadiah",
            "Lainnya",
        ]

        for category in expense_categories:
            connection.execute("""
                INSERT OR IGNORE INTO categories (name, type)
                VALUES (?, 'expense')
            """, (category,))

        for category in income_categories:
            connection.execute("""
                INSERT OR IGNORE INTO categories (name, type)
                VALUES (?, 'income')
            """, (category,))

        # Default money source
        connection.execute("""
            INSERT OR IGNORE INTO money_sources (name, initial_balance)
            VALUES ('Tunai', 0)
        """)

        connection.commit()

    finally:
        connection.close()


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def format_currency(value):
    value = value or 0
    return f"Rp {value:,.0f}".replace(",", ".")


def get_categories(transaction_type=None):
    connection = get_db()

    try:
        if transaction_type:
            rows = connection.execute("""
                SELECT *
                FROM categories
                WHERE type = ?
                ORDER BY name ASC
            """, (transaction_type,)).fetchall()
        else:
            rows = connection.execute("""
                SELECT *
                FROM categories
                ORDER BY type, name
            """).fetchall()

        return rows

    finally:
        connection.close()


def get_money_sources():
    connection = get_db()

    try:
        return connection.execute("""
            SELECT *
            FROM money_sources
            ORDER BY name ASC
        """).fetchall()

    finally:
        connection.close()


def get_source_balances(connection=None):
    own_connection = connection is None

    if own_connection:
        connection = get_db()

    try:
        sources = connection.execute("""
            SELECT
                s.id,
                s.name,
                s.initial_balance,

                s.initial_balance
                + COALESCE(
                    SUM(
                        CASE
                            WHEN t.type = 'income'
                                THEN a.amount
                            WHEN t.type = 'expense'
                                THEN -a.amount
                            ELSE 0
                        END
                    ), 0
                ) AS balance

            FROM money_sources s

            LEFT JOIN transaction_allocations a
                ON a.source_id = s.id

            LEFT JOIN transactions t
                ON t.id = a.transaction_id

            GROUP BY s.id
            ORDER BY s.name
        """).fetchall()

        return sources

    finally:
        if own_connection:
            connection.close()


def get_available_balances(connection, exclude_transaction_id=None):
    sources = get_source_balances(connection)

    balances = {}

    for source in sources:
        balance = float(source["balance"])

        # Saat edit, kembalikan alokasi transaksi lama
        if exclude_transaction_id:
            old_allocation = connection.execute("""
                SELECT COALESCE(SUM(amount), 0)
                FROM transaction_allocations
                WHERE transaction_id = ?
                AND source_id = ?
            """, (
                exclude_transaction_id,
                source["id"]
            )).fetchone()[0]

            balance += float(old_allocation)

        balances[source["id"]] = balance

    return balances


@app.context_processor
def inject_sidebar_data():
    sources = get_source_balances()

    total_balance = sum(
        source["balance"] for source in sources
    )

    return {
        "sidebar_sources": sources,
        "sidebar_total_balance": total_balance,
        "format_currency": format_currency
    }



def validate_transaction(form_data):
    title = form_data.get("title", "").strip()
    transaction_type = form_data.get("type", "").strip()
    transaction_date = form_data.get("date", "").strip()
    description = form_data.get("description", "").strip()

    try:
        amount = float(form_data.get("amount", 0))
        category_id = int(form_data.get("category_id", 0))
    except (ValueError, TypeError):
        return None, "Jumlah atau kategori tidak valid."

    if not title:
        return None, "Nama transaksi wajib diisi."

    if amount <= 0:
        return None, "Jumlah transaksi harus lebih dari nol."

    if transaction_type not in ("income", "expense"):
        return None, "Jenis transaksi tidak valid."

    try:
        datetime.strptime(transaction_date, "%Y-%m-%d")
    except ValueError:
        return None, "Tanggal transaksi tidak valid."

    connection = get_db()

    try:
        category = connection.execute("""
            SELECT id
            FROM categories
            WHERE id = ? AND type = ?
        """, (category_id, transaction_type)).fetchone()

    finally:
        connection.close()

    if category is None:
        return None, "Kategori tidak sesuai dengan jenis transaksi."

    return {
        "title": title,
        "amount": amount,
        "category_id": category_id,
        "type": transaction_type,
        "date": transaction_date,
        "description": description,
    }, None


def validate_allocations(
    connection,
    form_data,
    transaction_type,
    total_amount,
    exclude_transaction_id=None
):
    source_ids = form_data.getlist("allocation_source_id[]")
    amounts = form_data.getlist("allocation_amount[]")

    if not source_ids or len(source_ids) != len(amounts):
        return None, "Tambahkan minimal satu sumber uang."

    allocations = []
    used_sources = set()

    for source_id_raw, amount_raw in zip(source_ids, amounts):
        try:
            source_id = int(source_id_raw)
            amount = float(amount_raw)
        except (ValueError, TypeError):
            return None, "Sumber uang atau nominal alokasi tidak valid."

        if amount <= 0:
            return None, "Nominal setiap sumber uang harus lebih dari nol."

        if source_id in used_sources:
            return None, "Sumber uang yang sama tidak boleh dipilih dua kali."

        source = connection.execute("""
            SELECT id FROM money_sources
            WHERE id = ?
        """, (source_id,)).fetchone()

        if source is None:
            return None, "Sumber uang tidak ditemukan."

        used_sources.add(source_id)
        allocations.append({
            "source_id": source_id,
            "amount": amount
        })

    allocation_total = sum(
        item["amount"] for item in allocations
    )

    if abs(allocation_total - total_amount) > 0.001:
        return None, (
            "Total pembagian sumber uang harus sama "
            "dengan nominal transaksi."
        )

    available_balances = get_available_balances(
        connection,
        exclude_transaction_id
    )

    # Pemasukan menambah saldo, jadi tidak perlu validasi saldo.
    if transaction_type == "expense":
        for item in allocations:
            available = available_balances.get(
                item["source_id"], 0
            )

            if item["amount"] > available:
                source_name = connection.execute("""
                    SELECT name FROM money_sources
                    WHERE id = ?
                """, (item["source_id"],)).fetchone()["name"]

                return None, (
                    f"Saldo {source_name} tidak mencukupi. "
                    f"Saldo tersedia: {format_currency(available)}."
                )

    return allocations, None


# ==========================================
# DASHBOARD
# ==========================================

@app.route("/")
def dashboard():
    # Ambil bulan dari URL, contoh: ?month=2026-11
    selected_month = request.args.get(
        "month",
        date.today().strftime("%Y-%m")
    )

    # Validasi format bulan
    try:
        selected_date = datetime.strptime(
            selected_month, "%Y-%m"
        ).date()
    except ValueError:
        selected_date = date.today().replace(day=1)
        selected_month = selected_date.strftime("%Y-%m")

    # Batas awal dan akhir bulan
    year = selected_date.year
    month = selected_date.month

    month_start = selected_date.replace(day=1)

    if month == 12:
        next_month_start = date(year + 1, 1, 1)
    else:
        next_month_start = date(year, month + 1, 1)

    start_date = month_start.isoformat()
    end_date = next_month_start.isoformat()

    connection = get_db()

    try:
        # TOTAL PEMASUKAN BULAN TERPILIH
        income = connection.execute("""
            SELECT COALESCE(SUM(amount), 0)
            FROM transactions
            WHERE type = 'income'
            AND date >= ? AND date < ?
        """, (start_date, end_date)).fetchone()[0]

        # TOTAL PENGELUARAN BULAN TERPILIH
        expense = connection.execute("""
            SELECT COALESCE(SUM(amount), 0)
            FROM transactions
            WHERE type = 'expense'
            AND date >= ? AND date < ?
        """, (start_date, end_date)).fetchone()[0]

        # SALDO KUMULATIF SAMPAI AKHIR BULAN TERPILIH
        initial_balance = connection.execute("""
            SELECT COALESCE(SUM(initial_balance), 0)
            FROM money_sources
        """).fetchone()[0]

        accumulated = connection.execute("""
            SELECT COALESCE(
                SUM(
                    CASE
                        WHEN type = 'income' THEN amount
                        WHEN type = 'expense' THEN -amount
                        ELSE 0
                    END
                ), 0
            )
            FROM transactions
            WHERE date < ?
        """, (end_date,)).fetchone()[0]

        balance = initial_balance + accumulated

        # TRANSAKSI TERBARU BULAN TERPILIH
        recent_rows = connection.execute("""
            SELECT
                t.*,
                c.name AS category
            FROM transactions t
            JOIN categories c ON t.category_id = c.id
            WHERE t.date >= ? AND t.date < ?
            ORDER BY t.date DESC, t.id DESC
            LIMIT 5
        """, (start_date, end_date)).fetchall()

        recent = []

        for row in recent_rows:
            item = dict(row)

            allocations = connection.execute("""
                SELECT
                    s.name AS source_name,
                    a.amount
                FROM transaction_allocations a
                JOIN money_sources s ON a.source_id = s.id
                WHERE a.transaction_id = ?
                ORDER BY a.id
            """, (item["id"],)).fetchall()

            item["allocations"] = [
                dict(allocation) for allocation in allocations
            ]

            recent.append(item)

        # GRAFIK PEMASUKAN DAN PENGELUARAN HARIAN
        daily_rows = connection.execute("""
            SELECT
                CAST(strftime('%d', date) AS INTEGER) AS day,
                SUM(
                    CASE WHEN type = 'income'
                    THEN amount ELSE 0 END
                ) AS income,
                SUM(
                    CASE WHEN type = 'expense'
                    THEN amount ELSE 0 END
                ) AS expense
            FROM transactions
            WHERE date >= ? AND date < ?
            GROUP BY strftime('%d', date)
            ORDER BY day ASC
        """, (start_date, end_date)).fetchall()

        # Siapkan semua tanggal, termasuk hari tanpa transaksi
        total_days = calendar.monthrange(year, month)[1]

        daily_map = {
            row["day"]: {
                "income": row["income"],
                "expense": row["expense"]
            }
            for row in daily_rows
        }

        monthly = []

        for day in range(1, total_days + 1):
            values = daily_map.get(
                day,
                {"income": 0, "expense": 0}
            )

            monthly.append({
                "day": f"{day:02d}",
                "income": values["income"],
                "expense": values["expense"]
            })

        # RINCIAN KATEGORI PENGELUARAN BULAN TERPILIH
        category_rows = connection.execute("""
            SELECT
                c.name AS category,
                SUM(t.amount) AS total
            FROM transactions t
            JOIN categories c ON t.category_id = c.id
            WHERE t.type = 'expense'
            AND t.date >= ? AND t.date < ?
            GROUP BY c.id, c.name
            ORDER BY total DESC
        """, (start_date, end_date)).fetchall()

        categories = [
            dict(row) for row in category_rows
        ]

    finally:
        connection.close()

    return render_template(
        "dashboard.html",
        income=income,
        expense=expense,
        balance=balance,
        recent=recent,
        monthly=monthly,
        categories=categories,
        selected_month=selected_month,
        format_currency=format_currency
    )


# ==========================================
# TRANSACTION HISTORY
# ==========================================


@app.route("/transactions")
def transactions():
    connection = get_db()

    try:
        transaction_rows = connection.execute("""
            SELECT
                t.*,
                c.name AS category
            FROM transactions t
            JOIN categories c ON t.category_id = c.id
            ORDER BY t.date DESC, t.id DESC
        """).fetchall()

        transaction_list = []

        for row in transaction_rows:
            item = dict(row)

            allocations = connection.execute("""
                SELECT
                    s.name AS source_name,
                    a.amount
                FROM transaction_allocations a
                JOIN money_sources s ON a.source_id = s.id
                WHERE a.transaction_id = ?
                ORDER BY a.id
            """, (item["id"],)).fetchall()

            item["allocations"] = [
                dict(allocation) for allocation in allocations
            ]

            transaction_list.append(item)

    finally:
        connection.close()

    return render_template(
        "transactions.html",
        transactions=transaction_list,
        format_currency=format_currency,
    )


# ==========================================
# ADD TRANSACTION
# ==========================================


@app.route("/transaction/add", methods=["GET", "POST"])
def add_transaction():

    if request.method == "POST":
        transaction, error = validate_transaction(request.form)

        if error:
            flash(error, "error")
            return redirect(url_for("add_transaction"))

        connection = get_db()

        try:
            allocations, allocation_error = validate_allocations(
                connection,
                request.form,
                transaction["type"],
                transaction["amount"]
            )

            if allocation_error:
                flash(allocation_error, "error")
                return redirect(url_for("add_transaction"))

            # source_id lama tetap diisi untuk kompatibilitas
            primary_source_id = allocations[0]["source_id"]

            cursor = connection.execute("""
                INSERT INTO transactions (
                    title,
                    amount,
                    category_id,
                    source_id,
                    type,
                    date,
                    description
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                transaction["title"],
                transaction["amount"],
                transaction["category_id"],
                primary_source_id,
                transaction["type"],
                transaction["date"],
                transaction["description"]
            ))

            transaction_id = cursor.lastrowid

            for allocation in allocations:
                connection.execute("""
                    INSERT INTO transaction_allocations (
                        transaction_id,
                        source_id,
                        amount
                    )
                    VALUES (?, ?, ?)
                """, (
                    transaction_id,
                    allocation["source_id"],
                    allocation["amount"]
                ))

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            connection.close()

        flash("Transaksi berhasil ditambahkan!", "success")
        return redirect(url_for("transactions"))

    return render_template(
        "add_transaction.html",
        today=date.today().isoformat(),
        transaction=None,
        categories=get_categories(),
        sources=get_money_sources(),
        allocations=[]
    )


# ==========================================
# EDIT TRANSACTION
# ==========================================


@app.route("/transaction/edit/<int:id>", methods=["GET", "POST"])
def edit_transaction(id):
    connection = get_db()

    try:
        transaction = connection.execute("""
            SELECT
                t.*,
                c.name AS category,
                s.name AS source_name
            FROM transactions t
            JOIN categories c ON t.category_id = c.id
            JOIN money_sources s ON t.source_id = s.id
            WHERE t.id = ?
        """, (id,)).fetchone()

        if transaction is None:
            abort(404)

        if request.method == "POST":
            updated_data, error = validate_transaction(request.form)

            if error:
                flash(error, "error")
                return redirect(url_for("edit_transaction", id=id))

            allocations, allocation_error = validate_allocations(
                connection,
                request.form,
                updated_data["type"],
                updated_data["amount"],
                exclude_transaction_id=id
            )

            if allocation_error:
                flash(allocation_error, "error")
                return redirect(url_for("edit_transaction", id=id))

            try:
                connection.execute("""
                    UPDATE transactions
                    SET
                        title = ?,
                        amount = ?,
                        category_id = ?,
                        source_id = ?,
                        type = ?,
                        date = ?,
                        description = ?
                    WHERE id = ?
                """, (
                    updated_data["title"],
                    updated_data["amount"],
                    updated_data["category_id"],
                    allocations[0]["source_id"],
                    updated_data["type"],
                    updated_data["date"],
                    updated_data["description"],
                    id
                ))

                connection.execute("""
                    DELETE FROM transaction_allocations
                    WHERE transaction_id = ?
                """, (id,))

                for allocation in allocations:
                    connection.execute("""
                        INSERT INTO transaction_allocations (
                            transaction_id,
                            source_id,
                            amount
                        )
                        VALUES (?, ?, ?)
                    """, (
                        id,
                        allocation["source_id"],
                        allocation["amount"]
                    ))

                connection.commit()

            except Exception:
                connection.rollback()
                raise

            flash("Transaksi berhasil diperbarui!", "success")
            return redirect(url_for("transactions"))

        allocations = connection.execute("""
            SELECT source_id, amount
            FROM transaction_allocations
            WHERE transaction_id = ?
            ORDER BY id
        """, (id,)).fetchall()

    finally:
        connection.close()

    return render_template(
        "add_transaction.html",
        transaction=transaction,
        today=date.today().isoformat(),
        categories=get_categories(),
        sources=get_money_sources(),
        allocations=allocations
    )


# ==========================================
# DELETE TRANSACTION
# ==========================================

@app.route("/transaction/delete/<int:id>", methods=["POST"])
def delete_transaction(id):
    connection = get_db()

    try:
        result = connection.execute("""
            DELETE FROM transactions
            WHERE id = ?
        """, (id,))

        connection.commit()

        if result.rowcount == 0:
            flash("Transaksi tidak ditemukan.", "error")
        else:
            flash("Transaksi berhasil dihapus!", "success")

    finally:
        connection.close()

    return redirect(url_for("transactions"))


# ==========================================
# SETTINGS: CATEGORY MANAGEMENT
# ==========================================

@app.route("/settings")
def settings():
    connection = get_db()

    try:
        categories = connection.execute("""
            SELECT
                c.*,
                COUNT(DISTINCT t.id) AS transaction_count,
                COUNT(DISTINCT b.id) AS budget_count
            FROM categories c
            LEFT JOIN transactions t ON t.category_id = c.id
            LEFT JOIN budgets b ON b.category_id = c.id
            GROUP BY c.id
            ORDER BY c.type, c.name
        """).fetchall()

        sources = connection.execute("""
            SELECT
                s.*,
                COUNT(DISTINCT a.transaction_id) AS transaction_count
            FROM money_sources s
            LEFT JOIN transaction_allocations a
                ON a.source_id = s.id
            GROUP BY s.id
            ORDER BY s.name
        """).fetchall()

    finally:
        connection.close()

    return render_template(
        "settings.html",
        categories=categories,
        sources=sources,
        format_currency=format_currency
    )


@app.route("/settings/category/add", methods=["POST"])
def add_category():
    name = request.form.get("name", "").strip()
    category_type = request.form.get("type", "").strip()

    if not name:
        flash("Nama kategori wajib diisi.", "error")
        return redirect(url_for("settings"))

    if category_type not in ("income", "expense"):
        flash("Jenis kategori tidak valid.", "error")
        return redirect(url_for("settings"))

    connection = get_db()

    try:
        connection.execute("""
            INSERT INTO categories (name, type)
            VALUES (?, ?)
        """, (name, category_type))

        connection.commit()
        flash("Kategori berhasil ditambahkan!", "success")

    except sqlite3.IntegrityError:
        flash("Kategori dengan nama tersebut sudah ada.", "error")

    finally:
        connection.close()

    return redirect(url_for("settings"))


@app.route("/settings/category/delete/<int:id>", methods=["POST"])
def delete_category(id):
    connection = get_db()

    try:
        category = connection.execute("""
            SELECT id FROM categories
            WHERE id = ?
        """, (id,)).fetchone()

        if category is None:
            flash("Kategori tidak ditemukan.", "error")
            return redirect(url_for("settings"))

        used_in_transactions = connection.execute("""
            SELECT COUNT(*) FROM transactions
            WHERE category_id = ?
        """, (id,)).fetchone()[0]

        used_in_budgets = connection.execute("""
            SELECT COUNT(*) FROM budgets
            WHERE category_id = ?
        """, (id,)).fetchone()[0]

        if used_in_transactions > 0 or used_in_budgets > 0:
            flash(
                "Kategori tidak dapat dihapus karena masih digunakan.",
                "error"
            )
        else:
            connection.execute("""
                DELETE FROM categories
                WHERE id = ?
            """, (id,))

            connection.commit()
            flash("Kategori berhasil dihapus.", "success")

    finally:
        connection.close()

    return redirect(url_for("settings"))


# ==========================================
# SETTINGS: MONEY SOURCE MANAGEMENT
# ==========================================

@app.route("/settings/source/add", methods=["POST"])
def add_source():
    name = request.form.get("name", "").strip()

    try:
        initial_balance = float(
            request.form.get("initial_balance", 0)
        )
    except (ValueError, TypeError):
        flash("Saldo awal harus berupa angka.", "error")
        return redirect(url_for("settings"))

    if not name:
        flash("Nama sumber uang wajib diisi.", "error")
        return redirect(url_for("settings"))

    if initial_balance < 0:
        flash("Saldo awal tidak boleh negatif.", "error")
        return redirect(url_for("settings"))

    connection = get_db()

    try:
        connection.execute("""
            INSERT INTO money_sources (name, initial_balance)
            VALUES (?, ?)
        """, (name, initial_balance))

        connection.commit()
        flash("Sumber uang berhasil ditambahkan!", "success")

    except sqlite3.IntegrityError:
        flash("Sumber uang dengan nama tersebut sudah ada.", "error")

    finally:
        connection.close()

    return redirect(url_for("settings"))


@app.route("/settings/source/delete/<int:id>", methods=["POST"])
def delete_source(id):
    connection = get_db()

    try:
        source = connection.execute("""
            SELECT id FROM money_sources
            WHERE id = ?
        """, (id,)).fetchone()

        if source is None:
            flash("Sumber uang tidak ditemukan.", "error")
            return redirect(url_for("settings"))

        used_count = connection.execute("""
            SELECT COUNT(*) 
            FROM transaction_allocations
            WHERE source_id = ?
        """, (id,)).fetchone()[0]

        total_sources = connection.execute("""
            SELECT COUNT(*) FROM money_sources
        """).fetchone()[0]

        if used_count > 0:
            flash(
                "Sumber uang tidak dapat dihapus karena masih digunakan transaksi.",
                "error"
            )
        elif total_sources <= 1:
            flash(
                "Minimal harus ada satu sumber uang.",
                "error"
            )
        else:
            connection.execute("""
                DELETE FROM money_sources
                WHERE id = ?
            """, (id,))

            connection.commit()
            flash("Sumber uang berhasil dihapus.", "success")

    finally:
        connection.close()

    return redirect(url_for("settings"))

# ==========================================
# ERROR HANDLING
# ==========================================

@app.errorhandler(404)
def page_not_found(error):
    return "Halaman tidak ditemukan.", 404


# ==========================================
# APPLICATION ENTRY POINT
# ==========================================

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
