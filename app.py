import sqlite3
import calendar
import math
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

            CREATE TABLE IF NOT EXISTS money_transfers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                destination_id INTEGER NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                transfer_date TEXT NOT NULL,
                description TEXT,

                CHECK (source_id != destination_id),

                FOREIGN KEY (source_id)
                    REFERENCES money_sources(id),

                FOREIGN KEY (destination_id)
                    REFERENCES money_sources(id)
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

                + COALESCE((
                    SELECT SUM(
                        CASE
                            WHEN t.type = 'income'
                                THEN a.amount
                            WHEN t.type = 'expense'
                                THEN -a.amount
                            ELSE 0
                        END
                    )
                    FROM transaction_allocations a
                    JOIN transactions t
                        ON t.id = a.transaction_id
                    WHERE a.source_id = s.id
                ), 0)

                + COALESCE((
                    SELECT SUM(mt.amount)
                    FROM money_transfers mt
                    WHERE mt.destination_id = s.id
                ), 0)

                - COALESCE((
                    SELECT SUM(mt.amount)
                    FROM money_transfers mt
                    WHERE mt.source_id = s.id
                ), 0)
                    
                AS balance

            FROM money_sources s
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


def redirect_to_transfers(month=None, edit_id=None):
    if month:
        return redirect(
            url_for("transfers", month=month, edit=edit_id)
            if edit_id
            else url_for("transfers", month=month)
        )

    return redirect(
        url_for("transfers", edit=edit_id)
        if edit_id
        else url_for("transfers")
    )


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
# FINANCIAL INSIGHTS
# ==========================================

@app.route("/insights")
def insights():
    selected_month = request.args.get(
        "month",
        date.today().strftime("%Y-%m")
    )

    # Validasi bulan yang dipilih
    try:
        selected_date = datetime.strptime(
            selected_month, "%Y-%m"
        ).date()
    except ValueError:
        selected_date = date.today().replace(day=1)
        selected_month = selected_date.strftime("%Y-%m")

    month_start = selected_date.replace(day=1)

    # Awal bulan berikutnya
    if selected_date.month == 12:
        next_month = date(selected_date.year + 1, 1, 1)
    else:
        next_month = date(
            selected_date.year,
            selected_date.month + 1,
            1
        )

    # Awal bulan sebelumnya
    if selected_date.month == 1:
        previous_month = date(selected_date.year - 1, 12, 1)
    else:
        previous_month = date(
            selected_date.year,
            selected_date.month - 1,
            1
        )

    # Awal periode tren enam bulan
    month_index = (
        selected_date.year * 12
        + selected_date.month - 1
        - 5
    )
    trend_year, trend_month_index = divmod(month_index, 12)
    trend_start = date(
        trend_year,
        trend_month_index + 1,
        1
    )

    connection = get_db()

    try:
        # Ringkasan bulan terpilih
        summary = connection.execute("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN type = 'income'
                    THEN amount ELSE 0 END
                ), 0) AS income,

                COALESCE(SUM(
                    CASE WHEN type = 'expense'
                    THEN amount ELSE 0 END
                ), 0) AS expense

            FROM transactions
            WHERE date >= ? AND date < ?
        """, (
            month_start.isoformat(),
            next_month.isoformat()
        )).fetchone()

        income = summary["income"]
        expense = summary["expense"]
        net_amount = income - expense

        # Ringkasan bulan sebelumnya
        previous_summary = connection.execute("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN type = 'income'
                    THEN amount ELSE 0 END
                ), 0) AS income,

                COALESCE(SUM(
                    CASE WHEN type = 'expense'
                    THEN amount ELSE 0 END
                ), 0) AS expense

            FROM transactions
            WHERE date >= ? AND date < ?
        """, (
            previous_month.isoformat(),
            month_start.isoformat()
        )).fetchone()

        previous_income = previous_summary["income"]
        previous_expense = previous_summary["expense"]

        # Persentase perubahan dibanding bulan sebelumnya
        def calculate_change(current, previous):
            if previous == 0:
                return 0 if current == 0 else None

            return round(
                ((current - previous) / previous) * 100,
                1
            )

        income_change = calculate_change(
            income, previous_income
        )
        expense_change = calculate_change(
            expense, previous_expense
        )

        # Data tren enam bulan
        trend_rows = connection.execute("""
            SELECT
                strftime('%Y-%m', date) AS month,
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
            GROUP BY strftime('%Y-%m', date)
            ORDER BY month
        """, (
            trend_start.isoformat(),
            next_month.isoformat()
        )).fetchall()

        trend_map = {
            row["month"]: dict(row)
            for row in trend_rows
        }

        month_names = [
            "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
            "Jul", "Agu", "Sep", "Okt", "Nov", "Des"
        ]

        trend = []

        for offset in range(6):
            current_index = (
                trend_start.year * 12
                + trend_start.month - 1
                + offset
            )
            year, month_index = divmod(current_index, 12)
            month_date = date(year, month_index + 1, 1)
            month_key = month_date.strftime("%Y-%m")

            values = trend_map.get(month_key, {})

            trend.append({
                "month": month_key,
                "label": month_names[month_date.month - 1],
                "income": values.get("income", 0),
                "expense": values.get("expense", 0)
            })

        # Pengeluaran berdasarkan kategori
        category_rows = connection.execute("""
            SELECT
                c.name AS category,
                SUM(t.amount) AS total
            FROM transactions t
            JOIN categories c ON c.id = t.category_id
            WHERE t.type = 'expense'
              AND t.date >= ?
              AND t.date < ?
            GROUP BY c.id, c.name
            ORDER BY total DESC
        """, (
            month_start.isoformat(),
            next_month.isoformat()
        )).fetchall()

        categories = [
            dict(row) for row in category_rows
        ]

    finally:
        connection.close()

    category_total = sum(
        item["total"] for item in categories
    )

    for item in categories:
        item["percentage"] = round(
            item["total"] / category_total * 100,
            1
        ) if category_total else 0

    return render_template(
        "insights.html",
        selected_month=selected_month,
        income=income,
        expense=expense,
        net_amount=net_amount,
        income_change=income_change,
        expense_change=expense_change,
        trend=trend,
        categories=categories,
        category_total=category_total,
        format_currency=format_currency
    )


