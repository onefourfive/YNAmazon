import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any, TypeVar, Union

from loguru import logger
from pydantic import AnyUrl
from rich import print as rprint
from rich.table import Table
from ynab.api.payees_api import PayeesApi
from ynab.api.transactions_api import TransactionsApi
from ynab.api_client import ApiClient
from ynab.configuration import Configuration
from ynab.models.existing_transaction import ExistingTransaction
from ynab.models.hybrid_transaction import HybridTransaction
from ynab.models.payee import Payee
from ynab.models.put_transaction_wrapper import PutTransactionWrapper
from ynab.models.save_sub_transaction import SaveSubTransaction

from ynamazon.base import ListRootModel
from ynamazon.settings import settings

default_configuration = Configuration(access_token=settings.ynab_api_key.get_secret_value())
my_budget_id = settings.ynab_budget_id


class TempYnabTransaction(HybridTransaction):
    """Temporary YNAB transaction."""

    @property
    def amount_decimal(self) -> Decimal:
        """Returns the amount in currency."""
        return self.amount / Decimal("1000")


def translate_hybrid_to_temp(
    transactions: list["HybridTransaction"],
) -> list[TempYnabTransaction]:
    """Converts a list of YNAB transactions to temporary YNAB transactions.

    Args:
        transactions (list[HybridTransaction]): The list of YNAB transactions.

    Returns:
        list[TempYnabTransaction]: The list of temporary YNAB transactions.
    """
    return [
        TempYnabTransaction.model_validate(transaction.model_dump()) for transaction in transactions
    ]


class TempYnabTransactions(ListRootModel[TempYnabTransaction]):
    @classmethod
    def from_hybrid(cls, transactions: list[HybridTransaction]) -> "TempYnabTransactions":
        temp_transactions = translate_hybrid_to_temp(transactions)
        return cls(root=temp_transactions)

    @classmethod
    def get_by_budget(
        cls,
        *,
        configuration: Configuration,
        budget_id: str,
        since_date: date | None = None,
        type: str | None = None,
    ) -> "TempYnabTransactions":
        """Returns a budget's transactions that aren't deleted or already split."""
        with ApiClient(configuration=configuration) as api_client:
            response = TransactionsApi(api_client).get_transactions(
                budget_id=budget_id,
                since_date=since_date,
                type=type,
            )

        # An existing split can't be edited through the API
        details = [t for t in response.data.transactions if not t.deleted and not t.subtransactions]
        return cls(
            root=[
                TempYnabTransaction.model_validate(
                    {**t.model_dump(exclude={"subtransactions"}), "type": "transaction"}
                )
                for t in details
            ]
        )


def is_amazon_charge(transaction: HybridTransaction) -> bool:
    """Returns True if a transaction looks like a charge for an Amazon order.

    The bank's original import string is checked, since YNAB's payee can be renamed; a transaction entered
    by hand has none, so its payee name is checked instead.
    """
    text = transaction.import_payee_name_original or transaction.payee_name or ""
    matches = any(re.search(p, text, re.IGNORECASE) for p in settings.amazon_import_patterns)
    return matches and not any(
        re.search(p, text, re.IGNORECASE) for p in settings.amazon_import_exclude_patterns
    )


def get_payees_by_budget(
    configuration: Union[Configuration, None] = None,
    budget_id: Union[str, None] = None,
) -> list["Payee"]:
    """Returns a list of payees by budget ID.

    Args:
        configuration (Configuration | None): The YNAB API configuration.
        budget_id (str | None): The budget ID.

    Returns:
        list[Payee]: A list of payees.
    """
    configuration = configuration or default_configuration
    budget_id = budget_id or my_budget_id.get_secret_value()
    with ApiClient(configuration=configuration) as api_client:
        response = PayeesApi(api_client).get_payees(budget_id=budget_id)

    return response.data.payees


def get_transactions_by_payee(
    payee: Payee,
    configuration: Union[Configuration, None] = None,
    budget_id: Union[str, None] = None,
) -> list[TempYnabTransaction]:
    """Returns a list of transactions by payee.

    Args:
        payee (Payee): The payee object.
        configuration (Configuration | None): The YNAB API configuration.
        budget_id (str | None): The budget ID.

    Returns:
        list[TempYnabTransaction]: A list of transactions.
    """
    configuration = configuration or default_configuration
    budget_id = budget_id or my_budget_id.get_secret_value()
    with ApiClient(configuration=configuration) as api_client:
        response = TransactionsApi(api_client).get_transactions_by_payee(
            budget_id=budget_id,
            payee_id=payee.id,
        )

    return translate_hybrid_to_temp(response.data.transactions)


def get_ynab_transactions(
    configuration: Union[Configuration, None] = None,
    budget_id: Union[str, None] = None,
    since_date: Union[date, None] = None,
    uncategorized: bool = False,
) -> TempYnabTransactions:
    """Returns the Amazon order charges in YNAB that need processing, oldest first.

    Args:
        configuration (Configuration | None): The YNAB API configuration.
        budget_id (str | None): The budget ID.
        since_date (date | None): Only include transactions on or after this date.
        uncategorized (bool): Return uncategorized transactions, approved or not, instead of unapproved ones.

    Returns:
        TempYnabTransactions: The matching transactions.
    """
    configuration = configuration or default_configuration
    budget_id = budget_id or my_budget_id.get_secret_value()

    ynab_transactions = TempYnabTransactions.get_by_budget(
        configuration=configuration,
        budget_id=budget_id,
        since_date=since_date,
        type="uncategorized" if uncategorized else "unapproved",
    )
    ynab_transactions.filter(is_amazon_charge)
    ynab_transactions.root.sort(key=lambda t: t.var_date)

    return ynab_transactions


