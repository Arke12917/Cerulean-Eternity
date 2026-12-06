# The limits on logging in and on making accounts, the server owner's choices of 2026-12-05.

# Wrong passwords in a row that lock an account, or an address, out.
MAX_FAILED_LOGINS = 5

# Seconds a lock lasts, and the time in which the wrong passwords must come to count together.
LOCKOUT_SECONDS = 600.0

# Accounts one address may ever create (a home with several players, a small group); more are refused for good.
ACCOUNTS_PER_ADDRESS = 5

# The most failure records kept at a time; past it the ones that no longer count are dropped, so a flood of addresses cannot fill the memory.
MAX_TRACKED_KEYS = 20000

# The file, beside the account files, that remembers which address created which accounts.
ADDRESS_ACCOUNTS_FILE = "address_accounts.json"
