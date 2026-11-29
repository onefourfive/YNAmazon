:bangbang: : Development has moved to [WoosterTech fork](https://github.com/WoosterTech/YNAmazon/). This repository is no longer maintained.

# YNAmazon
A program to annotate YNAB transactions with Amazon order info

## Setup/Prerequisites
1. **YNAB and Amazon Accounts**: Ensure you have active accounts for both YNAB and Amazon.
2. **Install Toolkit for YNAB (Optional)**:
   - Install the [Toolkit for YNAB](https://toolkitforynab.com/) browser extension.
   - Enable the following features for the best experience:
     - "Enable Markdown in Memos"
     - "Hyperlinks in the memo field"
3. **Set Up Environment Variables**:
   - Create a `.env` file to securely store your credentials and configuration:
     1. Make a copy of `.env-template` and rename it to `.env`.
     2. Add the following variables to the `.env` file:
        ```plaintext
        YNAB_API_KEY=your-ynab-api-key
        YNAB_BUDGET_ID=your-budget-id
        YNAB_USE_MARKDOWN=true/false
        USE_AI_SUMMARIZATION=true/false
        USE_AI_CATEGORIZATION=true/false
        AI_PROVIDER=openai/anthropic
        OPENAI_API_KEY=your-openai-api-key
        ANTHROPIC_API_KEY=your-anthropic-api-key
        AMAZON_USER=your-amazon-email
        AMAZON_PASSWORD=your-amazon-password
        ```
6. **Install Dependencies**:
   - Install `uv` ([instructions](https://github.com/astral-sh/uv?tab=readme-ov-file#installation)) if needed
   - Run one of the following commands to install the required dependencies:
     ```bash
     # Basic installation (without AI features)
     uv sync

     # Installation with AI features
     uv sync --extra ai
     ```

## Use CLI

[CLI Instructions](/CLI_README.md)

## How it works
This program automates the process of annotating YNAB transactions with detailed Amazon order information. Here's how it works:

1. **Amazon Transactions Retrieval**: The program logs into your Amazon account using the `amazon-orders` library and retrieves your recent order history and transactions. It matches transactions with corresponding orders based on order numbers.

2. **YNAB Transactions Retrieval**: It connects to your YNAB account via the YNAB API and picks up the unapproved transactions whose bank import string looks like an Amazon order charge (see [Recognizing Amazon charges](#recognizing-amazon-charges)).

3. **Transaction Matching**: The program compares YNAB transactions with Amazon transactions by matching amounts to find corresponding orders.

4. **Memo Annotation**: For each matched transaction, it generates a detailed memo that includes:
   - A note if the transaction does not represent the full order total.
   - A list of items in the order.
   - A link to the Amazon order details.
   - If AI summarization is enabled, it will use OpenAI or Anthropic's Claude to generate a concise summary of the order.

5. **Transaction Update**: Once you accept the memo (or a category suggestion), the program updates the YNAB transaction and approves it. Approved transactions aren't picked up again, so each charge is only processed once. Declining everything leaves the transaction unapproved for the next run. A memo that's already on a transaction is never replaced.

6. **Automation**: This process is fully automated, reducing manual effort and ensuring accurate reconciliation of Amazon purchases in your YNAB budget.

The script relies on the `amazon-orders` library for Amazon data and the YNAB API for transaction updates.

There is an important distinction between an Amazon order and an Amazon transaction. When you check out, that is a single order. Often, one order will be fulfilled together, creating a single transaction. However, some orders will generate more than one transaction, which will show up in YNAB separately. This program handles this by adding the same memo to each transaction of that order, which includes a note that the transaction doesn't reflect the entire order.

### Choosing a date range
By default, the program retrieves the last 31 days of Amazon transactions and this year's orders. To work on a different period, pass `--since` and/or `--until` as `YYYYMMDD` dates (with `yna` or `yna ynamazon`, and with `--needs-category`):

```bash
yna --since 20260101 --until 20260331
```

- Only YNAB transactions dated within the range (inclusive) are processed.
- Amazon orders and transactions are retrieved to cover the range, with a few days' margin because Amazon and YNAB can date the same charge differently.
- `--until` defaults to today when it's missing or empty. With only `--until`, the range starts 31 days before it.
- Dates must be real `YYYYMMDD` dates, can't be in the future or before 1995, and `--since` can't be after `--until`.
- Ranges longer than 6 months ask for confirmation first, since retrieving that much Amazon history can take a while.

Without `--since`/`--until`, only YNAB transactions from the period that Amazon transactions are retrieved for (the last 31 days, plus a few days' margin) are processed, since older ones can't be matched.

### Recognizing Amazon charges
A transaction is treated as an Amazon order charge when its original bank import string (or, for a transaction entered by hand, its payee name) matches one of `AMAZON_IMPORT_PATTERNS` and none of `AMAZON_IMPORT_EXCLUDE_PATTERNS`. Both are case-insensitive regular expressions, set in `.env` as JSON lists. The payee name YNAB shows doesn't matter, so no payee renaming rules are needed.

The defaults match `AMAZON MKTPL*…`, `AMZN Mktp…` and `Amazon.com*…` charges, and exclude Amazon charges that aren't orders in your order history (Prime membership, Prime Video, Amazon Tips, and AWS):

```plaintext
AMAZON_IMPORT_PATTERNS=["AMAZON MKTPL", "AMZN MKTP", "AMAZON\\.COM", "^AMAZON$"]
AMAZON_IMPORT_EXCLUDE_PATTERNS=["AMAZON PRIME", "PRIME VIDEO", "AMAZON TIPS", "AMAZON WEB SERVICES", "AWS\\.AMAZON"]
```

If you approve a charge in YNAB before running the program, it won't be picked up; set it back to unapproved in YNAB to process it.

### Answering prompts faster
Pass `--one-key` (with `yna` or `yna ynamazon`) to answer each y/n prompt with a single key press instead of typing `y` or `n` and pressing Enter. Other keys are ignored, and Ctrl-C still stops the program. When input is piped instead of typed, the normal prompts are used.

### Sample Memo Format

For a transaction for an order with a single item, the memo format is as minimal as possible, for example:
``` plaintext
60 Gallon Barrel of Maple Syrup
https://www.amazon.com/gp/css/summary/edit.html?orderID=123-1234567-7654321
```

For orders with more than one item, they are listed in a numbered markdown list:
``` plaintext
1. Dog Costume
2. Facepaint
3. Popcorn-shaped Purse
https://www.amazon.com/gp/css/summary/edit.html?orderID=321-7890123-4567890
```

If AI summarization is enabled, the memo will be a concise summary of the order:
``` plaintext
Dog Costume, Facepaint, and Popcorn-shaped Purse
https://www.amazon.com/gp/css/summary/edit.html?orderID=321-7890123-4567890
```

If Amazon splits the order into multiple transactions, this program will detect that and warn you in the memo. In this case, YNAB will label all transactions for that order with the same memo. Unfortunately, it is not possible to easily tell which items belong to what transactions, so you may have to click on the link and figure it out for yourself:
``` plaintext
-This transaction doesn't represent the entire order. The order total is $99.99-

1. Dog Costume
2. Facepaint
3. Popcorn-shaped Purse
https://www.amazon.com/gp/css/summary/edit.html?orderID=321-7890123-4567890
```

## AI Summarization
The program can use OpenAI or Anthropic's Claude to generate concise summaries of your Amazon orders. To enable this feature:

1. Install the package with AI features:
   ```bash
   uv sync --extra ai
   ```
2. Set `USE_AI_SUMMARIZATION=true` in your `.env` file
3. Choose a provider with `AI_PROVIDER` (`openai` by default) and add that provider's API key:
   - OpenAI: `AI_PROVIDER=openai` and `OPENAI_API_KEY=your-openai-api-key`
   - Anthropic: `AI_PROVIDER=anthropic` and `ANTHROPIC_API_KEY=your-anthropic-api-key`
4. Optionally override the model with `OPENAI_MODEL` (default `gpt-4o-mini`) or `ANTHROPIC_MODEL` (default `claude-opus-5-5`)

When enabled, the program will:
- Generate concise summaries of orders with multiple items
- Preserve important information like order URLs and partial order warnings
- Fall back to standard truncation if AI summarization fails or is unavailable
- Will not use markdown formatting if enabled since this only increases memo length

## AI Categorization
The program can also suggest a YNAB category for each matched Amazon transaction, based on the items purchased and the categories in your budget. It uses the same `AI_PROVIDER` and API key as AI summarization. To enable it, set `USE_AI_CATEGORIZATION=true` in your `.env` file.

When enabled, after the memo prompt the program will:
- Suggest a category for unapproved transactions even when YNAB has filled one in, since YNAB fills in an import's category from the payee's last one. Approved transactions that already have a category are skipped
- Ask the AI to assign each item in the order to one of your categories, using your category notes as hints
- Suggest a single category, or a split when the items belong in different categories. Split amounts are calculated from the item prices, so tax and shipping are shared proportionally and the split always adds up to the transaction total
- Suggest a single category instead of a split when the transaction only covers part of an order, or when item prices aren't available
- Ask whether to apply the suggestion. The memo and category answers are saved together in one update; accepting only the category leaves the memo unchanged

### Categorizing transactions that already have a memo
Run `yna --needs-category` (or `yna ynamazon --needs-category`) to categorize Amazon transactions that are still uncategorized, including ones whose memo was already processed. This mode:
- Looks at uncategorized Amazon charges, whether or not they're approved
- Only considers transactions from the period that Amazon transactions are retrieved for (the last 31 days, plus a few days' margin)
- Asks the memo question only for transactions without a memo; the others go straight to the category suggestion
- Suggests categories even if `USE_AI_CATEGORIZATION` is off, but needs the API key for your `AI_PROVIDER`

## Limitations
This script probably won't be able to handle weird edge cases. The amazon-orders library is only able to handle amazon.com and will not pull data from other countries' amazon sites. Any transactions in the amazon transaction history that don't relate to an amazon.com order will be ignored. As with any tool that relies on web scraping, things can change at any time and it is up to the maintainers of the amazon-orders library to fix things.

## Disclaimer
This script requires your Amazon and YNAB credentials. Use at your own risk and ensure you store your credentials securely. The author is not responsible for any misuse or data breaches.
