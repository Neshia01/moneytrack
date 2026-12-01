from datetime import date, datetime
import calendar

from assistant.config import TIMEZONE
from assistant.database import get_readonly_connection


def _resolve_month(month=None):
    """Return a validated YYYY-MM month string."""
    if month is None:
        month = datetime.now(TIMEZONE).strftime("%Y-%m")

    try:
        datetime.strptime(month, "%Y-%m")
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "Format bulan harus YYYY-MM, contoh 2026-12."
        ) from exc

    return month


def _month_range(month):
    """Return the inclusive start and exclusive next-month date."""
    year, month_number = map(int, month.split("-"))

    start = date(year, month_number, 1)

    if month_number == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month_number + 1, 1)

    return start.isoformat(), next_month.isoformat()


def get_wallet_balances():
    """
    Calculate each wallet balance using:
    initial balance + income - expenses + incoming transfers
    - outgoing transfers.
    """
    connection = get_readonly_connection()

    try:
        rows = connection.execute("""
            SELECT
                ms.id,
                ms.name,
                ms.initial_balance,

                ms.initial_balance
                + COALESCE((
                    SELECT SUM(
                        CASE
                            WHEN t.type = 'income' THEN a.amount
                            WHEN t.type = 'expense' THEN -a.amount
                            ELSE 0
                        END
                    )
                    FROM transaction_allocations a
                    JOIN transactions t
                        ON t.id = a.transaction_id
                    WHERE a.source_id = ms.id
                ), 0)

                + COALESCE((
                    SELECT SUM(mt.amount)
                    FROM money_transfers mt
                    WHERE mt.destination_id = ms.id
                ), 0)

                - COALESCE((
                    SELECT SUM(mt.amount)
                    FROM money_transfers mt
                    WHERE mt.source_id = ms.id
                ), 0) AS balance

            FROM money_sources ms
            ORDER BY ms.id
        """).fetchall()

        wallets = [dict(row) for row in rows]

        return {
            "wallets": wallets,
            "total_balance": sum(
                wallet["balance"] for wallet in wallets
            )
        }

    finally:
        connection.close()


def get_monthly_summary(month=None):
    """Calculate monthly income, expenses, and net cash flow."""
    month = _resolve_month(month)
    start_date, next_date = _month_range(month)

    connection = get_readonly_connection()

    try:
        row = connection.execute("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN type = 'income'
                    THEN amount ELSE 0 END
                ), 0) AS income,

                COALESCE(SUM(
                    CASE WHEN type = 'expense'
                    THEN amount ELSE 0 END
                ), 0) AS expense,

                COUNT(*) AS transaction_count

            FROM transactions
            WHERE date >= ? AND date < ?
        """, (start_date, next_date)).fetchone()

        income = row["income"]
        expense = row["expense"]

        return {
            "month": month,
            "income": income,
            "expense": expense,
            "net": income - expense,
            "transaction_count": row["transaction_count"]
        }

    finally:
        connection.close()


def get_largest_expense_category(month=None):
    """Find the category with the highest expense in a month."""
    month = _resolve_month(month)
    start_date, next_date = _month_range(month)

    connection = get_readonly_connection()

    try:
        row = connection.execute("""
            SELECT
                c.id AS category_id,
                c.name AS category_name,
                SUM(t.amount) AS total

            FROM transactions t
            JOIN categories c
                ON c.id = t.category_id

            WHERE t.type = 'expense'
              AND t.date >= ?
              AND t.date < ?

            GROUP BY c.id, c.name
            ORDER BY total DESC
            LIMIT 1
        """, (start_date, next_date)).fetchone()

        return dict(row) if row else None

    finally:
        connection.close()


def get_budget_status(month=None):
    """
    Calculate budget usage for every expense category.

    Spending includes categories without a defined budget,
    matching the existing MoneyTrack budget calculation.
    """
    month = _resolve_month(month)
    start_date, next_date = _month_range(month)

    connection = get_readonly_connection()

    try:
        rows = connection.execute("""
            SELECT
                c.id AS category_id,
                c.name AS category_name,
                COALESCE(b.amount, 0) AS budget_amount,
                COALESCE(e.spent_amount, 0) AS spent_amount

            FROM categories c

            LEFT JOIN budgets b
                ON b.category_id = c.id
               AND b.month = ?

            LEFT JOIN (
                SELECT
                    category_id,
                    SUM(amount) AS spent_amount
                FROM transactions
                WHERE type = 'expense'
                  AND date >= ?
                  AND date < ?
                GROUP BY category_id
            ) e
                ON e.category_id = c.id

            WHERE c.type = 'expense'
            ORDER BY c.name
        """, (month, start_date, next_date)).fetchall()

        categories = []

        for row in rows:
            budget = row["budget_amount"]
            spent = row["spent_amount"]

            if budget <= 0:
                status = "not-set"
                percentage = 0
            else:
                percentage = (spent / budget) * 100

                if percentage >= 100:
                    status = "exceeded"
                elif percentage >= 80:
                    status = "warning"
                else:
                    status = "safe"

            categories.append({
                "category_id": row["category_id"],
                "category_name": row["category_name"],
                "budget_amount": budget,
                "spent_amount": spent,
                "remaining": budget - spent,
                "percentage": percentage,
                "status": status
            })

        total_budget = sum(
            item["budget_amount"] for item in categories
        )

        # Includes spending from categories without a budget.
        total_spent = sum(
            item["spent_amount"] for item in categories
        )

        total_remaining = total_budget - total_spent

        total_percentage = (
            total_spent / total_budget * 100
            if total_budget > 0 else 0
        )

        return {
            "month": month,
            "categories": categories,
            "total_budget": total_budget,
            "total_spent": total_spent,
            "total_remaining": total_remaining,
            "total_percentage": total_percentage
        }

    finally:
        connection.close()


def get_debt_summary():
    """Summarize outstanding debts and receivables."""
    connection = get_readonly_connection()

    try:
        rows = connection.execute("""
            SELECT
                type,
                COUNT(*) AS item_count,
                COALESCE(SUM(remaining_amount), 0) AS remaining_total

            FROM debts
            WHERE status = 'active'
            GROUP BY type
        """).fetchall()

        result = {
            "debt_total": 0,
            "debt_count": 0,
            "receivable_total": 0,
            "receivable_count": 0
        }

        for row in rows:
            if row["type"] == "debt":
                result["debt_total"] = row["remaining_total"]
                result["debt_count"] = row["item_count"]

            elif row["type"] == "receivable":
                result["receivable_total"] = row["remaining_total"]
                result["receivable_count"] = row["item_count"]

        return result

    finally:
        connection.close()


def get_monthly_overview(month=None):
    """Collect all financial information for chatbot responses."""
    month = _resolve_month(month)

    summary = get_monthly_summary(month)
    wallets = get_wallet_balances()
    largest_category = get_largest_expense_category(month)
    budgets = get_budget_status(month)
    debts = get_debt_summary()

    return {
        "month": month,
        "summary": summary,
        "wallets": wallets,
        "largest_expense_category": largest_category,
        "budgets": budgets,
        "debts": debts
    }
