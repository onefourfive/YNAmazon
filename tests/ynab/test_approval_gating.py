"""Tests for processing unapproved Amazon charges and approving them once an update is accepted."""

from datetime import date
from decimal import Decimal
from unittest.mock import Mock, patch

import pytest

from ynamazon.main import process_transactions
from ynamazon.ynab_transactions import (
    TempYnabTransaction,
    TempYnabTransactions,
    get_ynab_transactions,
    is_amazon_charge,
)


def _ynab_tran(
    txn_id: str = "t1",
    *,
    raw: str | None = "AMAZON MKTPL*T39UN23W3",
    payee_name: str | None = "Amazon",
    memo: str | None = None,
    approved: bool = False,
    category_id: str | None = None,
    var_date: date = date(2026, 10, 3),
) -> TempYnabTransaction:
    return TempYnabTransaction.model_validate(
        {
            "id": txn_id,
            "date": var_date.isoformat(),
            "amount": -30000,
            "memo": memo,
            "cleared": "cleared",
            "approved": approved,
            "account_id": "acct",
            "account_name": "Card",
            "deleted": False,
            "type": "transaction",
            "payee_id": "payee-amazon",
            "payee_name": payee_name,
            "import_payee_name_original": raw,
            "category_id": category_id,
            "category_name": "Emory" if category_id else None,
        }
    )


# is_amazon_charge


@pytest.mark.parametrize(
    ("raw", "payee_name", "expected"),
    [
        ("AMAZON MKTPL*T39UN23W3", "Amazon", True),
        ("Amazon.com*2F4GY6Q63", "Amazon", True),
        ("Amazon.com*D179416K3 Amzn.com/billWA", "Amazon", True),
        ("AMAZON MKTPL*IT2IZ1O83 Amzn.com/billWA", "Amazon", True),
        ("AMZN Mktp US*2K4L71", "Amazon", True),
        ("Amazon.com", "Amazon", True),
        # Amazon charges that aren't orders
        ("Amazon web services aws.amazon.coWA", "Amazon", False),
        ("AMAZON PRIME*4S5MW05L3", "Amazon Prime", False),
        ("Prime Video *G33BM1I13", "Amazon Prime Video", False),
        ("Amazon Tips*BJ46C4E12", "Amazon Tips", False),
        # The raw string decides, whatever the payee was renamed to
        ("GOOGLE *Workspace", "Amazon", False),
        ("AMAZON MKTPL*T39UN23W3", "Emory's stuff", True),
        # Entered by hand: no raw string, so the payee name is checked
        (None, "Amazon", True),
        (None, "Amazon Prime", False),
        (None, "Transfer : Chase Amazon", False),
        (None, None, False),
    ],
)
def test_is_amazon_charge(raw, payee_name, expected):
    assert is_amazon_charge(_ynab_tran(raw=raw, payee_name=payee_name)) is expected


def test_is_amazon_charge_uses_configured_patterns():
    tran = _ynab_tran(raw="AMZN DIGITAL*123")
    assert is_amazon_charge(tran) is False
    with patch("ynamazon.ynab_transactions.settings.amazon_import_patterns", [r"AMZN DIGITAL"]):
        assert is_amazon_charge(tran) is True


# get_ynab_transactions


def _detail(txn_id: str, raw: str, var_date: str, **overrides) -> Mock:
    """A stand-in for the TransactionDetail rows the YNAB API returns."""
    fields = {
        "id": txn_id,
        "date": var_date,
        "amount": -30000,
        "cleared": "cleared",
        "approved": False,
        "account_id": "acct",
        "account_name": "Card",
        "deleted": False,
        "payee_name": "Amazon",
        "import_payee_name_original": raw,
        "subtransactions": [],
    } | overrides
    detail = Mock(deleted=fields["deleted"], subtransactions=fields["subtransactions"])
    detail.model_dump.side_effect = lambda exclude: {
        k: v for k, v in fields.items() if k not in exclude
    }
    return detail