def update_ynab_transaction(
    transaction: "HybridTransaction",
    memo: Union[str, None] = None,
    payee_id: Union[str, None] = None,
    configuration: Union[Configuration, None] = None,
    budget_id: Union[str, None] = None,
    category_id: Union[str, None] = None,
    subtransactions: Union[list[SaveSubTransaction], None] = None,
    approved: Union[bool, None] = None,
) -> None:
    """Updates a YNAB transaction with the given memo, payee ID, category or split, and approval.

    Only the fields that are passed are changed.

    Args:
        transaction (HybridTransaction): The transaction to update.
        memo (str | None): The memo to set.
        payee_id (str | None): The payee ID to set.
        configuration (Configuration | None): The YNAB API configuration.
        budget_id (str | None): The budget ID.
        category_id (str | None): The category ID to set.
        subtransactions (list[SaveSubTransaction] | None): Subtransactions that turn the transaction into a split.
        approved (bool | None): Whether the transaction is approved.
    """
    configuration = configuration or default_configuration
    budget_id = budget_id or my_budget_id.get_secret_value()
    data = PutTransactionWrapper(
        transaction=ExistingTransaction.model_validate(transaction.to_dict())
    )

    if memo is not None:
        data.transaction.memo = _fit_memo(str(memo))
    if payee_id is not None:
        data.transaction.payee_id = payee_id
    if subtransactions:
        # A split has no category of its own; each subtransaction has one instead
        data.transaction.category_id = None
        data.transaction.subtransactions = subtransactions
    elif category_id is not None:
        data.transaction.category_id = category_id
    if approved is not None:
        data.transaction.approved = approved

    with ApiClient(configuration=configuration) as api_client:
        _ = TransactionsApi(api_client=api_client).update_transaction(
            budget_id=budget_id, transaction_id=transaction.id, data=data
        )


def _fit_memo(memo_str: str) -> str:
    """Truncates a memo to YNAB's 500 character limit, keeping the partial order warning and URL."""
    if len(memo_str) > 500:
        logger.warning(f"Memo exceeds 500 character limit ({len(memo_str)} chars). Truncating...")
        # Keep the important parts - first warning line, and the URL at the end
        lines = memo_str.split("\n")

        # Extract the URL at the end (it must be preserved)
        url_line = lines[-1]

        # Keep the warning header if it exists
        header = ""
        if len(lines) > 0 and "-This transaction doesn" in lines[0]:
            header = lines[0] + "\n\n"

        # Calculate remaining space for content
        remaining_space = 500 - len(header) - len(url_line) - 4  # 4 chars for "...\n"

        # Get middle content (item list) and truncate if needed
        middle_content = "\n".join(lines[1:-1])
        if len(middle_content) > remaining_space:
            middle_content = middle_content[:remaining_space] + "..."

        # Combine the parts to stay under 500 chars
        memo_str = f"{header}{middle_content}\n{url_line}"

    return memo_str


_T = TypeVar("_T", bound=Payee)


def find_item_by_attribute(items: Iterable[_T], attribute: str, value: Any) -> Union[_T, None]:
    """Finds an item in a list by its attribute value.

    Args:
        items (Iterable[_T]): The list of items to search.
        attribute (str): The attribute name to search for.
        value (Any): The value to match.

    Returns:
        _T | None: The found item or None if not found.
    """
    item_list = [item for item in items if getattr(item, attribute) == value]
    if not item_list:
        return None
    if len(item_list) > 1:
        logger.warning(f"Multiple items found with {attribute} = {value}. Returning the first one.")

    return item_list[0]


def print_ynab_transactions(transactions: list[TempYnabTransaction]) -> None:
    """Prints YNAB transactions in a table format.

    Args:
        transactions (list[HybridTransaction]): The list of transactions to print.
    """
    rprint(f"found {len(transactions)} transactions")
    table = Table(title="YNAB Transactions")
    table.add_column("Date", justify="left", style="cyan", no_wrap=True)
    table.add_column("Amount", justify="right", style="green")

    for transaction in transactions:
        table.add_row(str(transaction.var_date), f"${-transaction.amount_decimal:.2f}")

    rprint(table)


def markdown_formatted_title(title: str, url: Union[str, AnyUrl]) -> str:
    """Returns a formatted item title in markdown or raw format, dependent on ynab_use_markdown.

    Args:
        title (str): The name for the item
        url (str): The URL to link to

    Returns:
        str: A URL string suitable for injection into the memo
    """
    if settings.ynab_use_markdown:
        return f"[{title}]({url})"

    return title


def markdown_formatted_link(title: str, url: Union[str, AnyUrl]) -> str:
    """Returns a link in markdown or raw format, dependent on ynab_use_markdown.

    Args:
        title (str): The name for the link
        url (str): The URL to link to

    Returns:
        str: A URL string suitable for injection into the memo
    """
    if settings.ynab_use_markdown:
        return f"[{title}]({url})"

    if isinstance(url, AnyUrl):
        url = str(url)

    return url


if __name__ == "__main__":
    ynab_transactions = get_ynab_transactions()
    if not ynab_transactions:
        rprint("[bold red]No transactions found.[/]")
        exit(1)
    print_ynab_transactions(transactions=ynab_transactions)