# ==========================================
# TRANSACTION HISTORY
# ==========================================

@app.route("/transactions")
def transactions():
    selected_month = request.args.get(
        "month",
        date.today().strftime("%Y-%m")
    )

    # Validasi format bulan: YYYY-MM
    try:
        year, month = map(int, selected_month.split("-"))

        if len(selected_month) != 7 or not (1 <= month <= 12):
            raise ValueError

        # Batas periode bulan terpilih
        start_date = f"{year:04d}-{month:02d}-01"

        if month == 12:
            end_date = f"{year + 1:04d}-01-01"
        else:
            end_date = f"{year:04d}-{month + 1:02d}-01"

    except (ValueError, TypeError):
        selected_month = date.today().strftime("%Y-%m")
        year, month = map(int, selected_month.split("-"))

        start_date = f"{year:04d}-{month:02d}-01"

        if month == 12:
            end_date = f"{year + 1:04d}-01-01"
        else:
            end_date = f"{year:04d}-{month + 1:02d}-01"

    connection = get_db()

    try:
        transaction_rows = connection.execute("""
            SELECT
                t.*,
                c.name AS category
            FROM transactions t
            JOIN categories c ON t.category_id = c.id
            WHERE t.date >= ?
              AND t.date < ?
            ORDER BY t.date DESC, t.id DESC
        """, (start_date, end_date)).fetchall()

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
        selected_month=selected_month,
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
                (
                    SELECT COUNT(*)
                    FROM transaction_allocations a
                    WHERE a.source_id = s.id
                )
                +
                (
                    SELECT COUNT(*)
                    FROM money_transfers mt
                    WHERE mt.source_id = s.id
                        OR mt.destination_id = s.id
                ) AS transaction_count
            FROM money_sources s
            ORDER BY s.name
        """).fetchall()

    finally:
        connection.close()

    return render_template(
        "settings.html",
        categories=categories,
        sources=sources,
        format_currency=format_currency,
        edit_source_id=request.args.get("edit_source", type=int)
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


@app.route("/settings/source/edit/<int:id>", methods=["POST"])
def edit_source(id):
    name = request.form.get("name", "").strip()
    raw_balance = request.form.get("initial_balance", "").strip()

    # Validasi nama
    if not name:
        flash("Nama sumber uang wajib diisi.", "error")
        return redirect(url_for("settings", edit_source=id))

    if len(name) > 50:
        flash("Nama sumber uang maksimal 50 karakter.", "error")
        return redirect(url_for("settings", edit_source=id))

    # Validasi saldo awal
    try:
        initial_balance = float(raw_balance)
    except (ValueError, TypeError):
        flash("Saldo awal harus berupa angka yang valid.", "error")
        return redirect(url_for("settings", edit_source=id))

    if not math.isfinite(initial_balance) or initial_balance < 0:
        flash(
            "Saldo awal harus berupa angka positif atau nol.",
            "error"
        )
        return redirect(url_for("settings", edit_source=id))

    connection = get_db()

    try:
        connection.execute("BEGIN IMMEDIATE")

        source = connection.execute("""
            SELECT id, initial_balance
            FROM money_sources
            WHERE id = ?
        """, (id,)).fetchone()

        if source is None:
            flash("Sumber uang tidak ditemukan.", "error")
            return redirect(url_for("settings"))

        # Periksa saldo berjalan sebelum perubahan
        current_balances = get_source_balances(connection)

        current_balance = next(
            (
                float(item["balance"])
                for item in current_balances
                if item["id"] == id
            ),
            None
        )

        if current_balance is None:
            flash(
                "Saldo sumber uang tidak dapat diperiksa.",
                "error"
            )
            return redirect(url_for("settings"))

        # Hitung saldo setelah saldo awal diubah
        adjusted_balance = current_balance + (
            initial_balance - float(source["initial_balance"])
        )

        if adjusted_balance < 0:
            flash(
                "Saldo awal tidak dapat dikurangi karena "
                "akan membuat saldo sumber uang menjadi negatif.",
                "error"
            )
            return redirect(url_for("settings", edit_source=id))

        # Simpan perubahan
        connection.execute("""
            UPDATE money_sources
            SET name = ?, initial_balance = ?
            WHERE id = ?
        """, (name, initial_balance, id))

        connection.commit()

        flash(
            "Sumber uang berhasil diperbarui.",
            "success"
        )

    except sqlite3.IntegrityError:
        connection.rollback()
        flash(
            "Nama sumber uang tersebut sudah digunakan.",
            "error"
        )

    except sqlite3.Error:
        connection.rollback()
        flash(
            "Terjadi kesalahan saat memperbarui sumber uang.",
            "error"
        )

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

        used_count += connection.execute("""
            SELECT COUNT(*)
            FROM money_transfers
            WHERE source_id = ?
                OR destination_id = ?
        """, (id, id)).fetchone()[0]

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
# MONEY TRANSFER
# ==========================================


@app.route("/transfers")
def transfers():
    selected_month = request.args.get(
        "month",
        date.today().strftime("%Y-%m")
    )

    # Validasi format bulan
    try:
        selected_date = datetime.strptime(
            selected_month, "%Y-%m"
        ).date()

        if selected_date.strftime("%Y-%m") != selected_month:
            raise ValueError

    except ValueError:
        selected_month = date.today().strftime("%Y-%m")
        selected_date = date.today().replace(day=1)

    # Tentukan batas awal dan akhir bulan
    start_date = selected_date.replace(day=1)

    if selected_date.month == 12:
        end_date = date(selected_date.year + 1, 1, 1)
    else:
        end_date = date(
            selected_date.year,
            selected_date.month + 1,
            1
        )

    connection = get_db()

    try:
        # Ambil riwayat transfer sesuai bulan terpilih
        transfer_history = connection.execute("""
            SELECT
                mt.*,
                source.name AS source_name,
                destination.name AS destination_name
            FROM money_transfers mt
            JOIN money_sources source
                ON source.id = mt.source_id
            JOIN money_sources destination
                ON destination.id = mt.destination_id
            WHERE mt.transfer_date >= ?
              AND mt.transfer_date < ?
            ORDER BY mt.transfer_date DESC, mt.id DESC
        """, (
            start_date.isoformat(),
            end_date.isoformat()
        )).fetchall()

        sources = connection.execute("""
            SELECT id, name
            FROM money_sources
            ORDER BY name ASC
        """).fetchall()

        edit_id = request.args.get("edit", type=int)
        selected_transfer = None

        if edit_id:
            selected_transfer = connection.execute("""
                SELECT *
                FROM money_transfers
                WHERE id = ?
            """, (edit_id,)).fetchone()

            if selected_transfer is None:
                abort(404)

    finally:
        connection.close()

    return render_template(
        "transfers.html",
        transfers=transfer_history,
        sources=sources,
        selected_transfer=selected_transfer,
        selected_month=selected_month,
        today=date.today().isoformat()
    )

@app.route("/transfers/add", methods=["POST"])
def add_transfer():
    source_id = request.form.get("source_id", type=int)
    destination_id = request.form.get("destination_id", type=int)
    transfer_date = request.form.get("transfer_date", "").strip()
    description = request.form.get("description", "").strip()

    try:
        amount = float(request.form.get("amount", ""))
    except (ValueError, TypeError):
        flash("Nominal transfer harus berupa angka.", "error")
        return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

    if not math.isfinite(amount) or amount <= 0:
        flash("Nominal transfer harus lebih dari Rp0.", "error")
        return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

    if not source_id or not destination_id:
        flash("Pilih sumber dana asal dan tujuan.", "error")
        return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

    if source_id == destination_id:
        flash("Sumber dana asal dan tujuan tidak boleh sama.", "error")
        return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

    try:
        parsed_date = datetime.strptime(
            transfer_date, "%Y-%m-%d"
        ).date()

        if parsed_date.isoformat() != transfer_date:
            raise ValueError

    except (ValueError, TypeError):
        flash("Tanggal transfer tidak valid.", "error")
        return redirect_to_transfers(
            request.form.get("month", "").strip()
        )
    connection = get_db()

    try:
        connection.execute("BEGIN IMMEDIATE")

        source = connection.execute("""
            SELECT id
            FROM money_sources
            WHERE id = ?
        """, (source_id,)).fetchone()

        destination = connection.execute("""
            SELECT id
            FROM money_sources
            WHERE id = ?
        """, (destination_id,)).fetchone()

        if source is None or destination is None:
            connection.rollback()
            flash("Sumber dana tidak ditemukan.", "error")
            return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

        balances = get_source_balances(connection)

        source_balance = next(
            (
                float(item["balance"])
                for item in balances
                if item["id"] == source_id
            ),
            0
        )

        if amount > source_balance:
            connection.rollback()
            flash(
                "Saldo sumber dana asal tidak mencukupi.",
                "error"
            )
            return redirect_to_transfers(
            request.form.get("month", "").strip()
        )
        connection.execute("""
            INSERT INTO money_transfers (
                source_id,
                destination_id,
                amount,
                transfer_date,
                description
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            source_id,
            destination_id,
            amount,
            transfer_date,
            description
        ))

        connection.commit()
        flash("Transfer berhasil ditambahkan!", "success")

    except sqlite3.Error:
        connection.rollback()
        flash(
            "Terjadi kesalahan saat menyimpan transfer.",
            "error"
        )

    finally:
        connection.close()

    return redirect_to_transfers(
            request.form.get("month", "").strip()
        )


