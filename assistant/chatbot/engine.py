import re
import logging
from datetime import datetime

from assistant.config import TIMEZONE
from assistant.services import (
    get_wallet_balances,
    get_monthly_summary,
    get_largest_expense_category,
    get_budget_status,
    get_debt_summary,
)


logger = logging.getLogger(__name__)

MONTH_NAMES = {
    1: "Januari",
    2: "Februari",
    3: "Maret",
    4: "April",
    5: "Mei",
    6: "Juni",
    7: "Juli",
    8: "Agustus",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "Desember",
}

MONTH_ALIASES = {
    "januari": 1, "january": 1, "jan": 1,
    "februari": 2, "february": 2, "feb": 2,
    "maret": 3, "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "agustus": 8, "august": 8, "agu": 8, "ags": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "desember": 12, "december": 12, "des": 12, "dec": 12,
}


def format_rupiah(value):
    value = float(value or 0)
    return f"Rp{value:,.0f}".replace(",", ".")


def extract_month(message):
    """
    Mengambil periode bulan dari pesan pengguna.

    Mendukung:
    - 2026-10
    - 10/2026
    - Oktober 2026
    - Oktober
    - bulan ini
    - bulan lalu
    - bulan depan

    Jika tidak ada periode yang disebutkan,
    gunakan bulan berjalan.
    """
    text = message.lower().strip()
    now = datetime.now(TIMEZONE)

    # Format YYYY-MM
    match = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])\b", text)
    if match:
        return match.group(0)

    # Format MM/YYYY
    match = re.search(r"\b(0?[1-9]|1[0-2])/(20\d{2})\b", text)
    if match:
        month_number = int(match.group(1))
        year = int(match.group(2))
        return f"{year:04d}-{month_number:02d}"

    # Periode relatif
    if re.search(r"\b(bulan lalu|bulan kemarin|bulan sebelumnya)\b", text):
        year = now.year
        month = now.month - 1

        if month == 0:
            month = 12
            year -= 1

        return f"{year:04d}-{month:02d}"

    if re.search(r"\b(bulan depan|bulan berikutnya)\b", text):
        year = now.year
        month = now.month + 1

        if month == 13:
            month = 1
            year += 1

        return f"{year:04d}-{month:02d}"

    # Nama bulan, dengan tahun opsional
    for alias in sorted(MONTH_ALIASES, key=len, reverse=True):
        pattern = rf"(?<![a-z]){re.escape(alias)}(?![a-z])"
        match = re.search(pattern, text)

        if match:
            month_number = MONTH_ALIASES[alias]

            year_match = re.search(
                r"\b20\d{2}\b",
                text,
            )

            year = int(year_match.group(0)) if year_match else now.year

            return f"{year:04d}-{month_number:02d}"

    # Default: bulan berjalan
    return now.strftime("%Y-%m")


def format_month(month):
    year, month_number = map(int, month.split("-"))
    return f"{MONTH_NAMES[month_number]} {year}"


def get_wallet_response():
    result = get_wallet_balances()
    wallets = result.get("wallets", [])

    if not wallets:
        return "Belum ada sumber uang yang terdaftar di MoneyTrack."

    lines = ["💰 *Saldo MoneyTrack*", ""]

    for wallet in wallets:
        lines.append(
            f"• {wallet['name']}: "
            f"{format_rupiah(wallet['balance'])}"
        )

    lines.extend([
        "",
        f"*Total saldo: {format_rupiah(result['total_balance'])}*",
    ])

    return "\n".join(lines)


def get_summary_response(month):
    result = get_monthly_summary(month)

    return "\n".join([
        f"📊 *Ringkasan {format_month(month)}*",
        "",
        f"📥 Pemasukan: {format_rupiah(result['income'])}",
        f"📤 Pengeluaran: {format_rupiah(result['expense'])}",
        f"💵 Selisih: {format_rupiah(result['net'])}",
        f"🧾 Jumlah transaksi: {result['transaction_count']}",
    ])


def get_expense_response(month):
    result = get_monthly_summary(month)

    return "\n".join([
        f"📤 *Pengeluaran {format_month(month)}*",
        "",
        f"Total pengeluaran: *{format_rupiah(result['expense'])}*",
        f"Jumlah transaksi: {result['transaction_count']}",
    ])


def get_income_response(month):
    result = get_monthly_summary(month)

    return "\n".join([
        f"📥 *Pemasukan {format_month(month)}*",
        "",
        f"Total pemasukan: *{format_rupiah(result['income'])}*",
    ])


def get_largest_category_response(month):
    result = get_largest_expense_category(month)

    if not result:
        return (
            f"Belum ada data pengeluaran pada "
            f"{format_month(month)}."
        )

    if isinstance(result, dict):
        category = (
            result.get("category_name")
            or result.get("name")
            or result.get("category")
            or "Tidak diketahui"
        )
        amount = (
            result.get("total")
            or result.get("amount")
            or result.get("total_expense")
            or 0
        )
    else:
        return "Data kategori pengeluaran belum dapat ditampilkan."

    return "\n".join([
        "🏷️ *Kategori Pengeluaran Terbesar*",
        f"Periode: {format_month(month)}",
        "",
        f"Kategori: *{category}*",
        f"Total: *{format_rupiah(amount)}*",
    ])


