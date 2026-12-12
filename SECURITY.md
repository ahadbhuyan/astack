# Security

astack skills act inside your own accounts (Gmail, Google Drive, your browser, shop carts). So they are built to stop short of anything you can't undo.

## What astack skills never do
- Press Send, Buy, Place order, Pay or File. You press them.
- Type passwords, card numbers or postal addresses for you.
- Delete files, emails, cart items or sheet rows.
- Spend money or paid credits without telling you the cost first and getting a yes.
- Read or print the values in your `.env`. Scripts load keys by name only.

## Your keys
- Put API keys in a `.env` file next to the skill (copy `.env.example`). `.env` is in `.gitignore`, so never force-add it.
- Google OAuth files (`credentials.json`, `token.json`, `service_account.json`) are ignored too. Keep them out of commits.

## Reporting a problem
If a skill does something on this list, or you find a way to make it do one, open an issue on this repo marked **security**. If the problem could expose someone's data, describe it without the details and ask for a private channel.