@app.route("/transfers/edit/<int:id>", methods=["POST"])
def edit_transfer(id):
    source_id = request.form.get("source_id", type=int)
    destination_id = request.form.get("destination_id", type=int)
    transfer_date = request.form.get("transfer_date", "").strip()
    description = request.form.get("description", "").strip()
    selected_month = request.form.get("month", "").strip()

    try:
        amount = float(request.form.get("amount", ""))
    except (ValueError, TypeError):
        flash("Nominal transfer harus berupa angka.", "error")
        return redirect_to_transfers(selected_month, edit_id=id)

    if not math.isfinite(amount) or amount <= 0:
        flash("Nominal transfer harus lebih dari Rp0.", "error")
        return redirect_to_transfers(selected_month, edit_id=id)

    if not source_id or not destination_id:
        flash("Pilih sumber dana asal dan tujuan.", "error")
        return redirect_to_transfers(selected_month, edit_id=id)

    if source_id == destination_id:
        flash("Sumber dana asal dan tujuan tidak boleh sama.", "error")
        return redirect_to_transfers(selected_month, edit_id=id)

    try:
        parsed_date = datetime.strptime(
            transfer_date, "%Y-%m-%d"
        ).date()

        if parsed_date.isoformat() != transfer_date:
            raise ValueError

    except (ValueError, TypeError):
        flash("Tanggal transfer tidak valid.", "error")
        return redirect_to_transfers(selected_month, edit_id=id)

    connection = get_db()

    try:
        connection.execute("BEGIN IMMEDIATE")

        old_transfer = connection.execute("""
            SELECT *
            FROM money_transfers
            WHERE id = ?
        """, (id,)).fetchone()

        if old_transfer is None:
            connection.rollback()
            flash("Transfer tidak ditemukan.", "error")
            return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

        source = connection.execute("""
            SELECT id
            FROM money_sources
            WHERE id = ?
        """, (source_id,)).fetchone()

        destination = connection.execute("""
            SELECT id
            FROM money_sources
            WHERE id = ?
        """, (destination_id,)).fetchone()

        if source is None or destination is None:
            connection.rollback()
            flash("Sumber dana tidak ditemukan.", "error")
            return redirect_to_transfers(selected_month, edit_id=id)

        balances = get_source_balances(connection)

        source_balance = next(
            (
                float(item["balance"])
                for item in balances
                if item["id"] == source_id
            ),
            0
        )

        # Hilangkan sementara pengaruh transfer lama
        if source_id == old_transfer["source_id"]:
            source_balance += float(old_transfer["amount"])

        elif source_id == old_transfer["destination_id"]:
            source_balance -= float(old_transfer["amount"])

        if amount > source_balance:
            connection.rollback()
            flash(
                "Saldo sumber dana asal tidak mencukupi.",
                "error"
            )
            return redirect_to_transfers(selected_month, edit_id=id)

        connection.execute("""
            UPDATE money_transfers
            SET
                source_id = ?,
                destination_id = ?,
                amount = ?,
                transfer_date = ?,
                description = ?
            WHERE id = ?
        """, (
            source_id,
            destination_id,
            amount,
            transfer_date,
            description,
            id
        ))

        connection.commit()
        flash("Transfer berhasil diperbarui!", "success")

    except sqlite3.Error:
        connection.rollback()
        flash(
            "Terjadi kesalahan saat memperbarui transfer.",
            "error"
        )

    finally:
        connection.close()

    return redirect_to_transfers(
            request.form.get("month", "").strip()
        )