@pytest.mark.parametrize(
    ("uncategorized", "type_"), [(False, "unapproved"), (True, "uncategorized")]
)
def test_get_ynab_transactions_keeps_amazon_charges(uncategorized, type_):
    details = [
        _detail("newer", "Amazon.com*1G5SJ4WB3", "2026-11-18"),
        _detail("older", "AMAZON MKTPL*XE9BC24X3", "2026-10-29"),
        _detail("aws", "Amazon web services aws.amazon.coWA", "2026-11-01"),
        _detail("other", "Google Workspace_sorenson", "2026-11-02", payee_name="Google Workspace"),
        _detail("deleted", "AMAZON MKTPL*OC5CD2CR3", "2026-11-18", deleted=True),
        _detail("split", "AMAZON MKTPL*OC5CD2CR4", "2026-11-18", subtransactions=[Mock()]),
    ]
    with (
        patch("ynamazon.ynab_transactions.ApiClient"),
        patch("ynamazon.ynab_transactions.TransactionsApi") as api,
    ):
        api.return_value.get_transactions.return_value.data.transactions = details
        transactions = get_ynab_transactions(
            configuration=Mock(),
            budget_id="budget",
            since_date=date(2026, 10, 16),
            uncategorized=uncategorized,
        )

    assert [t.id for t in transactions] == ["older", "newer"]
    api.return_value.get_transactions.assert_called_once_with(
        budget_id="budget", since_date=date(2026, 10, 16), type=type_
    )


# process_transactions


@pytest.fixture
def run():
    """Run process_transactions with YNAB, Amazon, and AI mocked; the real matcher is used."""

    def _run(
        ynab_trans: list[TempYnabTransaction],
        answers: list[bool],
        categorize: dict | None = None,
        date_range=None,
    ):
        amazon_tran = Mock()
        amazon_tran.transaction_total = Decimal("30.00")
        amazon_tran.order_total = Decimal("30.00")
        amazon_tran.completed_date = date(2026, 10, 3)
        amazon_tran.items = []
        with (
            patch("ynamazon.main.get_ynab_transactions") as get_ynab,
            patch("ynamazon.main.AmazonTransactionRetriever") as retriever,
            patch("ynamazon.main.build_memo", return_value="new memo") as build_memo,
            patch("ynamazon.main.confirm", side_effect=answers) as confirm,
            patch("ynamazon.main.update_ynab_transaction") as update,
            patch("ynamazon.main.settings.use_ai_categorization", categorize is not None),
            patch("ynamazon.main.get_budget_categories", return_value=[Mock()]),
            patch("ynamazon.main.ask_for_categorization", return_value=categorize or {}) as ask,
        ):
            get_ynab.return_value = TempYnabTransactions(root=ynab_trans)
            retriever.return_value.transaction_days = 31
            retriever.return_value.get_amazon_transactions.return_value = [amazon_tran]
            process_transactions(ynab_config=Mock(), budget_id="budget", date_range=date_range)

        return Mock(
            get_ynab=get_ynab, build_memo=build_memo, confirm=confirm, update=update, ask=ask
        )

    return _run


def test_accepted_memo_approves_the_transaction(run):
    result = run([_ynab_tran()], answers=[True])

    assert result.get_ynab.call_args.kwargs["uncategorized"] is False
    kwargs = result.update.call_args.kwargs
    assert (kwargs["memo"], kwargs["approved"]) == ("new memo", True)
    # The payee isn't touched any more
    assert "payee_id" not in kwargs


def test_declined_update_leaves_the_transaction_unapproved(run):
    result = run([_ynab_tran()], answers=[False])
    result.update.assert_not_called()


def test_existing_memo_is_kept(run):
    result = run(
        [_ynab_tran(memo="typed in YNAB")], answers=[], categorize={"category_id": "cat-1"}
    )

    result.build_memo.assert_not_called()
    result.confirm.assert_not_called()
    kwargs = result.update.call_args.kwargs
    assert "memo" not in kwargs
    assert (kwargs["category_id"], kwargs["approved"]) == ("cat-1", True)


def test_category_filled_in_by_ynab_is_still_suggested(run):
    """YNAB fills in an unapproved import's category from the payee's last one; that's only a guess."""
    result = run(
        [_ynab_tran(category_id="cat-emory")], answers=[True], categorize={"category_id": "cat-1"}
    )

    result.ask.assert_called_once()
    assert result.update.call_args.kwargs["category_id"] == "cat-1"


def test_approved_categorized_transaction_isnt_recategorized(run):
    """--needs-category can include approved transactions; their category was reviewed already."""
    result = run(
        [_ynab_tran(approved=True, category_id="cat-emory")],
        answers=[True],
        categorize={"category_id": "cat-1"},
    )

    result.ask.assert_not_called()
    assert "category_id" not in result.update.call_args.kwargs


def test_without_range_only_matchable_transactions_are_fetched(run):
    from ynamazon.main import matchable_since

    result = run([], answers=[])
    assert result.get_ynab.call_args.kwargs["since_date"] == matchable_since(31)
