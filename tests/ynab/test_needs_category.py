"""Tests for --needs-category: categorizing Amazon transactions whose memo may already be processed."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

import pytest

from ynamazon.main import process_transactions
from ynamazon.ynab_transactions import TempYnabTransaction, TempYnabTransactions


def _ynab_tran(txn_id: str, memo: str | None, approved: bool = True) -> TempYnabTransaction:
    return TempYnabTransaction.model_validate(
        {
            "id": txn_id,
            "date": "2026-10-03",
            "amount": -30000,
            "memo": memo,
            "cleared": "cleared",
            "approved": approved,
            "account_id": "acct",
            "account_name": "Card",
            "deleted": False,
            "type": "transaction",
            "payee_id": "payee-amazon",
            "category_id": None,
            "subtransactions": [],
        }
    )


@pytest.fixture
def flow():
    """Patch the YNAB, Amazon, and AI calls made by process_transactions in needs-category mode."""
    needs_memo_tran = _ynab_tran("needs-memo", memo=None)
    processed_tran = _ynab_tran("processed", memo="Order #111")
    amazon_trans = []
    for _ in range(2):
        amazon_tran = Mock()
        amazon_tran.completed_date = date(2026, 10, 3)
        amazon_tran.transaction_total = Decimal("30.00")
        amazon_trans.append(amazon_tran)

    with (
        patch("ynamazon.main.ai_api_key_configured", return_value=True),
        patch("ynamazon.main.AmazonTransactionRetriever") as retriever,
        patch("ynamazon.main.get_ynab_transactions") as get_ynab,
        patch("ynamazon.main.get_budget_categories", return_value=[Mock()]),
        patch("ynamazon.main.build_memo", return_value="new memo") as build_memo,
        patch("ynamazon.main.ask_for_categorization", return_value={"category_id": "cat-1"}) as ask,
        patch("ynamazon.main.confirm", return_value=True) as confirm,
        patch("ynamazon.main.update_ynab_transaction") as update,
    ):
        retriever.return_value.transaction_days = 31
        retriever.return_value.get_amazon_transactions.return_value = amazon_trans
        get_ynab.return_value = TempYnabTransactions(root=[needs_memo_tran, processed_tran])
        yield Mock(
            get_ynab=get_ynab,
            build_memo=build_memo,
            ask=ask,
            confirm=confirm,
            update=update,
        )


def test_needs_category_skips_memo_for_processed_transactions(flow):
    process_transactions(ynab_config=Mock(), budget_id="budget", needs_category=True)

    kwargs = flow.get_ynab.call_args.kwargs
    assert kwargs["uncategorized"] is True
    assert kwargs["since_date"] == date.today() - timedelta(days=31 + 7)

    # Only the transaction without a memo gets one
    flow.build_memo.assert_called_once()
    assert flow.confirm.call_count == 1
    assert flow.ask.call_count == 2

    updates = {call.kwargs["transaction"].id: call.kwargs for call in flow.update.call_args_list}
    assert updates["needs-memo"]["memo"] == "new memo"
    assert updates["needs-memo"]["category_id"] == "cat-1"
    assert "memo" not in updates["processed"]
    assert updates["processed"]["category_id"] == "cat-1"


def test_needs_category_categorizes_even_when_setting_is_off(flow):
    with patch("ynamazon.main.settings.use_ai_categorization", False):
        process_transactions(ynab_config=Mock(), budget_id="budget", needs_category=True)
    assert flow.ask.call_count == 2


def test_needs_category_exits_without_api_key(flow):
    with patch("ynamazon.main.ai_api_key_configured", return_value=False):
        process_transactions(ynab_config=Mock(), budget_id="budget", needs_category=True)

    flow.get_ynab.assert_not_called()
    flow.update.assert_not_called()


def test_needs_category_exits_when_nothing_is_uncategorized(flow):
    flow.get_ynab.return_value = TempYnabTransactions(root=[])
    process_transactions(ynab_config=Mock(), budget_id="budget", needs_category=True)
    flow.ask.assert_not_called()