@app.route("/transfers/delete/<int:id>", methods=["POST"])
def delete_transfer(id):
    connection = get_db()
    selected_month = request.form.get("month", "").strip()

    try:
        connection.execute("BEGIN IMMEDIATE")

        transfer = connection.execute("""
            SELECT *
            FROM money_transfers
            WHERE id = ?
        """, (id,)).fetchone()

        if transfer is None:
            connection.rollback()
            flash("Riwayat transfer tidak ditemukan.", "error")
            return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

        # Periksa saldo sumber dana tujuan sebelum transfer dihapus.
        balances = get_source_balances(connection)

        destination_balance = next(
            (
                float(source["balance"])
                for source in balances
                if source["id"] == transfer["destination_id"]
            ),
            0
        )

        transfer_amount = float(transfer["amount"])

        if destination_balance < transfer_amount:
            connection.rollback()
            flash(
                "Transfer tidak dapat dihapus karena saldo sumber "
                "dana tujuan tidak mencukupi untuk membatalkannya.",
                "error"
            )
            return redirect_to_transfers(
            request.form.get("month", "").strip()
        )

        connection.execute("""
            DELETE FROM money_transfers
            WHERE id = ?
        """, (id,))

        connection.commit()
        flash("Riwayat transfer berhasil dihapus.", "success")

    except sqlite3.Error:
        connection.rollback()
        flash(
            "Terjadi kesalahan saat menghapus transfer.",
            "error"
        )

    finally:
        connection.close()

    return redirect_to_transfers(
            request.form.get("month", "").strip()
        )