def get_budget_response(month):
    result = get_budget_status(month)
    categories = result.get("categories", [])

    if not categories:
        return "Belum ada kategori pengeluaran yang tersedia."

    status_labels = {
        "safe": "Aman",
        "warning": "Mendekati batas",
        "exceeded": "Melebihi anggaran",
        "not-set": "Belum diatur",
    }

    lines = [
        f"🎯 *Status Anggaran {format_month(month)}*",
        "",
    ]

    for item in categories:
        status = status_labels.get(
            item["status"],
            item["status"],
        )

        lines.append(
            f"• *{item['category_name']}* — {status}\n"
            f"  Pengeluaran: {format_rupiah(item['spent_amount'])}\n"
            f"  Anggaran: {format_rupiah(item['budget_amount'])}"
        )

    lines.extend([
        "",
        f"Total anggaran: {format_rupiah(result['total_budget'])}",
        f"Total pengeluaran: {format_rupiah(result['total_spent'])}",
        f"Sisa anggaran: {format_rupiah(result['total_remaining'])}",
    ])

    return "\n".join(lines)


def get_debt_response():
    result = get_debt_summary()

    return "\n".join([
        "📒 *Ringkasan Utang dan Piutang*",
        "",
        "🔴 *Utang*",
        f"Sisa utang: {format_rupiah(result['debt_total'])}",
        f"Jumlah utang aktif: {result['debt_count']}",
        "",
        "🟢 *Piutang*",
        f"Piutang belum diterima: {format_rupiah(result['receivable_total'])}",
        f"Jumlah piutang aktif: {result['receivable_count']}",
    ])


def detect_intent(message):
    text = message.lower().strip()

    command_map = {
        "/saldo": "wallet",
        "/pengeluaran": "expense",
        "/pemasukan": "income",
        "/kategori": "largest_category",
        "/anggaran": "budget",
        "/utang": "debt",
        "/piutang": "debt",
        "/ringkasan": "summary",
    }

    command = re.match(r"^(/\w+)(?:@\w+)?", text)

    if command:
        intent = command_map.get(command.group(1))
        if intent:
            return intent

    if any(word in text for word in ("anggaran", "budget")):
        return "budget"

    if any(word in text for word in ("utang", "hutang", "piutang")):
        return "debt"

    if any(word in text for word in ("kategori", "terbesar", "paling besar")):
        return "largest_category"

    if any(word in text for word in ("pemasukan", "pendapatan", "income")):
        return "income"

    if any(word in text for word in ("pengeluaran", "belanja", "expense")):
        return "expense"

    if any(word in text for word in ("saldo", "dompet", "uang saya", "uangku")):
        return "wallet"

    if any(word in text for word in ("ringkasan", "laporan", "rekap", "keuangan")):
        return "summary"

    return None


def generate_response(message):
    intent = detect_intent(message)

    if not intent:
        return (
            "Maaf, aku belum memahami pertanyaan tersebut. 😺\n\n"
            "Kamu bisa bertanya tentang saldo, pengeluaran, "
            "pemasukan, anggaran, utang, piutang, atau ringkasan keuangan."
        )

    try:
        month = extract_month(message)

        if intent == "wallet":
            return get_wallet_response()

        if intent == "summary":
            return get_summary_response(month)

        if intent == "expense":
            return get_expense_response(month)

        if intent == "income":
            return get_income_response(month)

        if intent == "largest_category":
            return get_largest_category_response(month)

        if intent == "budget":
            return get_budget_response(month)

        if intent == "debt":
            return get_debt_response()

    except Exception:
        logger.exception("Gagal menghasilkan respons chatbot.")
        return (
            "Maaf, terjadi kendala saat membaca data keuangan. "
            "Silakan coba beberapa saat lagi."
        )

    return "Maaf, pertanyaan tersebut belum dapat diproses."


def get_help_message():
    return (
        "🐱 *MoneyTrack Assistant*\n\n"
        "Aku bisa membantu membaca data keuanganmu.\n\n"
        "*Contoh pertanyaan:*\n"
        "• Berapa saldo saya?\n"
        "• Berapa pengeluaran bulan ini?\n"
        "• Berapa pemasukan bulan ini?\n"
        "• Pengeluaran bulan Oktober 2026?\n"
        "• Ringkasan bulan September 2026?\n"
        "• Kategori pengeluaran terbesar?\n"
        "• Bagaimana status anggaran?\n"
        "• Berapa sisa utang dan piutang?\n\n"
        "*Perintah:*\n"
        "/saldo\n"
        "/pengeluaran Oktober 2026\n"
        "/pemasukan September 2026\n"
        "/kategori Oktober 2026\n"
        "/anggaran Oktober 2026\n"
        "/utang\n"
        "/ringkasan Oktober 2026\n"
        "/help"
    )
