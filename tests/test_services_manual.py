from assistant.services import (
    get_wallet_balances,
    get_monthly_summary,
    get_largest_expense_category,
    get_budget_status,
    get_debt_summary,
    get_monthly_overview,
)


def main():
    print("\n=== WALLET BALANCES ===")
    print(get_wallet_balances())

    print("\n=== MONTHLY SUMMARY ===")
    print(get_monthly_summary())

    print("\n=== LARGEST EXPENSE CATEGORY ===")
    print(get_largest_expense_category())

    print("\n=== BUDGET STATUS ===")
    print(get_budget_status())

    print("\n=== DEBT SUMMARY ===")
    print(get_debt_summary())

    print("\n=== MONTHLY OVERVIEW ===")
    overview = get_monthly_overview()

    print("Month:", overview["month"])
    print("Net:", overview["summary"]["net"])
    print("Total balance:", overview["wallets"]["total_balance"])


if __name__ == "__main__":
    main()