# ==========================================
# BUDGET MANAGEMENT
# ==========================================

@app.route("/budget")
def budget():
    selected_month = request.args.get(
        "month",
        date.today().strftime("%Y-%m")
    )

    # Validasi format bulan
    try:
        datetime.strptime(selected_month, "%Y-%m")
    except ValueError:
        selected_month = date.today().strftime("%Y-%m")

    connection = get_db()

    try:
        budget_data = connection.execute("""
            SELECT
                c.id AS category_id,
                c.name AS category_name,
                b.id AS budget_id,
                COALESCE(b.amount, 0) AS budget_amount,
                COALESCE(SUM(t.amount), 0) AS spent_amount
            FROM categories c

            LEFT JOIN budgets b
                ON b.category_id = c.id
                AND b.month = ?

            LEFT JOIN transactions t
                ON t.category_id = c.id
                AND t.type = 'expense'
                AND substr(t.date, 1, 7) = ?

            WHERE c.type = 'expense'

            GROUP BY c.id, b.id
            ORDER BY c.name
        """, (selected_month, selected_month)).fetchall()

    finally:
        connection.close()

    budgets = []
    total_budget = 0
    total_spent = 0

    for item in budget_data:
        budget_amount = float(item["budget_amount"])
        spent_amount = float(item["spent_amount"])

        remaining = budget_amount - spent_amount

        percentage = (
            (spent_amount / budget_amount) * 100
            if budget_amount > 0 else 0
        )

        if budget_amount == 0:
            status = "not-set"
        elif percentage >= 100:
            status = "exceeded"
        elif percentage >= 80:
            status = "warning"
        else:
            status = "safe"

        budgets.append({
            "category_id": item["category_id"],
            "category_name": item["category_name"],
            "budget_id": item["budget_id"],
            "budget_amount": budget_amount,
            "spent_amount": spent_amount,
            "remaining": remaining,
            "percentage": percentage,
            "progress": min(percentage, 100),
            "status": status
        })

        total_budget += budget_amount
        total_spent += spent_amount

    total_remaining = total_budget - total_spent

    total_percentage = (
        (total_spent / total_budget) * 100
        if total_budget > 0 else 0
    )

    return render_template(
        "budget.html",
        budgets=budgets,
        selected_month=selected_month,
        total_budget=total_budget,
        total_spent=total_spent,
        total_remaining=total_remaining,
        total_percentage=total_percentage,
        format_currency=format_currency
    )


