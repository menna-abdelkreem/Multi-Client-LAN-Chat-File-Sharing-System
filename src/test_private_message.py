from database import login_user, save_private_message
success, sender = login_user(
    "menna@test.com",
    "Mimo12345"
)

if not success:
    print("Login failed:", sender)
    exit()

success, result = save_private_message(
    sender["user_id"],
    "testuser@mimo.com",
    "Hello! This is a private message from Menna."
)

if success:
    print("Private message saved successfully!")
    print("Receiver:", result["username"])
else:
    print("Error:", result)