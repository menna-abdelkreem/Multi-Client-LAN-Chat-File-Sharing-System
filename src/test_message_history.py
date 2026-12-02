from database import login_user, get_private_messages
success, user = login_user(
    "testuser@mimo.com",
    "Mimo12345"
)

if not success:
    print("Login failed:", user)
    exit()

success, messages = get_private_messages(user["user_id"])

if success:
    print("\n========== PRIVATE MESSAGE HISTORY ==========")

    if not messages:
        print("No private messages found.")

    for msg in messages:
        if msg["direction"] == "sent":
            print(
                f"\n[You -> {msg['receiver']}] "
                f"{msg['message']}"
            )
        else:
            print(
                f"\n[{msg['sender']} -> You] "
                f"{msg['message']}"
            )

        print("Time:", msg["sent_at"])

else:
    print("Error:", messages)