@app.route("/budget/save", methods=["POST"])
def save_budget():
    category_id = request.form.get("category_id", type=int)
    month = request.form.get("month", "").strip()

    try:
        amount = float(request.form.get("amount", 0))
    except (ValueError, TypeError):
        flash("Nominal anggaran harus berupa angka.", "error")
        return redirect(url_for("budget"))

    # Validasi nominal
    if amount <= 0:
        flash("Anggaran harus lebih dari Rp0.", "error")
        return redirect(url_for("budget", month=month))

    # Validasi bulan
    try:
        datetime.strptime(month, "%Y-%m")
    except ValueError:
        flash("Bulan anggaran tidak valid.", "error")
        return redirect(url_for("budget"))

    connection = get_db()

    try:
        category = connection.execute("""
            SELECT id
            FROM categories
            WHERE id = ? AND type = 'expense'
        """, (category_id,)).fetchone()

        if category is None:
            flash("Kategori pengeluaran tidak ditemukan.", "error")
            return redirect(url_for("budget", month=month))

        connection.execute("""
            INSERT INTO budgets (category_id, amount, month)
            VALUES (?, ?, ?)
            ON CONFLICT(category_id, month)
            DO UPDATE SET amount = excluded.amount
        """, (category_id, amount, month))

        connection.commit()
        flash("Anggaran berhasil disimpan!", "success")

    finally:
        connection.close()

    return redirect(url_for("budget", month=month))


@app.route("/budget/delete/<int:id>", methods=["POST"])
def delete_budget(id):
    month = request.form.get("month", "").strip()

    connection = get_db()

    try:
        result = connection.execute("""
            DELETE FROM budgets
            WHERE id = ?
        """, (id,))

        connection.commit()

        if result.rowcount == 0:
            flash("Anggaran tidak ditemukan.", "error")
        else:
            flash("Anggaran berhasil dihapus.", "success")

    finally:
        connection.close()

    return redirect(url_for("budget", month=month))


# ==========================================
# DEBT & RECEIVABLES
# ==========================================

