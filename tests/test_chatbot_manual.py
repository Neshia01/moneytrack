from assistant.chatbot.engine import (
    generate_response,
    get_help_message,
)

questions = [
    "Berapa saldo saya?",
    "Berapa pengeluaran bulan ini?",
    "Berapa pemasukan bulan ini?",
    "Kategori pengeluaran terbesar bulan ini?",
    "Bagaimana status anggaran bulan ini?",
    "Berapa sisa utang dan piutang?",
    "Tampilkan ringkasan 2026-10",
    "Tampilkan ringkasan 2026-11",
    "Halo, apa kabar?",
]

for question in questions:
    print("\n" + "=" * 50)
    print("PERTANYAAN:", question)
    print("-" * 50)
    print(generate_response(question))

print("\n" + "=" * 50)
print("BANTUAN")
print(get_help_message())