@app.route("/debts")
def debts():
    connection = get_db()

    try:
        debt_list = connection.execute("""
            SELECT
                d.*,
                COALESCE(SUM(p.amount), 0) AS paid_amount,
                CASE
                    WHEN d.status = 'paid' THEN 'paid'
                    WHEN d.due_date IS NOT NULL
                         AND d.due_date < date('now')
                        THEN 'overdue'
                    ELSE 'active'
                END AS display_status
            FROM debts d
            LEFT JOIN debt_payments p ON p.debt_id = d.id
            GROUP BY d.id
            ORDER BY
                CASE WHEN d.status = 'active' THEN 0 ELSE 1 END,
                COALESCE(d.due_date, d.transaction_date) ASC,
                d.id DESC
        """).fetchall()

        debt_total = connection.execute("""
            SELECT COALESCE(SUM(remaining_amount), 0)
            FROM debts
            WHERE type = 'debt' AND status = 'active'
        """).fetchone()[0]

        receivable_total = connection.execute("""
            SELECT COALESCE(SUM(remaining_amount), 0)
            FROM debts
            WHERE type = 'receivable' AND status = 'active'
        """).fetchone()[0]

        active_count = connection.execute("""
            SELECT COUNT(*)
            FROM debts
            WHERE status = 'active'
        """).fetchone()[0]

        paid_count = connection.execute("""
            SELECT COUNT(*)
            FROM debts
            WHERE status = 'paid'
        """).fetchone()[0]

    finally:
        connection.close()

    return render_template(
        "debts.html",
        debts=debt_list,
        debt_total=debt_total,
        receivable_total=receivable_total,
        active_count=active_count,
        paid_count=paid_count,
        today=date.today().isoformat(),
        format_currency=format_currency
    )


# ADD DEBT / RECEIVABLE

@app.route("/debts/add", methods=["POST"])
def add_debt():
    person_name = request.form.get("person_name", "").strip()
    debt_type = request.form.get("type", "").strip()
    transaction_date = request.form.get("transaction_date", "").strip()
    due_date = request.form.get("due_date", "").strip() or None
    description = request.form.get("description", "").strip()

    try:
        amount = float(request.form.get("amount", 0))
    except (ValueError, TypeError):
        flash("Nominal harus berupa angka.", "error")
        return redirect(url_for("debts"))

    if not person_name:
        flash("Nama orang wajib diisi.", "error")
        return redirect(url_for("debts"))

    if amount <= 0:
        flash("Nominal harus lebih dari nol.", "error")
        return redirect(url_for("debts"))

    if debt_type not in ("debt", "receivable"):
        flash("Jenis catatan tidak valid.", "error")
        return redirect(url_for("debts"))

    try:
        transaction_date_obj = datetime.strptime(
            transaction_date, "%Y-%m-%d"
        ).date()

        if due_date:
            due_date_obj = datetime.strptime(
                due_date, "%Y-%m-%d"
            ).date()

            if due_date_obj < transaction_date_obj:
                flash(
                    "Tanggal jatuh tempo tidak boleh sebelum tanggal utang dicatat.",
                    "error"
                )
                return redirect(url_for("debts"))

    except ValueError:
        flash("Tanggal yang dimasukkan tidak valid.", "error")
        return redirect(url_for("debts"))

    connection = get_db()

    try:
        connection.execute("""
            INSERT INTO debts (
                person_name,
                amount,
                remaining_amount,
                type,
                transaction_date,
                due_date,
                description
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            person_name,
            amount,
            amount,
            debt_type,
            transaction_date,
            due_date,
            description
        ))

        connection.commit()
        flash("Catatan berhasil ditambahkan!", "success")

    finally:
        connection.close()

    return redirect(url_for("debts"))


# ==========================================
# EDIT DEBT / RECEIVABLE
# ==========================================

@app.route("/debts/edit/<int:id>", methods=["POST"])
def edit_debt(id):
    person_name = request.form.get("person_name", "").strip()
    transaction_date = request.form.get("transaction_date", "").strip()
    due_date = request.form.get("due_date", "").strip() or None
    description = request.form.get("description", "").strip()

    try:
        new_amount = float(request.form.get("amount", 0))
    except (ValueError, TypeError):
        flash("Nominal harus berupa angka.", "error")
        return redirect(url_for("debts"))

    if not person_name or new_amount <= 0:
        flash("Nama dan nominal harus diisi dengan benar.", "error")
        return redirect(url_for("debts"))

    try:
        transaction_date_obj = datetime.strptime(
            transaction_date, "%Y-%m-%d"
        ).date()

        if due_date:
            due_date_obj = datetime.strptime(
                due_date, "%Y-%m-%d"
            ).date()

            if due_date_obj < transaction_date_obj:
                flash(
                    "Tanggal jatuh tempo tidak boleh sebelum tanggal utang dicatat.",
                    "error"
                )
                return redirect(url_for("debts"))

    except ValueError:
        flash("Tanggal yang dimasukkan tidak valid.", "error")
        return redirect(url_for("debts"))

    connection = get_db()

    try:
        item = connection.execute("""
            SELECT *
            FROM debts
            WHERE id = ?
        """, (id,)).fetchone()

        if item is None:
            flash("Catatan tidak ditemukan.", "error")
            return redirect(url_for("debts"))

        if item["status"] == "paid":
            flash("Catatan yang sudah lunas tidak dapat diedit.", "error")
            return redirect(url_for("debts"))

        already_paid = item["amount"] - item["remaining_amount"]

        if new_amount < already_paid:
            flash(
                "Nominal baru tidak boleh lebih kecil dari total pembayaran.",
                "error"
            )
            return redirect(url_for("debts"))

        new_remaining = new_amount - already_paid

        connection.execute("""
            UPDATE debts
            SET
                person_name = ?,
                amount = ?,
                remaining_amount = ?,
                transaction_date = ?,
                due_date = ?,
                description = ?
            WHERE id = ?
        """, (
            person_name,
            new_amount,
            new_remaining,
            transaction_date,
            due_date,
            description,
            id
        ))

        connection.commit()
        flash("Catatan berhasil diperbarui!", "success")

    finally:
        connection.close()

    return redirect(url_for("debts"))


# ==========================================
# ADD PAYMENT / INSTALLMENT
# ==========================================

@app.route("/debts/payment/<int:id>", methods=["POST"])
def add_debt_payment(id):
    payment_date = request.form.get("payment_date", "").strip()

    try:
        payment_amount = float(request.form.get("amount", 0))
        datetime.strptime(payment_date, "%Y-%m-%d")
    except (ValueError, TypeError):
        flash("Nominal atau tanggal pembayaran tidak valid.", "error")
        return redirect(url_for("debts"))

    if payment_amount <= 0:
        flash("Nominal pembayaran harus lebih dari nol.", "error")
        return redirect(url_for("debts"))

    connection = get_db()

    try:
        item = connection.execute("""
            SELECT *
            FROM debts
            WHERE id = ?
        """, (id,)).fetchone()

        if item is None:
            flash("Catatan tidak ditemukan.", "error")
            return redirect(url_for("debts"))

        if item["status"] == "paid":
            flash("Catatan ini sudah lunas.", "error")
            return redirect(url_for("debts"))

        if payment_amount > item["remaining_amount"]:
            flash(
                "Pembayaran melebihi sisa tagihan.",
                "error"
            )
            return redirect(url_for("debts"))

        new_remaining = round(
            item["remaining_amount"] - payment_amount, 2
        )

        connection.execute("""
            INSERT INTO debt_payments (
                debt_id,
                amount,
                payment_date
            )
            VALUES (?, ?, ?)
        """, (id, payment_amount, payment_date))

        if new_remaining <= 0:
            connection.execute("""
                UPDATE debts
                SET
                    remaining_amount = 0,
                    status = 'paid',
                    settled_date = ?
                WHERE id = ?
            """, (payment_date, id))
        else:
            connection.execute("""
                UPDATE debts
                SET remaining_amount = ?
                WHERE id = ?
            """, (new_remaining, id))

        connection.commit()
        flash("Pembayaran berhasil dicatat!", "success")

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

    return redirect(url_for("debts"))


# ==========================================
# DELETE DEBT / RECEIVABLE
# ==========================================

@app.route("/debts/delete/<int:id>", methods=["POST"])
def delete_debt(id):
    connection = get_db()

    try:
        result = connection.execute("""
            DELETE FROM debts
            WHERE id = ?
        """, (id,))

        connection.commit()

        if result.rowcount == 0:
            flash("Catatan tidak ditemukan.", "error")
        else:
            flash("Catatan berhasil dihapus.", "success")

    finally:
        connection.close()

    return redirect(url_for("debts"))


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
